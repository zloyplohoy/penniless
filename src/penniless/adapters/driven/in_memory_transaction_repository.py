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

    def add_all(self, transactions: tuple[Transaction, ...]) -> None:
        """Store all the transactions, or store none of them.

        Adding items to a list in memory cannot fail partway, so the method
        always stores all of them.

        Args:
            transactions: The transactions to store, in the order to store
                them.
        """
        self._items.extend(transactions)

    def list_all(self) -> tuple[Transaction, ...]:
        """Return all stored transactions.

        Returns:
            All transactions in the repository, in the order they were added.
        """
        return tuple(self._items)
