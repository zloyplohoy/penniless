"""SQLite repository checks that tests/test_transaction_repository.py does not make."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import migrate, open_database
from penniless.adapters.driven.sqlite_storage.migrations import MIGRATIONS
from penniless.adapters.driven.sqlite_storage.report_queries import (
    SQLiteReportQueries,
)
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    ExportRow,
    IngestedExport,
    SourceRow,
    Transaction,
)
from penniless.ports import MonthlyTotals, StorageError, StoredCounts

EXPORT = IngestedExport(
    sha256="a" * 64,
    name="revolut-export.csv",
    ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
    account="account-a",
    source="Revolut CSV",
)
ROW = ExportRow(line=2, cells={"Description": "Café", "Amount": "-38.00"})
SOURCE = SourceRow(sha256=EXPORT.sha256, line=ROW.line)
TRANSIT = Transaction(
    "account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"), "key-1", SOURCE
)


def test_the_stored_values_survive_reopening_the_database(tmp_path: Path) -> None:
    """A second open of the same file gives back what the first open stored.

    The export has a time zone other than UTC, a cell has a letter that is not
    ASCII, and one amount is at the limit. Transaction equality skips
    source_row, so the test compares the source rows on their own.
    """
    path = tmp_path / "penniless.sqlite"
    stockholm_winter = timezone(timedelta(hours=1))
    export = replace(
        EXPORT, ingested_at=datetime(2026, 12, 17, 11, 0, 5, tzinfo=stockholm_winter)
    )
    rows = (ROW, replace(ROW, line=3), replace(ROW, line=4))
    stored = (
        TRANSIT,
        Transaction(
            "account-a",
            date(2026, 10, 2),
            "Salary",
            Decimal("25000.00"),
            "key-2",
            replace(SOURCE, line=3),
        ),
        Transaction(
            "account-a",
            date(2026, 10, 3),
            "Limit",
            Decimal("-9999999999999999.99"),
            "key-3",
            replace(SOURCE, line=4),
        ),
    )
    with open_database(path) as connection:
        SQLiteTransactionRepository(connection).add_export(export, rows, stored)

    with open_database(path) as connection:
        repository = SQLiteTransactionRepository(connection)
        assert repository.list_all() == stored
        assert [t.source_row for t in repository.list_all()] == [
            t.source_row for t in stored
        ]
        assert repository.list_exports() == (export,)
        assert repository.list_rows(export.sha256) == rows


def test_a_database_from_before_rows_keeps_its_exports(tmp_path: Path) -> None:
    """A database made before the rows table gets it, and keeps its exports.

    An export from before has no rows. Its account is the one account of the
    stored transactions. A new export stores its rows.
    """
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:3])
        connection.execute(
            """
            INSERT INTO exports (sha256, name, ingested_at)
            VALUES (?, ?, ?)
            """,
            ("b" * 64, "old.csv", "2026-12-16T10:00:00+00:00"),
        )
        connection.execute(
            """
            INSERT INTO transactions (account, started_on, description, amount)
            VALUES (?, ?, ?, ?)
            """,
            ("account-a", "2026-10-01", "Transit", -3800),
        )

    with open_database(path) as connection:
        repository = SQLiteTransactionRepository(connection)
        repository.add_export(EXPORT, (ROW,), ())

        assert [
            (export.name, export.account) for export in repository.list_exports()
        ] == [("old.csv", "account-a"), ("revolut-export.csv", "account-a")]
        assert repository.list_rows("b" * 64) == ()
        assert repository.list_rows(EXPORT.sha256) == (ROW,)


def test_a_database_from_before_identity_keys_loses_its_transactions(
    tmp_path: Path,
) -> None:
    """A database made before identity keys has no key for its transactions.

    The migration removes them and keeps the exports and their rows. Then an
    add stores transactions by their key, and the monthly report reads them.
    """
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:5])
        connection.execute(
            """
            INSERT INTO exports (sha256, name, ingested_at, account)
            VALUES (?, ?, ?, ?)
            """,
            (EXPORT.sha256, EXPORT.name, "2026-12-17T10:00:00+00:00", "account-a"),
        )
        connection.execute(
            """
            INSERT INTO export_rows (export_id, line, cells)
            VALUES (1, 2, '{"Description": "Café", "Amount": "-38.00"}')
            """
        )
        connection.execute(
            """
            INSERT INTO transactions (account, started_on, description, amount)
            VALUES (?, ?, ?, ?)
            """,
            ("account-a", "2026-10-01", "Transit", -3800),
        )

    with open_database(path) as connection:
        repository = SQLiteTransactionRepository(connection)
        assert repository.list_all() == ()
        assert repository.list_exports() == (EXPORT,)
        assert repository.list_rows(EXPORT.sha256) == (ROW,)

        counts = repository.add_export(EXPORT, (ROW,), (TRANSIT, TRANSIT))

        assert counts == StoredCounts(inserted=1, updated=0, skipped=1)
        assert repository.list_all() == (TRANSIT,)
        assert SQLiteReportQueries(connection).monthly_totals() == (
            MonthlyTotals(
                "account-a", date(2026, 10, 1), Decimal(0), TRANSIT.amount, Decimal(0)
            ),
        )


def test_a_database_from_before_sources_loses_its_transactions(
    tmp_path: Path,
) -> None:
    """A database made before source rows cannot tell the row of a transaction.

    The migration removes the transactions and keeps the exports and their
    rows. Then an add stores each transaction with its source row, and the
    monthly report reads them.
    """
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:6])
        connection.execute(
            """
            INSERT INTO exports (sha256, name, ingested_at, account)
            VALUES (?, ?, ?, ?)
            """,
            (EXPORT.sha256, EXPORT.name, "2026-12-17T10:00:00+00:00", "account-a"),
        )
        connection.execute(
            """
            INSERT INTO export_rows (export_id, line, cells)
            VALUES (1, 2, '{"Description": "Café", "Amount": "-38.00"}')
            """
        )
        connection.execute(
            """
            INSERT INTO transactions
                (account, started_on, description, amount, identity_key)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("account-a", "2026-10-01", "Transit", -3800, "key-1"),
        )

    with open_database(path) as connection:
        repository = SQLiteTransactionRepository(connection)
        assert repository.list_all() == ()
        assert repository.list_exports() == (EXPORT,)
        assert repository.list_rows(EXPORT.sha256) == (ROW,)

        repository.add_export(EXPORT, (ROW,), (TRANSIT,))

        (stored,) = repository.list_all()
        assert stored.source_row == SOURCE
        assert SQLiteReportQueries(connection).monthly_totals() == (
            MonthlyTotals(
                "account-a", date(2026, 10, 1), Decimal(0), TRANSIT.amount, Decimal(0)
            ),
        )


def test_an_export_from_before_export_sources_came_from_the_revolut_csv(
    tmp_path: Path,
) -> None:
    """A database made before the source of each export has only Revolut exports.

    The Revolut CSV export reader was the only export reader then. The
    migration gives that source to each stored export, and keeps its rows.
    """
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:7])
        connection.execute(
            """
            INSERT INTO exports (sha256, name, ingested_at, account)
            VALUES (?, ?, ?, ?)
            """,
            ("b" * 64, "old.csv", "2026-12-16T10:00:00+00:00", "account-a"),
        )
        connection.execute(
            """
            INSERT INTO export_rows (export_id, line, cells)
            VALUES (1, 2, '{"Description": "Café", "Amount": "-38.00"}')
            """
        )

    with open_database(path) as connection:
        repository = SQLiteTransactionRepository(connection)

        assert [
            (export.name, export.source) for export in repository.list_exports()
        ] == [("old.csv", "Revolut CSV")]
        assert repository.list_rows("b" * 64) == (ROW,)


def test_a_database_from_before_accounts_registers_each_stored_account(
    tmp_path: Path,
) -> None:
    """The migration registers the account of each stored export and transaction.

    The empty account of an export from before export accounts is not a name,
    so the migration does not register it.
    """
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:9])
        connection.executemany(
            """
            INSERT INTO exports (sha256, name, ingested_at, account, source)
            VALUES (?, ?, '2026-12-16T10:00:00+00:00', ?, 'Revolut CSV')
            """,
            [("a" * 64, "a.csv", "account-a"), ("b" * 64, "b.csv", "")],
        )
        connection.execute(
            """
            INSERT INTO export_rows (export_id, line, cells)
            VALUES (2, 2, '{}')
            """
        )
        connection.execute(
            """
            INSERT INTO transactions
                (account, started_on, description, amount, identity_key,
                 export_row_id)
            VALUES ('account-b', '2026-10-01', 'Transit', -3800, 'key-1', 1)
            """
        )

    with open_database(path) as connection:
        accounts = SQLiteTransactionRepository(connection).list_accounts()

    assert accounts == ("account-a", "account-b")


CALLS: dict[str, Callable[[SQLiteTransactionRepository], object]] = {
    "store the export and its transactions": lambda r: r.add_export(EXPORT, (), ()),
    "replace the transactions": lambda r: r.replace_transactions(()),
    "read the transactions": lambda r: r.list_all(),
    "replace the transfers": lambda r: r.replace_transfers(()),
    "read the transfers": lambda r: r.list_transfers(),
    "register the account": lambda r: r.add_account(EXPORT.account),
    "read the accounts": lambda r: r.list_accounts(),
    "read the exports": lambda r: r.list_exports(),
    "read the rows": lambda r: r.list_rows(EXPORT.sha256),
}


@pytest.mark.parametrize(("action", "call"), CALLS.items(), ids=list(CALLS))
def test_a_closed_database_raises_storage_error(
    action: str, call: Callable[[SQLiteTransactionRepository], object]
) -> None:
    """Each method on a closed connection raises StorageError from the sqlite3 error."""
    with open_database(Path(":memory:")) as connection:
        repository = SQLiteTransactionRepository(connection)

    with pytest.raises(StorageError, match=f"^cannot {action}: ") as excinfo:
        call(repository)

    assert isinstance(excinfo.value.__cause__, sqlite3.ProgrammingError)


def test_add_export_raises_storage_error_when_the_database_is_locked(
    tmp_path: Path,
) -> None:
    """add_export raises StorageError while another connection holds the write lock.

    The cause is the sqlite3 lock error. After that connection closes, the
    same repository stores the export and the transaction.
    """
    transit = TRANSIT
    path = tmp_path / "penniless.sqlite"
    with open_database(path) as connection:
        connection.execute("PRAGMA busy_timeout = 0")
        repository = SQLiteTransactionRepository(connection)
        other = sqlite3.connect(path, isolation_level=None, timeout=0)
        try:
            other.execute("BEGIN IMMEDIATE")
            with pytest.raises(
                StorageError, match="cannot store the export"
            ) as excinfo:
                repository.add_export(EXPORT, (ROW,), (transit,))
            cause = excinfo.value.__cause__
        finally:
            other.close()

        assert isinstance(cause, sqlite3.OperationalError)
        repository.add_export(EXPORT, (ROW,), (transit,))
        assert repository.list_all() == (transit,)
        assert repository.list_exports() == (EXPORT,)


def test_a_missing_table_is_not_a_storage_error() -> None:
    """A missing table is a bug, so its sqlite3.OperationalError stays as it is.

    All the SQLite adapters turn sqlite3 errors into StorageError the same
    way, so one call checks them.
    """
    connection = sqlite3.connect(":memory:", isolation_level=None)
    try:
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            SQLiteTransactionRepository(connection).list_all()
    finally:
        connection.close()
