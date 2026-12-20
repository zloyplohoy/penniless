"""Checks for open_database and migrate.

open_database tests use a file. migrate tests use :memory: and short scripts
of their own.
"""

import gc
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import (
    database_transaction,
    migrate,
    open_database,
)

CREATE_A = "CREATE TABLE a (x INTEGER)"
CREATE_B = "CREATE TABLE b (x INTEGER)"


def schema_version(connection: sqlite3.Connection) -> int:
    """Return the schema version that SQLite keeps in the file."""
    row = connection.execute("PRAGMA user_version").fetchone()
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


def test_open_database_closes_the_connection_if_migrate_fails(tmp_path: Path) -> None:
    """A database from a newer version of the app is rejected and left closed.

    Python warns when it frees a connection that is still open, and pytest
    makes that warning an error. gc.collect frees the connection of the
    failed open inside this test.
    """
    path = tmp_path / "penniless.sqlite"
    with open_database(path) as connection:
        connection.execute(f"PRAGMA user_version = {schema_version(connection) + 1}")

    with (
        pytest.raises(RuntimeError, match="schema version must be at most"),
        open_database(path),
    ):
        pass
    gc.collect()


def test_migrate_rejects_a_database_that_is_newer_than_the_migrations() -> None:
    """A stored version above the given script list is rejected."""
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        migrate(connection, [CREATE_A, CREATE_B])

        with pytest.raises(RuntimeError, match="must be at most 1, got 2"):
            migrate(connection, [CREATE_A])


def test_migrate_rejects_tables_without_a_schema_version() -> None:
    """A file of an older Penniless or of a different app stays as it is.

    An older Penniless kept the version in a table of its own.
    """
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as connection:
        connection.execute("CREATE TABLE schema_version (version INTEGER)")

        with pytest.raises(RuntimeError, match="tables without a schema version"):
            migrate(connection, [CREATE_A])

        assert schema_version(connection) == 0
        assert not table_exists(connection, "a")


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
