"""A transaction repository that keeps transactions in a DuckDB database."""

import duckdb

from penniless.adapters.driven.duckdb_storage.database import (
    transaction as duckdb_transaction,
)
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

    def add_all(self, transactions: tuple[Transaction, ...]) -> None:
        """Store all the transactions, or store none of them.

        The method stores the transactions in one database transaction. If
        the method cannot store one of them, it rolls back and stores none.

        The connection must not be between BEGIN and COMMIT when you call
        this method, because the method starts and ends its own.

        Args:
            transactions: The transactions to store, in the order to store
                them. If the tuple is empty, the method does nothing.
        """
        if not transactions:
            # executemany rejects an empty list of parameters.
            return
        rows = [
            (t.account, t.started_on, t.description, t.amount) for t in transactions
        ]
        with duckdb_transaction(self._connection):
            self._connection.executemany(
                """
                INSERT INTO transactions (account, started_on, description, amount)
                VALUES (?, ?, ?, ?)
                """,
                rows,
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
