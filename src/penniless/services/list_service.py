"""The service that gives the stored transactions, ingested exports and rows."""

from collections import Counter
from dataclasses import dataclass

from penniless.domain import ExportRow, IngestedExport, Transaction, merchant_key
from penniless.ports import TransactionRepository


@dataclass(frozen=True, slots=True)
class MerchantCount:
    """The number of stored transactions of one merchant key.

    Attributes:
        merchant_key: The merchant key of the descriptions.
        transactions: The number of stored transactions whose description
            gives this merchant key.
    """

    merchant_key: str
    transactions: int


class ListService:
    """Give the stored transactions, the register of exports, and their rows.

    The service uses only the repository port. The composition root gives it
    the adapter, so the service does not know the type of storage.
    """

    def __init__(self, repository: TransactionRepository) -> None:
        """Make the service with its dependency.

        Args:
            repository: Gives the stored transactions and exports.
        """
        self._repository = repository

    def list_transactions(self) -> tuple[Transaction, ...]:
        """Return all stored transactions, in the order they were stored.

        Returns:
            The stored transactions.

        Raises:
            StorageError: If the repository cannot read the transactions. The
                service does not change the error of the repository.
        """
        return self._repository.list_all()

    def list_merchants(self) -> tuple[MerchantCount, ...]:
        """Return each merchant key of the stored transactions, with its count.

        Transfers are counted too.

        Returns:
            One item for each merchant key, sorted by the count from high to
            low, then by the merchant key.

        Raises:
            StorageError: If the repository cannot read the transactions. The
                service does not change the error of the repository.
        """
        counts = Counter(
            merchant_key(transaction.description)
            for transaction in self._repository.list_all()
        )
        return tuple(
            MerchantCount(key, count)
            for key, count in sorted(
                counts.items(), key=lambda item: (-item[1], item[0])
            )
        )

    def list_accounts(self) -> tuple[str, ...]:
        """Return the names of the registered accounts, sorted.

        Returns:
            The names of the registered accounts.

        Raises:
            StorageError: If the repository cannot read the accounts. The
                service does not change the error of the repository.
        """
        return self._repository.list_accounts()

    def list_exports(self) -> tuple[IngestedExport, ...]:
        """Return the register of ingested exports, in the order of first ingestion.

        Returns:
            One export for each different file content.

        Raises:
            StorageError: If the repository cannot read the exports. The
                service does not change the error of the repository.
        """
        return self._repository.list_exports()

    def list_rows(self, sha256: str) -> tuple[ExportRow, ...]:
        """Return the rows of one ingested export, in line order.

        Args:
            sha256: The SHA-256 hash of the export.

        Returns:
            The rows of the export, or an empty tuple for an unknown sha256.

        Raises:
            StorageError: If the repository cannot read the rows. The service
                does not change the error of the repository.
        """
        return self._repository.list_rows(sha256)
