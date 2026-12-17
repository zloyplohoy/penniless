"""A transaction repository that keeps transactions in memory."""

from penniless.domain import IngestedExport, Transaction


class InMemoryTransactionRepository:
    """Keep transactions and ingested exports in lists in memory.

    This class implements the `TransactionRepository` port. It does not keep
    the data after the process stops. Use it in tests and as a simple
    reference implementation of the port.
    """

    def __init__(self) -> None:
        """Make an empty repository."""
        self._items: list[Transaction] = []
        self._exports: list[IngestedExport] = []

    def add_export(
        self, export: IngestedExport, transactions: tuple[Transaction, ...]
    ) -> None:
        """Store the export and all its transactions.

        Adding items to a list in memory cannot fail partway, so the method
        always stores all of them. If an export with the same sha256 is
        stored, the method keeps that export and does not add this one.

        Args:
            export: The export that the transactions came from.
            transactions: The transactions to store, in the order to store
                them.
        """
        if all(stored.sha256 != export.sha256 for stored in self._exports):
            self._exports.append(export)
        self._items.extend(transactions)

    def list_all(self) -> tuple[Transaction, ...]:
        """Return all stored transactions.

        Returns:
            All transactions in the repository, in the order they were added.
        """
        return tuple(self._items)

    def list_exports(self) -> tuple[IngestedExport, ...]:
        """Return the stored exports.

        Returns:
            One export for each different sha256, in the order they were
            first added.
        """
        return tuple(self._exports)
