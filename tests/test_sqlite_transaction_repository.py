"""SQLite repository checks that the shared port contract does not make."""

import sqlite3
from collections.abc import Callable, Iterator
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
    TransferPair,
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


def test_transactions_survive_reopening_the_database(tmp_path: Path) -> None:
    """A second open of the same file returns the transactions from the first.

    The amount values on disk are integer step counts. The identity key is
    stored as it is. Each transaction keeps its source row.
    """
    path = tmp_path / "penniless.sqlite"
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
        SQLiteTransactionRepository(connection).add_export(EXPORT, rows, stored)

    with open_database(path) as connection:
        repository = SQLiteTransactionRepository(connection)
        assert repository.list_all() == stored
        assert [t.source_row for t in repository.list_all()] == [
            t.source_row for t in stored
        ]
        assert connection.execute(
            """
            SELECT started_on, amount, identity_key
            FROM transactions
            ORDER BY id
            """
        ).fetchall() == [
            ("2026-10-01", -3800, "key-1"),
            ("2026-10-02", 2500000, "key-2"),
            ("2026-10-03", -999999999999999999, "key-3"),
        ]


def test_exports_survive_reopening_the_database(tmp_path: Path) -> None:
    """A second open of the same file returns the export from the first.

    ingested_at is stored as ISO 8601 text in UTC, whatever its time zone was.
    """
    path = tmp_path / "penniless.sqlite"
    stockholm_winter = timezone(timedelta(hours=1))
    export = IngestedExport(
        sha256="a" * 64,
        name="revolut-export.csv",
        ingested_at=datetime(2026, 12, 17, 11, 0, 5, tzinfo=stockholm_winter),
        account="account-a",
        source="Revolut CSV",
    )
    with open_database(path) as connection:
        SQLiteTransactionRepository(connection).add_export(export, (), ())

    with open_database(path) as connection:
        assert SQLiteTransactionRepository(connection).list_exports() == (export,)
        assert connection.execute(
            """
            SELECT sha256, name, ingested_at, source
            FROM exports
            """
        ).fetchall() == [
            ("a" * 64, "revolut-export.csv", "2026-12-17T10:00:05+00:00", "Revolut CSV")
        ]


def test_rows_survive_reopening_the_database(tmp_path: Path) -> None:
    """A second open of the same file returns the rows from the first.

    cells is stored as JSON text. Letters that are not ASCII stay as they are.
    """
    path = tmp_path / "penniless.sqlite"
    with open_database(path) as connection:
        SQLiteTransactionRepository(connection).add_export(EXPORT, (ROW,), ())

    with open_database(path) as connection:
        assert SQLiteTransactionRepository(connection).list_rows(EXPORT.sha256) == (
            ROW,
        )
        assert connection.execute(
            """
            SELECT line, cells
            FROM export_rows
            """
        ).fetchall() == [(2, '{"Description": "Café", "Amount": "-38.00"}')]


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


def test_a_delete_of_the_transactions_deletes_their_transfer_links(
    tmp_path: Path,
) -> None:
    """replace_transactions deletes each row of the transfers table.

    The table keeps no link to a transaction that is not stored, also when the
    same transactions are stored again.
    """
    top_up = replace(TRANSIT, description="Top-up", amount=Decimal("5000.00"))
    outgoing = replace(
        top_up, account="account-b", identity_key="key-2", amount=Decimal("-5000.00")
    )
    with open_database(tmp_path / "penniless.sqlite") as connection:
        repository = SQLiteTransactionRepository(connection)
        repository.add_export(EXPORT, (ROW,), (outgoing, top_up))
        repository.replace_transfers((TransferPair(outgoing, top_up),))

        repository.replace_transactions((outgoing, top_up))

        assert connection.execute("SELECT count(*) FROM transfers").fetchone() == (0,)


@pytest.fixture
def strict_repository(tmp_path: Path) -> Iterator[SQLiteTransactionRepository]:
    """Yield a repository that allows one transaction per description.

    The application schema has no such rule. The index is here so an insert
    can fail on purpose.
    """
    with open_database(tmp_path / "penniless.sqlite") as connection:
        connection.execute(
            "CREATE UNIQUE INDEX one_description ON transactions (description)"
        )
        yield SQLiteTransactionRepository(connection)


def test_a_failed_insert_stores_neither_the_export_nor_the_transactions(
    strict_repository: SQLiteTransactionRepository,
) -> None:
    """A duplicate description drops the export and both of its transactions."""
    first = TRANSIT
    duplicate = replace(first, amount=Decimal("-5.00"), identity_key="key-2")

    with pytest.raises(sqlite3.IntegrityError):
        strict_repository.add_export(EXPORT, (ROW,), (first, duplicate))

    assert strict_repository.list_all() == ()
    assert strict_repository.list_exports() == ()
    assert strict_repository.list_rows(EXPORT.sha256) == ()


def test_a_failed_row_insert_stores_nothing(tmp_path: Path) -> None:
    """Two rows on one line drop the export, its rows and its transactions."""
    transit = TRANSIT
    with open_database(tmp_path / "penniless.sqlite") as connection:
        repository = SQLiteTransactionRepository(connection)

        with pytest.raises(sqlite3.IntegrityError):
            repository.add_export(EXPORT, (ROW, ROW), (transit,))

        assert repository.list_all() == ()
        assert repository.list_exports() == ()
        assert repository.list_rows(EXPORT.sha256) == ()


def test_the_connection_works_after_a_failed_add(
    strict_repository: SQLiteTransactionRepository,
) -> None:
    """After a rejected add_export, the next add_export on that connection is stored."""
    transit = TRANSIT
    salary = replace(transit, description="Salary", identity_key="key-2")
    other_transit = replace(transit, identity_key="key-3")
    with pytest.raises(sqlite3.IntegrityError):
        strict_repository.add_export(EXPORT, (ROW,), (transit, other_transit))

    strict_repository.add_export(EXPORT, (ROW,), (salary,))

    assert strict_repository.list_all() == (salary,)
    assert strict_repository.list_exports() == (EXPORT,)


def test_a_failed_replace_keeps_the_old_transactions(
    strict_repository: SQLiteTransactionRepository,
) -> None:
    """A duplicate description in a replace keeps the transactions from before."""
    transit = TRANSIT
    salary = replace(transit, description="Salary", identity_key="key-2")
    other_salary = replace(salary, identity_key="key-3")
    strict_repository.add_export(EXPORT, (ROW,), (transit,))

    with pytest.raises(sqlite3.IntegrityError):
        strict_repository.replace_transactions((salary, other_salary))

    assert strict_repository.list_all() == (transit,)


def closed_repository(tmp_path: Path) -> SQLiteTransactionRepository:
    """Return a repository whose connection is already closed."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        pass
    return SQLiteTransactionRepository(connection)


def test_add_export_raises_storage_error_if_the_database_fails(
    tmp_path: Path,
) -> None:
    """add_export on a closed connection raises StorageError.

    The cause is the sqlite3 error from that closed connection.
    """
    transit = TRANSIT

    with pytest.raises(StorageError, match="cannot store the export") as excinfo:
        closed_repository(tmp_path).add_export(EXPORT, (), (transit,))

    cause = excinfo.value.__cause__
    assert isinstance(cause, sqlite3.ProgrammingError)
    assert str(cause) == "Cannot operate on a closed database."


def test_replace_transactions_raises_storage_error_if_the_database_fails(
    tmp_path: Path,
) -> None:
    """replace_transactions on a closed connection raises StorageError.

    The cause is the sqlite3 error from that closed connection.
    """
    with pytest.raises(StorageError, match="cannot replace the transactions") as err:
        closed_repository(tmp_path).replace_transactions(())

    assert isinstance(err.value.__cause__, sqlite3.ProgrammingError)


def test_replace_transfers_raises_storage_error_if_the_database_fails(
    tmp_path: Path,
) -> None:
    """replace_transfers on a closed connection raises StorageError.

    The cause is the sqlite3 error from that closed connection.
    """
    with pytest.raises(StorageError, match="cannot replace the transfers") as err:
        closed_repository(tmp_path).replace_transfers(())

    assert isinstance(err.value.__cause__, sqlite3.ProgrammingError)


def test_add_account_raises_storage_error_if_the_database_fails(
    tmp_path: Path,
) -> None:
    """add_account on a closed connection raises StorageError.

    The cause is the sqlite3 error from that closed connection.
    """
    with pytest.raises(StorageError, match="cannot register the account") as err:
        closed_repository(tmp_path).add_account("account-a")

    assert isinstance(err.value.__cause__, sqlite3.ProgrammingError)


LIST_ALL = SQLiteTransactionRepository.list_all
LIST_EXPORTS = SQLiteTransactionRepository.list_exports
LIST_TRANSFERS = SQLiteTransactionRepository.list_transfers
LIST_ACCOUNTS = SQLiteTransactionRepository.list_accounts


def add_account(repository: SQLiteTransactionRepository) -> object:
    """Register the account of EXPORT."""
    return repository.add_account(EXPORT.account)


def list_rows(repository: SQLiteTransactionRepository) -> object:
    """Read the rows of EXPORT."""
    return repository.list_rows(EXPORT.sha256)


@pytest.mark.parametrize(
    ("read", "message"),
    [
        pytest.param(LIST_ALL, "cannot read the transactions", id="list_all"),
        pytest.param(LIST_EXPORTS, "cannot read the exports", id="list_exports"),
        pytest.param(list_rows, "cannot read the rows", id="list_rows"),
        pytest.param(LIST_TRANSFERS, "cannot read the transfers", id="list_transfers"),
        pytest.param(LIST_ACCOUNTS, "cannot read the accounts", id="list_accounts"),
    ],
)
def test_a_read_raises_storage_error_if_the_database_fails(
    tmp_path: Path,
    read: Callable[[SQLiteTransactionRepository], object],
    message: str,
) -> None:
    """A read on a closed connection raises StorageError.

    The cause is the sqlite3 error from that closed connection.
    """
    with pytest.raises(StorageError, match=message) as excinfo:
        read(closed_repository(tmp_path))

    cause = excinfo.value.__cause__
    assert isinstance(cause, sqlite3.ProgrammingError)
    assert str(cause) == "Cannot operate on a closed database."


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
        assert str(cause) == "database is locked"
        repository.add_export(EXPORT, (ROW,), (transit,))
        assert repository.list_all() == (transit,)
        assert repository.list_exports() == (EXPORT,)


@pytest.mark.parametrize(
    "read",
    [LIST_ALL, LIST_EXPORTS, list_rows, LIST_TRANSFERS, LIST_ACCOUNTS, add_account],
    ids=[
        "list_all",
        "list_exports",
        "list_rows",
        "list_transfers",
        "list_accounts",
        "add_account",
    ],
)
def test_a_missing_table_is_not_a_storage_error(
    read: Callable[[SQLiteTransactionRepository], object],
) -> None:
    """A call without its table raises sqlite3.OperationalError."""
    connection = sqlite3.connect(":memory:", isolation_level=None)
    try:
        repository = SQLiteTransactionRepository(connection)
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            read(repository)
    finally:
        connection.close()
