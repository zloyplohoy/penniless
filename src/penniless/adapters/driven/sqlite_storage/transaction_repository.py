"""Read and write transactions, ingested exports and rows in a SQLite database."""

import json
import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal

from penniless.adapters.driven.sqlite_storage.database import (
    database_transaction,
    raise_if_storage_failure,
)
from penniless.domain import (
    AMOUNT_QUANTUM,
    ExportRow,
    IngestedExport,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ports import StoredCounts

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
            export_rows.line
        FROM transactions
        JOIN export_rows ON export_rows.id = transactions.export_row_id
        JOIN exports ON exports.id = export_rows.export_id
    )
"""
"""A common table expression: the values of each transaction and its source row.

The columns after id are in the order that _transaction reads.
"""


class SQLiteTransactionRepository:
    """Keep transactions, exports and rows in a caller-owned SQLite connection.

    The repository does not open the file, apply scripts, or close the
    connection. amount holds the number of AMOUNT_QUANTUM steps in the
    transaction amount. export_row_id holds the id of the row in export_rows
    that is the source row of the transaction. ingested_at holds ISO 8601 text in
    UTC. cells holds a JSON object of the cells of one row, in column order.
    transfers holds the ids of the outgoing and the incoming transaction of
    each transfer link.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Bind this repository to an open connection.

        Args:
            connection: A connection on the current schema. The caller owns it.
        """
        self._connection = connection

    def add_export(
        self,
        export: IngestedExport,
        rows: tuple[ExportRow, ...],
        transactions: tuple[Transaction, ...],
    ) -> StoredCounts:
        """Store the export, its rows and transactions in one database transaction.

        If the exports table has a row with the same sha256, keep that row and
        its rows, and do not insert the rows again. Store the transactions by
        their account and identity key: insert a new one, update a stored one
        that has a different value, and skip a stored one that has the same
        values. An insert and an update store the source row, and a skip keeps
        the stored one. An update keeps the id, so list_all keeps the order.
        started_on is stored as ISO text. amount is stored as an integer step
        count. Call add_export only when the connection has no open database
        transaction.

        Args:
            export: The export that the rows and the transactions came from.
            rows: All rows of the export. The tuple can be empty.
            transactions: Transactions in the order to store them. The tuple
                can be empty.

        Returns:
            The number of transactions that were inserted, updated and skipped.

        Raises:
            StorageError: The connection is closed, or the database is locked.
                Nothing is stored.
            sqlite3.IntegrityError: A constraint rejects one transaction, for
                example because its source row is not a stored row, or two rows
                have the same line. Nothing is stored.
        """
        try:
            with database_transaction(self._connection):
                inserted = self._connection.execute(
                    """
                    INSERT INTO exports (sha256, name, ingested_at, account, source)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (sha256) DO NOTHING
                    RETURNING id
                    """,
                    (
                        export.sha256,
                        export.name,
                        export.ingested_at.astimezone(UTC).isoformat(),
                        export.account,
                        export.source,
                    ),
                ).fetchall()
                # No id comes back when the export is stored already. Its rows
                # are stored with it, so they are not inserted again.
                if inserted:
                    ((export_id,),) = inserted
                    self._connection.executemany(
                        """
                        INSERT INTO export_rows (export_id, line, cells)
                        VALUES (?, ?, ?)
                        """,
                        [
                            (
                                export_id,
                                row.line,
                                json.dumps(row.cells, ensure_ascii=False),
                            )
                            for row in rows
                        ],
                    )
                return self._store_transactions(transactions)
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "store the export and its transactions")
            raise

    def replace_transactions(
        self, transactions: tuple[Transaction, ...]
    ) -> StoredCounts:
        """Delete all transactions and store these, in one database transaction.

        Store the transactions by their account and identity key, as
        add_export does. The exports and export_rows tables do not change.
        The delete of the transactions also deletes all transfer links.
        Call replace_transactions only when the connection has no open
        database transaction.

        Args:
            transactions: Transactions in the order to store them. The tuple
                can be empty.

        Returns:
            The number of transactions that were inserted, updated and skipped.

        Raises:
            StorageError: The connection is closed, or the database is locked.
                The transactions table does not change.
            sqlite3.IntegrityError: A constraint rejects one transaction, for
                example because its source row is not a stored row. The
                transactions table does not change.
        """
        try:
            with database_transaction(self._connection):
                self._connection.execute("DELETE FROM transactions")
                return self._store_transactions(transactions)
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "replace the transactions")
            raise

    def _store_transactions(
        self, transactions: tuple[Transaction, ...]
    ) -> StoredCounts:
        count_before = self._count_transactions()
        changes_before = self._connection.total_changes
        # sqlite3 has no Decimal binding. Its default date adapter warns, and
        # pytest treats that warning as an error.
        #
        # A source row that is not stored makes export_row_id NULL. Then the
        # NOT NULL constraint rejects the transaction, also before a skip.
        self._connection.executemany(
            """
            INSERT INTO transactions
                (account, identity_key, started_on, description, amount,
                 export_row_id)
            VALUES (?, ?, ?, ?, ?, (
                SELECT export_rows.id
                FROM export_rows
                JOIN exports ON exports.id = export_rows.export_id
                WHERE exports.sha256 = ? AND export_rows.line = ?
            ))
            ON CONFLICT (account, identity_key) DO UPDATE
            SET started_on    = excluded.started_on,
                description   = excluded.description,
                amount        = excluded.amount,
                export_row_id = excluded.export_row_id
            WHERE (started_on, description, amount)
                IS NOT (excluded.started_on, excluded.description, excluded.amount)
            """,
            [
                (
                    transaction.account,
                    transaction.identity_key,
                    transaction.started_on.isoformat(),
                    transaction.description,
                    int((transaction.amount / AMOUNT_QUANTUM).to_integral_value()),
                    transaction.source_row.sha256,
                    transaction.source_row.line,
                )
                for transaction in transactions
            ],
        )
        # An insert and an update each change one row. A skip changes no row,
        # because the WHERE of the update is false. Only an insert adds a row.
        changed = self._connection.total_changes - changes_before
        inserted = self._count_transactions() - count_before
        return StoredCounts(
            inserted=inserted,
            updated=changed - inserted,
            skipped=len(transactions) - changed,
        )

    def _count_transactions(self) -> int:
        (count,) = self._connection.execute(
            "SELECT count(*) FROM transactions"
        ).fetchone()
        return count

    def list_all(self) -> tuple[Transaction, ...]:
        """Build a Transaction for each stored transaction, oldest first.

        started_on comes back from ISO text. amount comes back from the integer
        step count. source_row comes back from the stored row and its export.

        Returns:
            The stored transactions, in the order of their first insert.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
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
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "read the transactions")
            raise
        return tuple(_transaction(*columns) for columns in result)

    def replace_transfers(self, pairs: tuple[TransferPair, ...]) -> None:
        """Delete all transfer links and store these, in one database transaction.

        Each link stores the ids of the two stored transactions that have the
        account and the identity key of the pair. Call replace_transfers only
        when the connection has no open database transaction.

        Args:
            pairs: All transfer pairs to store. The tuple can be empty.

        Raises:
            StorageError: The connection is closed, or the database is locked.
                The links do not change.
            sqlite3.IntegrityError: A constraint rejects one pair, for example
                because it names a transaction that is not stored. The links
                do not change.
        """
        try:
            with database_transaction(self._connection):
                self._connection.execute("DELETE FROM transfers")
                # A transaction that is not stored makes the id NULL. Then the
                # NOT NULL constraint rejects the link.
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
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "replace the transfers")
            raise

    def list_transfers(self) -> tuple[TransferPair, ...]:
        """Build a TransferPair with the stored transactions for each link.

        Returns:
            The pairs, sorted by the started-on date, then by the account and
            the identity key of the outgoing transaction.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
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
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "read the transfers")
            raise
        return tuple(
            TransferPair(
                outgoing=_transaction(*columns[:7]),
                incoming=_transaction(*columns[7:]),
            )
            for columns in result
        )

    def add_account(self, account: str) -> bool:
        """Insert the account into the accounts table, if it is not there.

        Args:
            account: The name of the account.

        Returns:
            True if the account is new, False if it was registered already.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            inserted = self._connection.execute(
                """
                INSERT INTO accounts (name)
                VALUES (?)
                ON CONFLICT (name) DO NOTHING
                RETURNING name
                """,
                (account,),
            ).fetchall()
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "register the account")
            raise
        return bool(inserted)

    def list_accounts(self) -> tuple[str, ...]:
        """Return the names in the accounts table, sorted.

        Returns:
            The names of the registered accounts.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            result = self._connection.execute(
                """
                SELECT name
                FROM accounts
                ORDER BY name
                """
            ).fetchall()
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "read the accounts")
            raise
        return tuple(name for (name,) in result)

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
                SELECT sha256, name, ingested_at, account, source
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
                account=account,
                source=source,
            )
            for sha256, name, ingested_at, account, source in result
        )

    def list_rows(self, sha256: str) -> tuple[ExportRow, ...]:
        """Build an ExportRow for each stored row of one export, in line order.

        cells comes back from JSON text, in column order.

        Args:
            sha256: The SHA-256 hash of the export.

        Returns:
            The rows of the export, or an empty tuple for an unknown sha256.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            result = self._connection.execute(
                """
                SELECT export_rows.line, export_rows.cells
                FROM export_rows
                JOIN exports ON exports.id = export_rows.export_id
                WHERE exports.sha256 = ?
                ORDER BY export_rows.line
                """,
                (sha256,),
            ).fetchall()
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "read the rows")
            raise
        return tuple(
            ExportRow(line=line, cells=json.loads(cells)) for line, cells in result
        )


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
