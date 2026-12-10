"""Read and write transactions in a SQLite database."""

import sqlite3
from datetime import date
from decimal import Decimal

from penniless.adapters.driven.sqlite_storage.database import database_transaction
from penniless.domain import AMOUNT_QUANTUM, Transaction
from penniless.ports import StorageError


class SQLiteTransactionRepository:
    """Keep transactions in a caller-owned SQLite connection.

    The repository does not open the file, apply scripts, or close the
    connection. amount holds the number of AMOUNT_QUANTUM steps in the
    transaction amount.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Bind this repository to an open connection.

        Args:
            connection: A connection on the current schema. The caller owns it.
        """
        self._connection = connection

    def add_all(self, transactions: tuple[Transaction, ...]) -> None:
        """Insert the given transactions in one database transaction.

        An empty tuple returns without a write. started_on is stored as ISO
        text. amount is stored as an integer step count. Call add_all only
        when the connection has no open database transaction.

        Args:
            transactions: Transactions in the order to insert them. list_all
                returns that same order.

        Raises:
            StorageError: The connection is closed, or the database is locked.
                None of the given transactions are stored.
            sqlite3.IntegrityError: A constraint rejects one transaction.
                None of the given transactions are stored.
        """
        if not transactions:
            return
        # sqlite3 has no Decimal binding. Its default date adapter warns, and
        # pytest treats that warning as an error.
        parameters = [
            (
                transaction.account,
                transaction.started_on.isoformat(),
                transaction.description,
                int((transaction.amount / AMOUNT_QUANTUM).to_integral_value()),
            )
            for transaction in transactions
        ]
        try:
            with database_transaction(self._connection):
                self._connection.executemany(
                    """
                    INSERT INTO transactions (account, started_on, description, amount)
                    VALUES (?, ?, ?, ?)
                    """,
                    parameters,
                )
        except sqlite3.Error as err:
            _raise_if_storage_failure(err, "store")
            raise

    def list_all(self) -> tuple[Transaction, ...]:
        """Build a Transaction for each stored transaction, oldest insert first.

        started_on comes back from ISO text. amount comes back from the integer
        step count.

        Returns:
            The stored transactions, in insert order.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            result = self._connection.execute(
                """
                SELECT account, started_on, description, amount
                FROM transactions
                ORDER BY id
                """
            ).fetchall()
        except sqlite3.Error as err:
            _raise_if_storage_failure(err, "read")
            raise
        return tuple(
            Transaction(
                account=account,
                started_on=date.fromisoformat(started_on),
                description=description,
                amount=Decimal(amount) * AMOUNT_QUANTUM,
            )
            for account, started_on, description, amount in result
        )


def _raise_if_storage_failure(err: sqlite3.Error, action: str) -> None:
    # A missing table is OperationalError as well. Only a closed connection
    # and a lock are storage failures.
    closed = "closed database" in str(err)
    locked = getattr(err, "sqlite_errorname", None) in {"SQLITE_BUSY", "SQLITE_LOCKED"}
    if closed or locked:
        raise StorageError(f"cannot {action} the transactions: {err}") from err
