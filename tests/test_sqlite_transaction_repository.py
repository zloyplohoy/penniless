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
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    Account,
    AccountType,
    IngestedExport,
    SourceRow,
    Transaction,
)
from penniless.ports import StorageError

EXPORT = IngestedExport(
    sha256="a" * 64,
    name="revolut-export.csv",
    ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
    account="account-a",
)
ACCOUNT = Account(EXPORT.account, AccountType.REVOLUT)
CONTENT = "Café;-38.00\r\n".encode("latin-1") + bytes(range(256))
SOURCE = SourceRow(sha256=EXPORT.sha256, line=2)
TRANSIT = Transaction(
    "account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"), "key-1", SOURCE
)


def test_the_stored_values_survive_reopening_the_database(tmp_path: Path) -> None:
    """A second open of the same file gives back what the first open stored.

    The export has a time zone other than UTC, its content has each byte
    value, and one amount is at the limit. Transaction equality skips
    source_row, so the test compares the source rows on their own.
    """
    path = tmp_path / "penniless.sqlite"
    stockholm_winter = timezone(timedelta(hours=1))
    export = replace(
        EXPORT, ingested_at=datetime(2026, 12, 17, 11, 0, 5, tzinfo=stockholm_winter)
    )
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
        repository = SQLiteTransactionRepository(connection)
        repository.add_account(ACCOUNT)
        repository.add_export(export, CONTENT, stored, ())

    with open_database(path) as connection:
        repository = SQLiteTransactionRepository(connection)
        assert repository.list_all() == stored
        assert [t.source_row for t in repository.list_all()] == [
            t.source_row for t in stored
        ]
        assert repository.list_exports() == (export,)
        assert repository.export_content(export.sha256) == CONTENT


def test_a_database_with_exports_from_before_the_content_is_rejected(
    tmp_path: Path,
) -> None:
    """Nobody stored the bytes of such an export, so a rebuild could not read it.

    The migration fails and changes nothing, so the owner does not lose data
    without notice.
    """
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:11])
        connection.execute(
            """
            INSERT INTO exports (sha256, name, ingested_at, account, source)
            VALUES (?, 'old.csv', '2026-12-16T10:00:00+00:00', 'account-a', 'Old CSV')
            """,
            ("b" * 64,),
        )

    with (
        pytest.raises(sqlite3.OperationalError, match="NOT NULL"),
        open_database(path),
    ):
        pass

    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT name FROM exports").fetchall() == [
            ("old.csv",)
        ]


def test_a_database_with_accounts_from_before_the_types_is_rejected(
    tmp_path: Path,
) -> None:
    """Nobody stored the type of such an account, and the migration does not guess."""
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:11])
        connection.execute("INSERT INTO accounts (name) VALUES ('account-a')")

    with (
        pytest.raises(sqlite3.OperationalError, match="NOT NULL"),
        open_database(path),
    ):
        pass

    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT name FROM accounts").fetchall() == [
            ("account-a",)
        ]


CALLS: dict[str, Callable[[SQLiteTransactionRepository], object]] = {
    "store the export and its transactions": lambda r: r.add_export(
        EXPORT, b"", (), ()
    ),
    "replace the transactions": lambda r: r.replace_transactions((), ()),
    "move the export": lambda r: r.move_export("a" * 64, "account-a", (), ()),
    "remove the export": lambda r: r.remove_export("a" * 64, (), ()),
    "read the transactions": lambda r: r.list_all(),
    "read the transfers": lambda r: r.list_transfers(),
    "register the account": lambda r: r.add_account(ACCOUNT),
    "read the accounts": lambda r: r.list_accounts(),
    "read the exports": lambda r: r.list_exports(),
    "read the export": lambda r: r.export_content(EXPORT.sha256),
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
        repository.add_account(ACCOUNT)
        other = sqlite3.connect(path, isolation_level=None, timeout=0)
        try:
            other.execute("BEGIN IMMEDIATE")
            with pytest.raises(
                StorageError, match="cannot store the export"
            ) as excinfo:
                repository.add_export(EXPORT, CONTENT, (transit,), ())
            cause = excinfo.value.__cause__
        finally:
            other.close()

        assert isinstance(cause, sqlite3.OperationalError)
        repository.add_export(EXPORT, CONTENT, (transit,), ())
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
