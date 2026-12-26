"""The service that ingests exports and reads the stored exports again."""

import hashlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import BinaryIO

from penniless.domain import (
    Account,
    AccountType,
    IngestedExport,
    Period,
    Transaction,
    TransferPair,
    deduplicate,
    match_transfers,
)
from penniless.ports import (
    ExportReader,
    InvalidExportError,
    TransactionRepository,
)
from penniless.services.invalid_input import InvalidInputError


class UnknownAccountError(Exception):
    """Tell that the caller named an account that is not registered.

    Attributes:
        account: The account that the caller named.
        registered: The names of the registered accounts, sorted.
    """

    def __init__(self, account: str, registered: tuple[str, ...]) -> None:
        """Make the error for one account.

        Args:
            account: The account that the caller named.
            registered: The names of the registered accounts, sorted.
        """
        super().__init__(f"account must be a registered account, got {account!r}")
        self.account = account
        self.registered = registered


class AccountTypeError(Exception):
    """Tell that a registered account has a different type.

    Attributes:
        registered: The account as it is registered.
        account_type: The type that the caller gave.
    """

    def __init__(self, registered: Account, account_type: AccountType) -> None:
        """Make the error for one account.

        Args:
            registered: The account as it is registered.
            account_type: The type that the caller gave.
        """
        super().__init__(
            f"type of the account {registered.name!r} must stay"
            f" {registered.type.value!r}, got {account_type.value!r}"
        )
        self.registered = registered
        self.account_type = account_type


class ExportAccountError(Exception):
    """Tell that an export belongs to a different account already.

    Attributes:
        export: The export as it is stored.
        account: The account that the ingest named.
    """

    def __init__(self, export: IngestedExport, account: str) -> None:
        """Make the error for one export.

        Args:
            export: The export as it is stored.
            account: The account that the ingest named.
        """
        super().__init__(
            f"account must be {export.account!r}, because the same export was"
            f" ingested for it as {export.name!r}, got {account!r}"
        )
        self.export = export
        self.account = account


class UnknownExportError(Exception):
    """Tell that the start of a hash does not name exactly one stored export.

    Attributes:
        sha256_start: The text that the caller gave.
        matches: The number of stored exports whose hash starts with it.
    """

    def __init__(self, sha256_start: str, matches: int) -> None:
        """Make the error for one start of a hash.

        Args:
            sha256_start: The text that the caller gave.
            matches: The number of stored exports whose hash starts with it.
        """
        super().__init__(
            "sha256 must be the start of the hash of exactly one stored export,"
            f" got {sha256_start!r}, which matches {matches}"
        )
        self.sha256_start = sha256_start
        self.matches = matches


class StoredExportError(Exception):
    """Tell that an export reader cannot read a stored export.

    Attributes:
        export: The stored export.
        error: The error of the export reader.
    """

    def __init__(self, export: IngestedExport, error: InvalidExportError) -> None:
        """Make the error for one export.

        Args:
            export: The stored export.
            error: The error of the export reader.
        """
        super().__init__(f"cannot read the stored export {export.name!r}: {error}")
        self.export = export
        self.error = error


@dataclass(frozen=True, slots=True)
class SuggestedPeriod:
    """A period for an export that the owner did not confirm yet.

    Attributes:
        period: The period.
        is_guess: True if the period comes from the first and the last
            transaction, because the name of the file has none. The export can
            cover more days, on which the account had no transactions.
    """

    period: Period
    is_guess: bool


@dataclass(frozen=True, slots=True)
class IngestReport:
    """Tell what one ingest did.

    Attributes:
        inserted: The number of new transactions that the ingest stored.
        updated: The number of stored transactions that got new values from
            the export. If a fix in an export reader also changes transactions
            of other exports, the report does not count them.
        skipped: The number of transactions of the export that were stored
            already, with the same values.
        total: The sum of the amounts of all transactions in the export. It
            includes transactions that the ingest updated or skipped.
        transfers: The number of stored transfer pairs after the ingest. It
            counts the pairs in all stored transactions, not only in the
            export.
    """

    inserted: int
    updated: int
    skipped: int
    total: Decimal
    transfers: int


@dataclass(frozen=True, slots=True)
class RebuildReport:
    """Tell what one rebuild did.

    Attributes:
        exports: The number of exports that the rebuild read.
        transactions: The number of stored transactions after the rebuild.
            Two exports that overlap give one transaction for the overlap.
        transfers: The number of stored transfer pairs after the rebuild.
    """

    exports: int
    transactions: int
    transfers: int


class IngestService:
    """Read an export, and store its bytes, its transactions and a register entry.

    The transactions and the transfer pairs are derived data. An ingest and a
    rebuild make all of them again from all exports, in the same way, and
    store them in one step. Thus the stored transactions always agree with the
    stored exports. A fix in an export reader applies to the exports that are
    already ingested at the next rebuild or at the next ingest of a new
    export.

    The service uses only the ports. The composition root gives it the
    adapters, so the service does not know the format of a source or the
    type of storage. The type of an account tells which export reader reads
    its exports. Thus a new type needs a new export reader in the composition
    root, and no change to the service.
    """

    def __init__(
        self,
        readers: tuple[ExportReader, ...],
        repository: TransactionRepository,
        clock: Callable[[], datetime],
    ) -> None:
        """Make the service with its dependencies.

        Args:
            readers: The export readers, one for each account type.
            repository: Stores the transactions and the ingested exports.
            clock: Gives the current time, with a time zone.

        Raises:
            ValueError: If an account type has no export reader, or more than
                one.
        """
        account_types = sorted(reader.account_type for reader in readers)
        if account_types != sorted(AccountType):
            raise ValueError(
                "readers must have one export reader for each account type, got"
                f" {', '.join(account_types) or 'none'}"
            )
        self._readers = {reader.account_type: reader for reader in readers}
        self._repository = repository
        self._clock = clock

    def add_account(self, name: str, account_type: AccountType) -> bool:
        """Register an account, so that exports of that account can be ingested.

        Registering the same account again changes nothing. The type of a
        registered account does not change.

        Args:
            name: The name of the account.
            account_type: The type of the account.

        Returns:
            True if the account is new, False if it was registered already.

        Raises:
            InvalidInputError: If the name is blank.
            AccountTypeError: If the account is registered with a different
                type. Then it keeps that type.
            StorageError: If the repository cannot register the account. The
                service does not change the error of the repository.
        """
        try:
            account = Account(name, account_type)
        except ValueError as err:
            raise InvalidInputError(str(err)) from err
        added = self._repository.add_account(account)
        registered = self._registered_account(name)
        if registered.type is not account_type:
            raise AccountTypeError(registered, account_type)
        return added

    def suggest_period(
        self, export: BinaryIO, name: str, account: str
    ) -> SuggestedPeriod | None:
        """Suggest a period to the owner, who can give a different one.

        The name of the file gives the period. If it has none, the service
        guesses the period from the transactions. It stores nothing.

        Args:
            export: The export as a binary stream, as for ingest. The service
                reads it only if the name has no period.
            name: The name of the export file, without its folder.
            account: The name of the account of the export. Its type tells how
                the source names its files.

        Returns:
            The suggestion, or None if the name has no period and the export
            has no transactions.

        Raises:
            UnknownAccountError: If the account is not registered.
            InvalidExportError: If the name has no period and the export is
                bad.
            StorageError: If the repository cannot read the accounts.
        """
        reader = self._readers[self._registered_account(account).type]
        period = reader.period_from_name(name)
        if period is not None:
            return SuggestedPeriod(period, is_guess=False)

        content = export.read()
        # A reader needs a register entry. This one is never stored.
        entry = IngestedExport(
            sha256=hashlib.sha256(content).hexdigest(),
            name=name,
            ingested_at=self._clock(),
            account=account,
            period=None,
        )
        days = [t.started_on for t in reader.read(content, entry)]
        if not days:
            return None
        return SuggestedPeriod(Period(min(days), max(days)), is_guess=True)

    def ingest(
        self, export: BinaryIO, name: str, account: str, period: Period
    ) -> IngestReport:
        """Read one export, and store the export and its transactions.

        The type of the account tells which export reader reads the export.
        An export belongs to one account.

        The service reads all exports before it stores anything. Thus a bad
        export changes nothing. The register identifies the export by the
        SHA-256 hash of its bytes. An ingest of a stored export replaces its
        period and changes nothing else. Thus the owner can correct a period.

        The transactions can be outside the period, and this is not an error.
        For example, a Revolut export can have a transaction that started on
        the day before the first day.

        If two exports give the same transaction with different values, the
        export that is later in the register gives the stored values.

        Args:
            export: The export as a binary stream. The caller owns the stream:
                the caller opens it and closes it. This method reads it to the
                end and does not close it.
            name: The name of the export file, without its folder.
            account: The name of the account that all transactions of the
                export belong to. It must be registered.
            period: The period of the export, as the owner gives it.

        Returns:
            The report of this ingest. It counts only the transactions of this
            export. If the export is stored already, all of them are skipped.

        Raises:
            UnknownAccountError: If the account is not registered. Then the
                service reads nothing and stores nothing.
            ExportAccountError: If the same export was ingested for a
                different account. Then the service changes nothing.
            InvalidExportError: If the export is bad, or is not an export of
                the type of the account. The service does not change the
                error of the export reader.
            StoredExportError: If an export reader cannot read an export that
                is stored already. Then the service changes nothing.
            StorageError: If the repository cannot read or store the data.
                Then nothing changes. The service does not change the error
                of the repository.
        """
        reader = self._readers[self._registered_account(account).type]
        content = export.read()
        sha256 = hashlib.sha256(content).hexdigest()
        with self._repository.exclusive_change() as change:
            stored_exports = self._repository.list_exports()
            for stored in stored_exports:
                if stored.sha256 == sha256:
                    if stored.account != account:
                        raise ExportAccountError(stored, account)
                    report = self._report_stored(reader.read(content, stored))
                    change.set_period(sha256, period)
                    return report

            ingested_export = IngestedExport(
                sha256=sha256,
                name=name,
                ingested_at=self._clock(),
                account=account,
                period=period,
            )
            from_export = reader.read(content, ingested_export)
            transactions = deduplicate(
                (*self._read_stored(stored_exports), *from_export)
            )
            pairs = match_transfers(transactions)
            before = {t.identity: t for t in self._repository.list_all()}
            change.add_export(ingested_export, content, transactions, pairs)

        # The new export is the last one, so it gives the stored values.
        after = {t.identity: t for t in from_export}
        inserted = len(after.keys() - before.keys())
        updated = sum(before[key] != after[key] for key in after.keys() & before.keys())
        return IngestReport(
            inserted=inserted,
            updated=updated,
            skipped=len(from_export) - inserted - updated,
            total=_total(from_export),
            transfers=len(pairs),
        )

    def rebuild(self) -> RebuildReport:
        """Read all stored exports again, and replace all transactions.

        The service gives the bytes of each export to the export reader of
        the type of its account, in the order of the register. It reads all
        exports before it changes the stored transactions. Thus a bad export
        changes nothing. The stored exports do not change.

        Returns:
            The report of this rebuild.

        Raises:
            StoredExportError: If an export reader cannot read a stored
                export.
            StorageError: If the repository cannot read the exports, or
                replace the transactions. The service does not change the
                error of the repository.
        """
        with self._repository.exclusive_change() as change:
            exports = self._repository.list_exports()
            transactions, pairs = self._derive(exports)
            change.replace_transactions(transactions, pairs)
        return RebuildReport(
            exports=len(exports),
            transactions=len(transactions),
            transfers=len(pairs),
        )

    def move_export(self, sha256_start: str, account: str) -> IngestedExport:
        """Give a stored export to a different account.

        The result is the same as if the export was ingested for that account
        from the start, because the service makes all transactions again.

        Args:
            sha256_start: The hash of the export, or a start of it that no
                other stored export has.
            account: The name of the new account. It must be registered.

        Returns:
            The export as it was before the move.

        Raises:
            UnknownExportError: If the start names no export or several.
            UnknownAccountError: If the account is not registered.
            StoredExportError: If the export is not an export of the type of
                the account, or an export reader cannot read a stored export.
                Then the service changes nothing.
            StorageError: If the repository cannot move the export. Then
                nothing changes.
        """
        with self._repository.exclusive_change() as change:
            export = self._stored_export(sha256_start)
            self._registered_account(account)
            exports = tuple(
                replace(stored, account=account) if stored == export else stored
                for stored in self._repository.list_exports()
            )
            change.move_export(export.sha256, account, *self._derive(exports))
        return export

    def remove_export(self, sha256_start: str) -> IngestedExport:
        """Delete a stored export and the transactions that only it gave.

        The result is the same as if the export was never ingested, because
        the service makes all transactions again from the other exports. It
        does not read the deleted export. Thus the owner can also remove an
        export that its export reader cannot read.

        Args:
            sha256_start: The hash of the export, or a start of it that no
                other stored export has.

        Returns:
            The deleted export.

        Raises:
            UnknownExportError: If the start names no export or several.
            StoredExportError: If an export reader cannot read one of the
                other exports. Then the service changes nothing.
            StorageError: If the repository cannot remove the export. Then
                nothing changes.
        """
        with self._repository.exclusive_change() as change:
            export = self._stored_export(sha256_start)
            others = tuple(e for e in self._repository.list_exports() if e != export)
            change.remove_export(export.sha256, *self._derive(others))
        return export

    def _stored_export(self, sha256_start: str) -> IngestedExport:
        # An empty text is the start of each hash, so it names no export.
        matches = [
            export
            for export in self._repository.list_exports()
            if sha256_start and export.sha256.startswith(sha256_start)
        ]
        if len(matches) != 1:
            raise UnknownExportError(sha256_start, len(matches))
        return matches[0]

    def _derive(
        self, exports: tuple[IngestedExport, ...]
    ) -> tuple[tuple[Transaction, ...], tuple[TransferPair, ...]]:
        transactions = deduplicate(self._read_stored(exports))
        return transactions, match_transfers(transactions)

    def _read_stored(
        self, exports: tuple[IngestedExport, ...]
    ) -> Iterator[Transaction]:
        types = {a.name: a.type for a in self._repository.list_accounts()}
        for export in exports:
            content = self._repository.export_content(export.sha256)
            try:
                yield from self._readers[types[export.account]].read(content, export)
            except InvalidExportError as err:
                raise StoredExportError(export, err) from err

    def _report_stored(self, transactions: tuple[Transaction, ...]) -> IngestReport:
        return IngestReport(
            inserted=0,
            updated=0,
            skipped=len(transactions),
            total=_total(transactions),
            transfers=len(self._repository.list_transfers()),
        )

    def _registered_account(self, name: str) -> Account:
        accounts = {
            account.name: account for account in self._repository.list_accounts()
        }
        if name not in accounts:
            raise UnknownAccountError(name, tuple(accounts))
        return accounts[name]


def _total(transactions: tuple[Transaction, ...]) -> Decimal:
    return sum((t.amount for t in transactions), start=Decimal(0))
