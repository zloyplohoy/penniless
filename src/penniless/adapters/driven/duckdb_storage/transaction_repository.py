"""A transaction repository that keeps transactions in a DuckDB database."""

import duckdb

from penniless.domain import Transaction


class DuckDBTransactionRepository:
    """Keep transactions in the transactions table of a DuckDB database.

    This class implements the `TransactionRepository` port. It uses a
    connection that it gets from its caller. It does not open, migrate or
    close the connection.
    """

    def __init__(self, connection: duckdb.DuckDBPyConnection) -> None:
        """Make the repository on an open connection.

        Args:
            connection: A connection to a database that has the latest
                schema. The caller owns it.
        """
        self._connection = connection

    def add(self, transaction: Transaction) -> None:
        """Store one transaction.

        Args:
            transaction: The transaction to store.
        """
        self._connection.execute(
            """
            INSERT INTO transactions (account, started_on, description, amount)
            VALUES (?, ?, ?, ?)
            """,
            (
                transaction.account,
                transaction.started_on,
                transaction.description,
                transaction.amount,
            ),
        )

    def list_all(self) -> tuple[Transaction, ...]:
        """Return all stored transactions.

        Returns:
            All transactions in the repository, in the order they were added.
        """
        rows = self._connection.execute(
            """
            SELECT account, started_on, description, amount
            FROM transactions
            ORDER BY id
            """
        ).fetchall()
        return tuple(
            Transaction(
                account=account,
                started_on=started_on,
                description=description,
                amount=amount,
            )
            for account, started_on, description, amount in rows
        )
