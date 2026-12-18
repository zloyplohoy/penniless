"""The service that ingests exports and converts their stored rows again."""

import hashlib
import io
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import BinaryIO

from penniless.domain import IngestedExport, match_transfers
from penniless.ports import ExportReader, InvalidExportError, TransactionRepository

_UNKNOWN_SOURCE = "Unknown source"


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
        exports: The number of exports whose rows the rebuild converted.
        transactions: The number of stored transactions after the rebuild.
            Two exports that overlap give one transaction for the overlap.
        transfers: The number of stored transfer pairs after the rebuild.
    """

    exports: int
    transactions: int
    transfers: int


class IngestService:
    """Read an export, and store its rows, its transactions and a register entry.

    The service can also make all stored transactions again from the stored
    rows. Thus a fix in an export reader applies to exports that are already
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
    type of storage. The service asks each export reader if it recognizes
    an export. Thus a new source needs a new export reader in the
    composition root, and no change to the service.
    """

    def __init__(
        self,
        readers: tuple[ExportReader, ...],
        repository: TransactionRepository,
        clock: Callable[[], datetime],
    ) -> None:
        """Make the service with its dependencies.

        Args:
            readers: The export readers, one for each source. Each one has a
                different source.
            repository: Stores the transactions and the ingested exports.
            clock: Gives the current time, with a time zone.

        Raises:
            ValueError: If two export readers have the same source.
        """
        sources = [reader.source for reader in readers]
        repeated_sources = sorted(
            {source for source in sources if sources.count(source) > 1}
        )
        if repeated_sources:
            raise ValueError(
                "readers must each have a different source, got"
                f" {', '.join(repeated_sources)} two or more times"
            )
        self._readers = {reader.source: reader for reader in readers}
        self._repository = repository
        self._clock = clock

    def add_account(self, account: str) -> bool:
        """Register an account, so that exports of that account can be ingested.

        Registering the same account again changes nothing.

        Args:
            account: The name of the account.

        Returns:
            True if the account is new, False if it was registered already.

        Raises:
            ValueError: If the account is blank.
            StorageError: If the repository cannot register the account. The
                service does not change the error of the repository.
        """
        if not account.strip():
            raise ValueError(f"account must not be blank, got {account!r}")
        return self._repository.add_account(account)

    def ingest(self, export: BinaryIO, name: str, account: str) -> IngestReport:
        """Read one export, and store the export, its rows and its transactions.

        The service uses the one export reader that recognizes the export.
        The register keeps the source of that export reader with the export.

        The service reads the whole export before it stores a row or a
        transaction. Thus a bad export stores no rows and no transactions, and
        does not go in the register of ingested exports. The register
        identifies the export by the SHA-256 hash of its bytes.

        Args:
            export: The export as a binary stream. The caller owns the stream:
                the caller opens it and closes it. This method reads it to the
                end and does not close it.
            name: The name of the export file, without its folder.
            account: The account that all transactions of the export belong
                to. It must be registered.

        Returns:
            The report of this ingest. It counts only the transactions of this
            export. A transaction that is stored already is updated or
            skipped, not stored a second time. Thus an ingest of the same
            export again inserts nothing.

        Raises:
            UnknownAccountError: If the account is not registered. Then the
                service reads nothing and stores nothing.
            InvalidExportError: If no export reader recognizes the export.
                Then the source of the error is "Unknown source", and the
                problem names the known sources. Also if the export is bad.
                Then the service does not change the error of the export
                reader.
            StorageError: If the repository cannot store the export, its rows
                and its transactions. Then it stores none of them. Also if the
                repository cannot read the transactions or store the transfer
                links. Then the export and its transactions stay stored, and
                the stored links do not change. The service does not change
                the error of the repository.
            RuntimeError: If two or more export readers recognize the export.
                This is a bug in an export reader.
        """
        registered = self._repository.list_accounts()
        if account not in registered:
            raise UnknownAccountError(account, registered)
        content = export.read()
        reader = self._reader_for(content)
        rows = reader.rows(io.BytesIO(content))
        ingested_export = IngestedExport(
            sha256=hashlib.sha256(content).hexdigest(),
            name=name,
            ingested_at=self._clock(),
            account=account,
            source=reader.source,
        )
        transactions = reader.transactions(rows, ingested_export)
        total = sum((t.amount for t in transactions), start=Decimal(0))
        counts = self._repository.add_export(ingested_export, rows, transactions)
        return IngestReport(
            inserted=counts.inserted,
            updated=counts.updated,
            skipped=counts.skipped,
            total=total,
            transfers=self._store_transfers(),
        )

    def rebuild(self) -> RebuildReport:
        """Convert the stored rows of all exports again, and replace all transactions.

        The service gives the rows of each export to the export reader of
        the source of that export, with that export, in the order of the
        register. It converts all exports before it changes the stored
        transactions. Thus a bad row changes nothing. The exports and their
        rows do not change.

        Returns:
            The report of this rebuild.

        Raises:
            InvalidExportError: If no export reader has the source of a stored
                export. Also if the export reader cannot convert a stored
                row. Then the service does not change the error of the export
                reader.
            StorageError: If the repository cannot read the rows, replace
                the transactions, or store the transfer links. The service
                does not change the error of the repository.
        """
        exports = self._repository.list_exports()
        transactions = tuple(
            transaction
            for export in exports
            for transaction in self._stored_reader_for(export).transactions(
                self._repository.list_rows(export.sha256), export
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

    def _reader_for(self, content: bytes) -> ExportReader:
        readers = [
            reader
            for reader in self._readers.values()
            if reader.recognizes(io.BytesIO(content))
        ]
        if not readers:
            raise InvalidExportError(
                _UNKNOWN_SOURCE,
                f"export must be from one of the sources {self._known_sources()},"
                " got none of them",
            )
        if len(readers) > 1:
            raise RuntimeError(
                "export must be recognized by one export reader, got the sources"
                f" {', '.join(reader.source for reader in readers)}"
            )
        return readers[0]

    def _stored_reader_for(self, export: IngestedExport) -> ExportReader:
        reader = self._readers.get(export.source)
        if reader is None:
            raise InvalidExportError(
                export.source,
                f"source of the export {export.name!r} must be one of the sources"
                f" {self._known_sources()}, got {export.source!r}",
            )
        return reader

    def _known_sources(self) -> str:
        return ", ".join(self._readers)
