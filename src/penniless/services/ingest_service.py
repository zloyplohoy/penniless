"""The service that ingests exports and reads the stored exports again."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import BinaryIO

from penniless.domain import Account, AccountType, IngestedExport, match_transfers
from penniless.ports import ExportReader, TransactionRepository


class UnknownAccountError(Exception):
    """Tell that an ingest names an account that is not registered.

    Attributes:
        account: The account that the ingest named.
        registered: The names of the registered accounts, sorted.
    """

    def __init__(self, account: str, registered: tuple[str, ...]) -> None:
        """Make the error for one account.

        Args:
            account: The account that the ingest named.
            registered: The names of the registered accounts, sorted.
        """
        super().__init__(f"account must be a registered account, got {account!r}")
        self.account = account
        self.registered = registered


class AccountTypeError(Exception):
    """Tell that a registered account has a different type."""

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


class ExportAccountError(Exception):
    """Tell that an export belongs to a different account already."""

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


@dataclass(frozen=True, slots=True)
class IngestReport:
    """Tell what one ingest did.

    Attributes:
        inserted: The number of new transactions that the ingest stored.
        updated: The number of stored transactions that got new values from
            the export.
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

    The service can also make all stored transactions again from the stored
    exports. Thus a fix in an export reader applies to exports that are already
    ingested.

    After each ingest and rebuild, the service finds the transfer pairs in
    all stored transactions, and replaces the stored transfer links with
    them. A new export can give the other side of a transfer whose first side
    is already stored, so the service examines all transactions, not only
    the new ones. Each step gives the same result when it runs again. Thus if
    the process stops after the transactions are stored and before the links
    are stored, the next ingest or rebuild stores the correct links.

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
            ValueError: If the name is blank.
            AccountTypeError: If the account is registered with a different
                type. Then it keeps that type.
            StorageError: If the repository cannot register the account. The
                service does not change the error of the repository.
        """
        added = self._repository.add_account(Account(name, account_type))
        registered = self._registered_account(name)
        if registered.type is not account_type:
            raise AccountTypeError(registered, account_type)
        return added

    def ingest(self, export: BinaryIO, name: str, account: str) -> IngestReport:
        """Read one export, and store the export and its transactions.

        The type of the account tells which export reader reads the export.
        An export belongs to one account.

        The service reads the whole export before it stores anything. Thus a
        bad export stores no transactions, and does not go in the register of
        ingested exports. The register identifies the export by the SHA-256
        hash of its bytes.

        Args:
            export: The export as a binary stream. The caller owns the stream:
                the caller opens it and closes it. This method reads it to the
                end and does not close it.
            name: The name of the export file, without its folder.
            account: The name of the account that all transactions of the
                export belong to. It must be registered.

        Returns:
            The report of this ingest. It counts only the transactions of this
            export. A transaction that is stored already is updated or
            skipped, not stored a second time. Thus an ingest of the same
            export again inserts nothing.

        Raises:
            UnknownAccountError: If the account is not registered. Then the
                service reads nothing and stores nothing.
            ExportAccountError: If the same export was ingested for a
                different account. Then the service changes nothing.
            InvalidExportError: If the export is bad, or is not an export of
                the type of the account. The service does not change the
                error of the export reader.
            StorageError: If the repository cannot store the export and its
                transactions. Then it stores none of them. Also if the
                repository cannot read the transactions or store the transfer
                links. Then the export and its transactions stay stored, and
                the stored links do not change. The service does not change
                the error of the repository.
        """
        reader = self._readers[self._registered_account(account).type]
        content = export.read()
        ingested_export = IngestedExport(
            sha256=hashlib.sha256(content).hexdigest(),
            name=name,
            ingested_at=self._clock(),
            account=account,
        )
        for stored in self._repository.list_exports():
            if stored.sha256 == ingested_export.sha256 and stored.account != account:
                raise ExportAccountError(stored, account)
        transactions = reader.read(content, ingested_export)
        total = sum((t.amount for t in transactions), start=Decimal(0))
        counts = self._repository.add_export(ingested_export, content, transactions)
        return IngestReport(
            inserted=counts.inserted,
            updated=counts.updated,
            skipped=counts.skipped,
            total=total,
            transfers=self._store_transfers(),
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
            InvalidExportError: If an export reader cannot read a stored
                export. The service does not change the error of the export
                reader.
            StorageError: If the repository cannot read the exports, replace
                the transactions, or store the transfer links. The service
                does not change the error of the repository.
        """
        types = {a.name: a.type for a in self._repository.list_accounts()}
        exports = self._repository.list_exports()
        transactions = tuple(
            transaction
            for export in exports
            for transaction in self._readers[types[export.account]].read(
                self._repository.export_content(export.sha256), export
            )
        )
        counts = self._repository.replace_transactions(transactions)
        return RebuildReport(
            exports=len(exports),
            transactions=counts.inserted,
            transfers=self._store_transfers(),
        )

    def _store_transfers(self) -> int:
        pairs = match_transfers(self._repository.list_all())
        self._repository.replace_transfers(pairs)
        return len(pairs)

    def _registered_account(self, name: str) -> Account:
        accounts = {
            account.name: account for account in self._repository.list_accounts()
        }
        if name not in accounts:
            raise UnknownAccountError(name, tuple(accounts))
        return accounts[name]
