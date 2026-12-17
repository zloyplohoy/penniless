"""The service that ingests one export."""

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
        inserted: The number of transactions that the ingest stored.
        total: The sum of the amounts of all transactions in the export. It
            includes transactions that the ingest did not store.
    """

    inserted: int
    total: Decimal


class IngestService:
    """Read an export, and store its rows, its transactions and a register entry.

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
            export.

        Raises:
            InvalidExportError: If the export is bad. The service does not
                change the error of the export reader.
            StorageError: If the repository cannot store the export, its rows
                and its transactions. Then it stores none of them. The service
                does not change the error of the repository.
        """
        content = export.read()
        rows = self._reader.rows(io.BytesIO(content))
        transactions = self._reader.transactions(rows, account)
        ingested_export = IngestedExport(
            sha256=hashlib.sha256(content).hexdigest(),
            name=name,
            ingested_at=self._clock(),
        )
        total = sum((t.amount for t in transactions), start=Decimal(0))
        self._repository.add_export(ingested_export, rows, transactions)
        return IngestReport(inserted=len(transactions), total=total)
