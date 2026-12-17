"""Checks for open_database and migrate.

open_database tests use a file. migrate tests use :memory: and short scripts
of their own.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage import database
from penniless.adapters.driven.sqlite_storage.database import (
    database_transaction,
    migrate,
    open_database,
)

CREATE_A = "CREATE TABLE a (x INTEGER)"
CREATE_B = "CREATE TABLE b (x INTEGER)"


def schema_version(connection: sqlite3.Connection) -> int | None:
    """Return the largest schema_version.version, or None when the table is empty."""
    row = connection.execute("SELECT max(version) FROM schema_version").fetchone()
    assert row is not None
    return row[0]


def table_exists(connection: sqlite3.Connection, name: str) -> bool:
    """Return True when sqlite_master has a table of this name."""
    row = connection.execute(
        """
        SELECT count(*)
        FROM sqlite_master
        WHERE type = 'table' AND name = ?
        """,
        (name,),
    ).fetchone()
    assert row is not None
    return row[0] == 1


def test_open_database_creates_the_file_and_its_folders(tmp_path: Path) -> None:
    """open_database creates the missing folders and the database file."""
    path = tmp_path / "a" / "b" / "penniless.sqlite"

    with open_database(path):
        pass

    assert path.is_file()


def test_open_database_applies_the_migrations(tmp_path: Path) -> None:
    """A new file has a transactions table and no transactions in it."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        row = connection.execute("SELECT count(*) FROM transactions").fetchone()

    assert row == (0,)


def test_open_database_rejects_a_row_that_links_to_a_missing_export(
    tmp_path: Path,
) -> None:
    """A row whose export_id names no export is not stored."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            connection.execute(
                "INSERT INTO export_rows (export_id, line, cells) VALUES (?, ?, ?)",
                (1, 2, "{}"),
            )
        row = connection.execute("SELECT count(*) FROM export_rows").fetchone()

    assert row == (0,)


def test_migrate_applies_only_new_migrations() -> None:
    """The second migrate runs CREATE_B and does not run CREATE_A again.

    CREATE_A would fail if it ran twice. Table b shows that CREATE_B ran.
    """
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        migrate(connection, [CREATE_A])
        migrate(connection, [CREATE_A, CREATE_B])

        assert schema_version(connection) == 2
        assert table_exists(connection, "b")


def test_failing_migration_is_rolled_back_and_raised() -> None:
    """A failed script keeps no table of its own. The earlier script remains."""
    failing = "CREATE TABLE b (x INTEGER); SELECT * FROM missing_table"

    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            migrate(connection, [CREATE_A, failing])

        assert schema_version(connection) == 1
        assert not table_exists(connection, "b")


def test_failing_rollback_does_not_hide_the_migration_error() -> None:
    """A script that commits, then fails, raises the failed statement.

    The error from ROLLBACK does not replace that statement error.
    """
    failing = "COMMIT; SELECT * FROM missing_table"

    with (
        closing(sqlite3.connect(":memory:", isolation_level=None)) as connection,
        pytest.raises(sqlite3.OperationalError, match="no such table"),
    ):
        migrate(connection, [failing])


def test_open_database_closes_the_connection_if_migrate_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When migrate fails, the connection is closed and the body does not run."""
    received: list[sqlite3.Connection] = []

    def failing_migrate(connection: sqlite3.Connection) -> None:
        received.append(connection)
        raise sqlite3.Error("migration failed")

    monkeypatch.setattr(database, "migrate", failing_migrate)

    with (
        pytest.raises(sqlite3.Error, match="migration failed"),
        open_database(tmp_path / "penniless.sqlite"),
    ):
        pass

    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        received[0].execute("SELECT 1")


def test_migrate_rejects_a_database_that_is_newer_than_the_migrations() -> None:
    """A stored version above the given script list is rejected."""
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        migrate(connection, [CREATE_A, CREATE_B])

        with pytest.raises(RuntimeError, match="must be at most 1, got 2"):
            migrate(connection, [CREATE_A])


class Interrupt(BaseException):
    """Stand-in exception for KeyboardInterrupt.

    A real KeyboardInterrupt would stop pytest. Interrupt does not.
    """


def insert_one_then_interrupt(connection: sqlite3.Connection) -> None:
    """Insert 1, then raise Interrupt before COMMIT."""
    with database_transaction(connection):
        connection.execute("INSERT INTO a VALUES (1)")
        raise Interrupt


def test_an_interrupt_in_the_with_block_stores_nothing() -> None:
    """Interrupt drops the insert. A later database transaction can commit."""
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        connection.execute(CREATE_A)

        with pytest.raises(Interrupt):
            insert_one_then_interrupt(connection)

        assert connection.execute("SELECT x FROM a").fetchall() == []
        with database_transaction(connection):
            connection.execute("INSERT INTO a VALUES (2)")
        assert connection.execute("SELECT x FROM a").fetchall() == [(2,)]


def insert_while_the_reader_holds_a_lock(
    writer: sqlite3.Connection, reader: sqlite3.Connection
) -> None:
    """Insert 1, then read from the other connection so COMMIT cannot lock."""
    with database_transaction(writer):
        writer.execute("INSERT INTO a VALUES (1)")
        reader.execute("BEGIN")
        reader.execute("SELECT x FROM a")


def test_a_failed_commit_leaves_no_database_transaction(tmp_path: Path) -> None:
    """A COMMIT that cannot get the lock stores nothing and then ends."""
    path = tmp_path / "penniless.sqlite"
    with (
        closing(sqlite3.connect(path, isolation_level=None, timeout=0)) as writer,
        closing(sqlite3.connect(path, isolation_level=None, timeout=0)) as reader,
    ):
        writer.execute("PRAGMA busy_timeout = 0")
        reader.execute("PRAGMA busy_timeout = 0")
        writer.execute("CREATE TABLE a (x INTEGER)")

        with pytest.raises(sqlite3.OperationalError, match="database is locked"):
            insert_while_the_reader_holds_a_lock(writer, reader)

        assert not writer.in_transaction
        assert writer.execute("SELECT x FROM a").fetchall() == []

        reader.execute("ROLLBACK")
        with database_transaction(writer):
            writer.execute("INSERT INTO a VALUES (2)")
        assert writer.execute("SELECT x FROM a").fetchall() == [(2,)]
