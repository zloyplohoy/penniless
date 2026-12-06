"""A transaction repository that keeps transactions in memory."""

from penniless.domain import Transaction


class InMemoryTransactionRepository:
    """Keep transactions in a list in memory.

    This class implements the `TransactionRepository` port. It does not keep
    the transactions after the process stops. Use it in tests and as a simple
    reference implementation of the port.
    """

    def __init__(self) -> None:
        """Make an empty repository."""
        self._items: list[Transaction] = []

    def add(self, transaction: Transaction) -> None:
        """Store one transaction.

        Args:
            transaction: The transaction to store.
        """
        self._items.append(transaction)

    def list_all(self) -> tuple[Transaction, ...]:
        """Return all stored transactions.

        Returns:
            All transactions in the repository, in the order they were added.
        """
        return tuple(self._items)
