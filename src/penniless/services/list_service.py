"""The service that gives the stored transactions."""

from penniless.domain import Transaction
from penniless.ports import TransactionRepository


class ListService:
    """Give all stored transactions.

    The service uses only the repository port. The composition root gives it
    the adapter, so the service does not know the type of storage.
    """

    def __init__(self, repository: TransactionRepository) -> None:
        """Make the service with its dependency.

        Args:
            repository: Gives the stored transactions.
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
