"""The service that ingests one export."""

from dataclasses import dataclass
from decimal import Decimal
from typing import BinaryIO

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
    """Read an export and store its transactions.

    The service uses only the ports. The composition root gives it the
    adapters, so the service does not know the source of the export or the
    type of storage.
    """

    def __init__(self, reader: ExportReader, repository: TransactionRepository) -> None:
        """Make the service with its dependencies.

        Args:
            reader: Reads the exports of one source.
            repository: Stores the transactions.
        """
        self._reader = reader
        self._repository = repository

    def ingest(self, export: BinaryIO, account: str) -> IngestReport:
        """Read one export and store each of its transactions.

        The service reads the whole export before it stores a transaction.
        Thus a bad export stores no transactions.

        Args:
            export: The export as a binary stream. The caller owns the stream:
                the caller opens it and closes it. This method does not close
                it.
            account: The account that all transactions of the export belong
                to.

        Returns:
            The report of this ingest. It counts only the transactions of this
            export.

        Raises:
            InvalidExportError: If the export is bad. The service does not
                change the error of the export reader.
            StorageError: If the repository cannot store the transactions.
                Then it stores none of them. The service does not change the
                error of the repository.
        """
        transactions = self._reader.read(export, account)
        total = sum((t.amount for t in transactions), start=Decimal(0))
        self._repository.add_all(transactions)
        return IngestReport(inserted=len(transactions), total=total)
