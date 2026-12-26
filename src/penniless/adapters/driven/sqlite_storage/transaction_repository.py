"""Read and write transactions and ingested exports in a SQLite database."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal

from penniless.adapters.driven.sqlite_storage.database import (
    database_transaction,
    storage_failures,
)
from penniless.domain import (
    AMOUNT_QUANTUM,
    Account,
    AccountType,
    IngestedExport,
    Period,
    SourceRow,
    Transaction,
    TransferPair,
)

_STORED_TRANSACTIONS = """
    stored_transactions AS (
        SELECT
            transactions.id,
            transactions.account,
            transactions.started_on,
            transactions.description,
            transactions.amount,
            transactions.identity_key,
            exports.sha256,
            transactions.line
        FROM transactions
        JOIN exports ON exports.id = transactions.export_id
    )
"""


class SQLiteExportChange:
    """Write exports and transactions in an open database transaction.

    SQLiteTransactionRepository.exclusive_change makes this object, and it
    begins, commits and rolls back.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Bind this change to a connection with an open database transaction.

        Args:
            connection: The connection that holds the write lock.
        """
        self._connection = connection

    def add_export(
        self,
        export: IngestedExport,
        content: bytes,
        transactions: tuple[Transaction, ...],
        pairs: tuple[TransferPair, ...],
    ) -> None:
        """Insert the export and replace the rest.

        Args:
            export: The new export.
            content: The bytes of the export file.
            transactions: All transactions, in the order to store them.
            pairs: All transfer pairs in these transactions.

        Raises:
            sqlite3.IntegrityError: A constraint rejects the export, a
                transaction or a pair.
        """
        self._connection.execute(
            """
            INSERT INTO exports
                (sha256, name, ingested_at, account, content)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                export.sha256,
                export.name,
                export.ingested_at.astimezone(UTC).isoformat(),
                export.account,
                content,
            ),
        )
        if export.period is not None:
            self.set_period(export.sha256, export.period)
        self.replace_transactions(transactions, pairs)

    def replace_transactions(
        self, transactions: tuple[Transaction, ...], pairs: tuple[TransferPair, ...]
    ) -> None:
        """Delete all transactions and links, and insert the new ones.

        Args:
            transactions: All transactions, in the order to store them.
            pairs: All transfer pairs in these transactions.

        Raises:
            sqlite3.IntegrityError: A constraint rejects a transaction or a
                pair.
        """
        # The delete of a transaction also deletes its links.
        self._connection.execute("DELETE FROM transactions")
        # sqlite3 has no Decimal binding. Its default date adapter warns, and
        # pytest treats that warning as an error.
        self._connection.executemany(
            """
            INSERT INTO transactions
                (account, identity_key, started_on, description, amount,
                 export_id, line)
            VALUES (?, ?, ?, ?, ?, (
                SELECT id FROM exports WHERE sha256 = ?
            ), ?)
            """,
            [
                (
                    transaction.account,
                    transaction.identity_key,
                    transaction.started_on.isoformat(),
                    transaction.description,
                    int(transaction.amount / AMOUNT_QUANTUM),
                    transaction.source_row.sha256,
                    transaction.source_row.line,
                )
                for transaction in transactions
            ],
        )
        self._connection.executemany(
            """
            INSERT INTO transfers (outgoing_id, incoming_id)
            VALUES (
                (SELECT id FROM transactions
                 WHERE account = ? AND identity_key = ?),
                (SELECT id FROM transactions
                 WHERE account = ? AND identity_key = ?)
            )
            """,
            [
                (
                    pair.outgoing.account,
                    pair.outgoing.identity_key,
                    pair.incoming.account,
                    pair.incoming.identity_key,
                )
                for pair in pairs
            ],
        )

    def move_export(
        self,
        sha256: str,
        account: str,
        transactions: tuple[Transaction, ...],
        pairs: tuple[TransferPair, ...],
    ) -> None:
        """Update the account and replace the rest.

        Args:
            sha256: The SHA-256 hash of a stored export.
            account: The name of the new account.
            transactions: All transactions, in the order to store them.
            pairs: All transfer pairs in these transactions.

        Raises:
            sqlite3.IntegrityError: A constraint rejects the account, a
                transaction or a pair.
        """
        self._connection.execute(
            "UPDATE exports SET account = ? WHERE sha256 = ?", (account, sha256)
        )
        self.replace_transactions(transactions, pairs)

    def set_period(self, sha256: str, period: Period) -> None:
        """Update the first and the last day of the export.

        Args:
            sha256: The SHA-256 hash of a stored export.
            period: The new period.
        """
        self._connection.execute(
            "UPDATE exports SET first_day = ?, last_day = ? WHERE sha256 = ?",
            (period.first_day.isoformat(), period.last_day.isoformat(), sha256),
        )

    def remove_export(
        self,
        sha256: str,
        transactions: tuple[Transaction, ...],
        pairs: tuple[TransferPair, ...],
    ) -> None:
        """Delete the export and replace the rest.

        Args:
            sha256: The SHA-256 hash of a stored export.
            transactions: All transactions, in the order to store them.
            pairs: All transfer pairs in these transactions.

        Raises:
            sqlite3.IntegrityError: A transaction has its source row in the
                export, or a constraint rejects a transaction or a pair.
        """
        # The stored transactions refer to the export, so they go first.
        self.replace_transactions(transactions, pairs)
        self._connection.execute("DELETE FROM exports WHERE sha256 = ?", (sha256,))


class SQLiteTransactionRepository:
    """Keep transactions and exports in a caller-owned SQLite connection.

    The repository does not open the file, apply scripts, or close the
    connection. amount holds the number of AMOUNT_QUANTUM steps in the
    transaction amount. export_id and line hold the source row of the
    transaction. ingested_at holds ISO 8601 text in UTC. first_day and
    last_day hold the period as ISO 8601 text, or NULL for an export from
    before periods were stored. content holds the bytes of the export file.
    transfers holds the ids of the outgoing and the incoming transaction of
    each transfer link.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Bind this repository to an open connection.

        Args:
            connection: A connection on the current schema. The caller owns it.
        """
        self._connection = connection

    @contextmanager
    def exclusive_change(self) -> Generator[SQLiteExportChange]:
        """Hold the write lock, and commit all writes of the block together.

        Yields:
            The object that writes on this connection.

        Raises:
            StorageError: The connection is closed, or the database is locked.
                Nothing changes.
        """
        with (
            storage_failures("change the exports"),
            database_transaction(self._connection),
        ):
            yield SQLiteExportChange(self._connection)

    def list_all(self) -> tuple[Transaction, ...]:
        """Build a Transaction for each stored transaction, oldest first.

        started_on comes back from ISO text. amount comes back from the integer
        step count. source_row comes back from the stored line and its export.

        Returns:
            The stored transactions, in the order of their insert.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("read the transactions"):
            result = self._connection.execute(
                f"""
                WITH {_STORED_TRANSACTIONS}
                SELECT
                    account, started_on, description, amount, identity_key,
                    sha256, line
                FROM stored_transactions
                ORDER BY id
                """
            ).fetchall()
        return tuple(_transaction(*columns) for columns in result)

    def list_transfers(self) -> tuple[TransferPair, ...]:
        """Build a TransferPair with the stored transactions for each link.

        Returns:
            The pairs, sorted by the started-on date, then by the account and
            the identity key of the outgoing transaction.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("read the transfers"):
            result = self._connection.execute(
                f"""
                WITH {_STORED_TRANSACTIONS}
                SELECT
                    o.account, o.started_on, o.description, o.amount,
                    o.identity_key, o.sha256, o.line,
                    i.account, i.started_on, i.description, i.amount,
                    i.identity_key, i.sha256, i.line
                FROM transfers
                JOIN stored_transactions AS o ON o.id = transfers.outgoing_id
                JOIN stored_transactions AS i ON i.id = transfers.incoming_id
                ORDER BY o.started_on, o.account, o.identity_key
                """
            ).fetchall()
        return tuple(
            TransferPair(
                outgoing=_transaction(*columns[:7]),
                incoming=_transaction(*columns[7:]),
            )
            for columns in result
        )

    def add_account(self, account: Account) -> bool:
        """Insert the account into the accounts table, if its name is not there.

        Args:
            account: The account.

        Returns:
            True if the account is new, False if it was registered already.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("register the account"):
            inserted = self._connection.execute(
                """
                INSERT INTO accounts (name, type)
                VALUES (?, ?)
                ON CONFLICT (name) DO NOTHING
                RETURNING name
                """,
                (account.name, account.type),
            ).fetchall()
        return bool(inserted)

    def list_accounts(self) -> tuple[Account, ...]:
        """Build an Account for each row of the accounts table, sorted by name.

        Returns:
            The registered accounts.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("read the accounts"):
            result = self._connection.execute(
                """
                SELECT name, type
                FROM accounts
                ORDER BY name
                """
            ).fetchall()
        return tuple(Account(name, AccountType(type_)) for name, type_ in result)

    def list_exports(self) -> tuple[IngestedExport, ...]:
        """Build an IngestedExport for each row of the exports table, oldest first.

        ingested_at comes back from ISO text, in UTC. The period comes back
        from the two ISO texts, or as None if they are NULL.

        Returns:
            The stored exports, in insert order.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("read the exports"):
            result = self._connection.execute(
                """
                SELECT sha256, name, ingested_at, account, first_day, last_day
                FROM exports
                ORDER BY id
                """
            ).fetchall()
        return tuple(
            IngestedExport(
                sha256=sha256,
                name=name,
                ingested_at=datetime.fromisoformat(ingested_at),
                account=account,
                period=None
                if first_day is None
                else Period(
                    first_day=date.fromisoformat(first_day),
                    last_day=date.fromisoformat(last_day),
                ),
            )
            for sha256, name, ingested_at, account, first_day, last_day in result
        )

    def export_content(self, sha256: str) -> bytes:
        """Return the content column of one export.

        Args:
            sha256: The SHA-256 hash of a stored export.

        Returns:
            The bytes of the export file.

        Raises:
            StorageError: The connection is closed, or the database is locked.
            ValueError: No stored export has this sha256.
        """
        with storage_failures("read the export"):
            ((content,),) = self._connection.execute(
                """
                SELECT content
                FROM exports
                WHERE sha256 = ?
                """,
                (sha256,),
            ).fetchall()
        return content


def _transaction(
    account: str,
    started_on: str,
    description: str,
    amount: int,
    identity_key: str,
    sha256: str,
    line: int,
) -> Transaction:
    return Transaction(
        account=account,
        started_on=date.fromisoformat(started_on),
        description=description,
        amount=Decimal(amount) * AMOUNT_QUANTUM,
        identity_key=identity_key,
        source_row=SourceRow(sha256=sha256, line=line),
    )
