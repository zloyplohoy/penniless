"""SQLite repository checks that the shared port contract does not make."""

import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import open_database
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import Transaction
from penniless.ports import StorageError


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
        SQLiteTransactionRepository(connection).add_all(stored)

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


def test_a_failed_insert_stores_none_of_the_transactions(
    strict_repository: SQLiteTransactionRepository,
) -> None:
    """A duplicate description drops both transactions from that add_all."""
    first = Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"))
    duplicate = replace(first, amount=Decimal("-5.00"))

    with pytest.raises(sqlite3.IntegrityError):
        strict_repository.add_all((first, duplicate))

    assert strict_repository.list_all() == ()


def test_the_connection_works_after_a_failed_add(
    strict_repository: SQLiteTransactionRepository,
) -> None:
    """After a rejected add_all, the next add_all on that connection is stored."""
    transit = Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"))
    salary = replace(transit, description="Salary", amount=Decimal("25000.00"))
    with pytest.raises(sqlite3.IntegrityError):
        strict_repository.add_all((transit, transit))

    strict_repository.add_all((salary,))

    assert strict_repository.list_all() == (salary,)


def closed_repository(tmp_path: Path) -> SQLiteTransactionRepository:
    """Return a repository whose connection is already closed."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        pass
    return SQLiteTransactionRepository(connection)


def test_add_all_raises_storage_error_if_the_database_fails(tmp_path: Path) -> None:
    """add_all on a closed connection raises StorageError.

    The cause is the sqlite3 error from that closed connection.
    """
    transit = Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"))

    with pytest.raises(StorageError, match="cannot store the transactions") as excinfo:
        closed_repository(tmp_path).add_all((transit,))

    cause = excinfo.value.__cause__
    assert isinstance(cause, sqlite3.ProgrammingError)
    assert str(cause) == "Cannot operate on a closed database."


def test_list_all_raises_storage_error_if_the_database_fails(tmp_path: Path) -> None:
    """list_all on a closed connection raises StorageError.

    The cause is the sqlite3 error from that closed connection.
    """
    with pytest.raises(StorageError, match="cannot read the transactions") as excinfo:
        closed_repository(tmp_path).list_all()

    cause = excinfo.value.__cause__
    assert isinstance(cause, sqlite3.ProgrammingError)
    assert str(cause) == "Cannot operate on a closed database."


def test_add_all_raises_storage_error_when_the_database_is_locked(
    tmp_path: Path,
) -> None:
    """add_all raises StorageError while another connection holds the write lock.

    The cause is the sqlite3 lock error. After that connection closes, the
    same repository stores the transaction.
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
                StorageError, match="cannot store the transactions"
            ) as excinfo:
                repository.add_all((transit,))
            cause = excinfo.value.__cause__
        finally:
            other.close()

        assert isinstance(cause, sqlite3.OperationalError)
        assert str(cause) == "database is locked"
        repository.add_all((transit,))
        assert repository.list_all() == (transit,)


def test_a_missing_table_is_not_a_storage_error() -> None:
    """list_all without a transactions table raises sqlite3.OperationalError."""
    connection = sqlite3.connect(":memory:", isolation_level=None)
    try:
        repository = SQLiteTransactionRepository(connection)
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            repository.list_all()
    finally:
        connection.close()
