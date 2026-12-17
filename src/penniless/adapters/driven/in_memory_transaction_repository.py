"""A transaction repository that keeps transactions in memory."""

from penniless.domain import ExportRow, IngestedExport, Transaction


class InMemoryTransactionRepository:
    """Keep transactions, ingested exports and their rows in memory.

    This class implements the `TransactionRepository` port. It does not keep
    the data after the process stops. Use it in tests and as a simple
    reference implementation of the port.
    """

    def __init__(self) -> None:
        """Make an empty repository."""
        self._items: list[Transaction] = []
        self._exports: list[IngestedExport] = []
        self._rows: dict[str, tuple[ExportRow, ...]] = {}

    def add_export(
        self,
        export: IngestedExport,
        rows: tuple[ExportRow, ...],
        transactions: tuple[Transaction, ...],
    ) -> None:
        """Store the export, its rows and all its transactions.

        Adding items to a list in memory cannot fail partway, so the method
        always stores all of them. If an export with the same sha256 is
        stored, the method keeps that export and its rows, and does not add
        this export or its rows.

        Args:
            export: The export that the rows and the transactions came from.
            rows: All rows of the export.
            transactions: The transactions to store, in the order to store
                them.
        """
        if export.sha256 not in self._rows:
            self._exports.append(export)
            self._rows[export.sha256] = tuple(sorted(rows, key=lambda row: row.line))
        self._items.extend(transactions)

    def replace_transactions(self, transactions: tuple[Transaction, ...]) -> None:
        """Remove all stored transactions, and store these transactions in their place.

        Args:
            transactions: The transactions to store, in the order to store
                them.
        """
        self._items = list(transactions)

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

    def list_rows(self, sha256: str) -> tuple[ExportRow, ...]:
        """Return the rows of one stored export.

        Args:
            sha256: The SHA-256 hash of the export.

        Returns:
            The rows in the order of their lines, or an empty tuple for an
            unknown sha256.
        """
        return self._rows.get(sha256, ())
