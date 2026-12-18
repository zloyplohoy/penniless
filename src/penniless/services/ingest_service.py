"""The service that ingests exports and converts their stored rows again."""

import hashlib
import io
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import BinaryIO

from penniless.domain import IngestedExport
from penniless.ports import ExportReader, TransactionRepository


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
    """

    inserted: int
    updated: int
    skipped: int
    total: Decimal


@dataclass(frozen=True, slots=True)
class RebuildReport:
    """Tell what one rebuild did.

    Attributes:
        exports: The number of exports whose rows the rebuild converted.
        transactions: The number of stored transactions after the rebuild.
            Two exports that overlap give one transaction for the overlap.
    """

    exports: int
    transactions: int


class IngestService:
    """Read an export, and store its rows, its transactions and a register entry.

    The service can also make all stored transactions again from the stored
    rows. Thus a fix in an export reader applies to exports that are already
    ingested.

    The service uses only the ports. The composition root gives it the
    adapters, so the service does not know the source of the export or the
    type of storage.
    """

    def __init__(
        self,
        reader: ExportReader,
        repository: TransactionRepository,
        clock: Callable[[], datetime],
    ) -> None:
        """Make the service with its dependencies.

        Args:
            reader: Reads the exports of one source.
            repository: Stores the transactions and the ingested exports.
            clock: Gives the current time, with a time zone.
        """
        self._reader = reader
        self._repository = repository
        self._clock = clock

    def ingest(self, export: BinaryIO, name: str, account: str) -> IngestReport:
        """Read one export, and store the export, its rows and its transactions.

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
                to.

        Returns:
            The report of this ingest. It counts only the transactions of this
            export. A transaction that is stored already is updated or
            skipped, not stored a second time. Thus an ingest of the same
            export again inserts nothing.

        Raises:
            InvalidExportError: If the export is bad. The service does not
                change the error of the export reader.
            StorageError: If the repository cannot store the export, its rows
                and its transactions. Then it stores none of them. The service
                does not change the error of the repository.
        """
        content = export.read()
        rows = self._reader.rows(io.BytesIO(content))
        ingested_export = IngestedExport(
            sha256=hashlib.sha256(content).hexdigest(),
            name=name,
            ingested_at=self._clock(),
            account=account,
            source=self._reader.source,
        )
        transactions = self._reader.transactions(rows, ingested_export)
        total = sum((t.amount for t in transactions), start=Decimal(0))
        counts = self._repository.add_export(ingested_export, rows, transactions)
        return IngestReport(
            inserted=counts.inserted,
            updated=counts.updated,
            skipped=counts.skipped,
            total=total,
        )

    def rebuild(self) -> RebuildReport:
        """Convert the stored rows of all exports again, and replace all transactions.

        The service gives the rows of each export to the export reader with
        that export, in the order of the register. It converts all exports before
        it changes the stored transactions. Thus a bad row changes nothing.
        The exports and their rows do not change.

        Returns:
            The report of this rebuild.

        Raises:
            InvalidExportError: If the export reader cannot convert a stored
                row. The service does not change the error of the export
                reader.
            StorageError: If the repository cannot read the rows or replace
                the transactions. The service does not change the error of the
                repository.
        """
        exports = self._repository.list_exports()
        transactions = tuple(
            transaction
            for export in exports
            for transaction in self._reader.transactions(
                self._repository.list_rows(export.sha256), export
            )
        )
        counts = self._repository.replace_transactions(transactions)
        return RebuildReport(exports=len(exports), transactions=counts.inserted)
