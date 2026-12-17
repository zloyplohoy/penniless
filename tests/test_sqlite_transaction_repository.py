"""SQLite repository checks that the shared port contract does not make."""

import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import open_database
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import IngestedExport, Transaction
from penniless.ports import StorageError

EXPORT = IngestedExport(
    sha256="a" * 64,
    name="revolut-export.csv",
    ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
)


def test_transactions_survive_reopening_the_database(tmp_path: Path) -> None:
    """A second open of the same file returns the transactions from the first.

    The amount values on disk are integer step counts.
    """
    path = tmp_path / "penniless.sqlite"
    stored = (
        Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00")),
        Transaction("account-a", date(2026, 10, 2), "Salary", Decimal("25000.00")),
        Transaction(
            "account-a",
            date(2026, 10, 3),
            "Limit",
            Decimal("-9999999999999999.99"),
        ),
    )
    with open_database(path) as connection:
        SQLiteTransactionRepository(connection).add_export(EXPORT, stored)

    with open_database(path) as connection:
        repository = SQLiteTransactionRepository(connection)
        assert repository.list_all() == stored
        assert connection.execute(
            """
            SELECT started_on, amount
            FROM transactions
            ORDER BY id
            """
        ).fetchall() == [
            ("2026-10-01", -3800),
            ("2026-10-02", 2500000),
            ("2026-10-03", -999999999999999999),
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
    )
    with open_database(path) as connection:
        SQLiteTransactionRepository(connection).add_export(export, ())

    with open_database(path) as connection:
        assert SQLiteTransactionRepository(connection).list_exports() == (export,)
        assert connection.execute(
            """
            SELECT sha256, name, ingested_at
            FROM exports
            """
        ).fetchall() == [("a" * 64, "revolut-export.csv", "2026-12-17T10:00:05+00:00")]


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
    first = Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"))
    duplicate = replace(first, amount=Decimal("-5.00"))

    with pytest.raises(sqlite3.IntegrityError):
        strict_repository.add_export(EXPORT, (first, duplicate))

    assert strict_repository.list_all() == ()
    assert strict_repository.list_exports() == ()


def test_the_connection_works_after_a_failed_add(
    strict_repository: SQLiteTransactionRepository,
) -> None:
    """After a rejected add_export, the next add_export on that connection is stored."""
    transit = Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"))
    salary = replace(transit, description="Salary", amount=Decimal("25000.00"))
    with pytest.raises(sqlite3.IntegrityError):
        strict_repository.add_export(EXPORT, (transit, transit))

    strict_repository.add_export(EXPORT, (salary,))

    assert strict_repository.list_all() == (salary,)
    assert strict_repository.list_exports() == (EXPORT,)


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
    transit = Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"))

    with pytest.raises(StorageError, match="cannot store the export") as excinfo:
        closed_repository(tmp_path).add_export(EXPORT, (transit,))

    cause = excinfo.value.__cause__
    assert isinstance(cause, sqlite3.ProgrammingError)
    assert str(cause) == "Cannot operate on a closed database."


LIST_ALL = SQLiteTransactionRepository.list_all
LIST_EXPORTS = SQLiteTransactionRepository.list_exports


@pytest.mark.parametrize(
    ("read", "message"),
    [
        pytest.param(LIST_ALL, "cannot read the transactions", id="list_all"),
        pytest.param(LIST_EXPORTS, "cannot read the exports", id="list_exports"),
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
    transit = Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"))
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
                repository.add_export(EXPORT, (transit,))
            cause = excinfo.value.__cause__
        finally:
            other.close()

        assert isinstance(cause, sqlite3.OperationalError)
        assert str(cause) == "database is locked"
        repository.add_export(EXPORT, (transit,))
        assert repository.list_all() == (transit,)
        assert repository.list_exports() == (EXPORT,)


@pytest.mark.parametrize(
    "read", [LIST_ALL, LIST_EXPORTS], ids=["list_all", "list_exports"]
)
def test_a_missing_table_is_not_a_storage_error(
    read: Callable[[SQLiteTransactionRepository], object],
) -> None:
    """A read without its table raises sqlite3.OperationalError."""
    connection = sqlite3.connect(":memory:", isolation_level=None)
    try:
        repository = SQLiteTransactionRepository(connection)
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            read(repository)
    finally:
        connection.close()
