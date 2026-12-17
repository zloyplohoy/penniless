"""Read and write transactions and ingested exports in a SQLite database."""

import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal

from penniless.adapters.driven.sqlite_storage.database import (
    database_transaction,
    raise_if_storage_failure,
)
from penniless.domain import AMOUNT_QUANTUM, IngestedExport, Transaction


class SQLiteTransactionRepository:
    """Keep transactions and ingested exports in a caller-owned SQLite connection.

    The repository does not open the file, apply scripts, or close the
    connection. amount holds the number of AMOUNT_QUANTUM steps in the
    transaction amount. ingested_at holds ISO 8601 text in UTC.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Bind this repository to an open connection.

        Args:
            connection: A connection on the current schema. The caller owns it.
        """
        self._connection = connection

    def add_export(
        self, export: IngestedExport, transactions: tuple[Transaction, ...]
    ) -> None:
        """Insert the export and its transactions in one database transaction.

        If the exports table has a row with the same sha256, keep that row.
        started_on is stored as ISO text. amount is stored as an integer step
        count. Call add_export only when the connection has no open database
        transaction.

        Args:
            export: The export that the transactions came from.
            transactions: Transactions in the order to insert them. list_all
                returns that same order. The tuple can be empty.

        Raises:
            StorageError: The connection is closed, or the database is locked.
                Neither the export nor the transactions are stored.
            sqlite3.IntegrityError: A constraint rejects one transaction.
                Neither the export nor the transactions are stored.
        """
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
                self._connection.execute(
                    """
                    INSERT INTO exports (sha256, name, ingested_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT (sha256) DO NOTHING
                    """,
                    (
                        export.sha256,
                        export.name,
                        export.ingested_at.astimezone(UTC).isoformat(),
                    ),
                )
                self._connection.executemany(
                    """
                    INSERT INTO transactions (account, started_on, description, amount)
                    VALUES (?, ?, ?, ?)
                    """,
                    parameters,
                )
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "store the export and its transactions")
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
            raise_if_storage_failure(err, "read the transactions")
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

    def list_exports(self) -> tuple[IngestedExport, ...]:
        """Build an IngestedExport for each row of the exports table, oldest first.

        ingested_at comes back from ISO text, in UTC.

        Returns:
            The stored exports, in insert order.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            result = self._connection.execute(
                """
                SELECT sha256, name, ingested_at
                FROM exports
                ORDER BY id
                """
            ).fetchall()
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "read the exports")
            raise
        return tuple(
            IngestedExport(
                sha256=sha256,
                name=name,
                ingested_at=datetime.fromisoformat(ingested_at),
            )
            for sha256, name, ingested_at in result
        )
