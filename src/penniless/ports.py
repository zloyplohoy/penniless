"""Interfaces that the core uses. Adapters supply the implementations."""

from typing import Protocol

from penniless.domain import Transaction


class TransactionRepository(Protocol):
    """Store transactions and give them back.

    The core uses only this interface. A storage adapter, such as one for DuckDB,
    supplies the implementation.
    """

    def add(self, transaction: Transaction) -> None:
        """Store one transaction.

        Args:
            transaction: The transaction to store.
        """
        ...

    def list_all(self) -> tuple[Transaction, ...]:
        """Return all stored transactions.

        Returns:
            All transactions in the repository, in the order they were added.
            The result is a tuple, so a caller cannot change the stored
            transactions through it.
        """
        ...
