"""Tests for opening the DuckDB database and for the migrations.

The tests of open_database use a file. The tests of migrate use an in-memory
database and small migrations of their own.
"""

from pathlib import Path

import duckdb
import pytest

from penniless.adapters.driven.duckdb_storage import database
from penniless.adapters.driven.duckdb_storage.database import (
    database_transaction,
    migrate,
    open_database,
)

CREATE_A = "CREATE TABLE a (x INTEGER)"
CREATE_B = "CREATE TABLE b (x INTEGER)"


def schema_version(connection: duckdb.DuckDBPyConnection) -> int | None:
    """Return the highest version in schema_version, or None if it has no rows."""
    row = connection.execute("SELECT max(version) FROM schema_version").fetchone()
    assert row is not None
    return row[0]


def table_exists(connection: duckdb.DuckDBPyConnection, name: str) -> bool:
    """Tell if the database has a table with this name."""
    row = connection.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [name]
    ).fetchone()
    assert row is not None
    return row[0] == 1


def test_open_database_creates_the_file_and_its_folders(tmp_path: Path) -> None:
    """The folders of the path do not exist before the call."""
    path = tmp_path / "a" / "b" / "penniless.duckdb"

    with open_database(path):
        pass

    assert path.is_file()


def test_open_database_applies_the_migrations(tmp_path: Path) -> None:
    """A new database has the tables of the migrations of the app, and no rows."""
    with open_database(tmp_path / "penniless.duckdb") as connection:
        row = connection.execute("SELECT count(*) FROM transactions").fetchone()

    assert row == (0,)


def test_migrate_applies_only_new_migrations() -> None:
    """The second call applies only CREATE_B.

    CREATE_A fails if it runs again, so the second call shows that migrate skips
    a migration that the database has.
    """
    with duckdb.connect() as connection:
        migrate(connection, [CREATE_A])
        migrate(connection, [CREATE_A, CREATE_B])

        assert schema_version(connection) == 2
        assert table_exists(connection, "b")


def test_failing_migration_is_rolled_back_and_raised() -> None:
    """The failing migration changes nothing. The migration before it stays."""
    failing = "CREATE TABLE b (x INTEGER); SELECT * FROM missing_table"

    with duckdb.connect() as connection:
        with pytest.raises(duckdb.Error):
            migrate(connection, [CREATE_A, failing])

        assert schema_version(connection) == 1
        assert not table_exists(connection, "b")


def test_failing_rollback_does_not_hide_the_migration_error() -> None:
    """The migration ends the transaction and then fails, so the rollback fails too.

    The caller gets the error of the migration, not the error of the rollback.
    """
    failing = "COMMIT; SELECT * FROM missing_table"

    with duckdb.connect() as connection, pytest.raises(duckdb.CatalogException):
        migrate(connection, [failing])


def test_open_database_closes_the_connection_if_migrate_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The connection closes when migrate fails. The with block does not start."""
    received: list[duckdb.DuckDBPyConnection] = []

    def failing_migrate(connection: duckdb.DuckDBPyConnection) -> None:
        received.append(connection)
        raise duckdb.Error("migration failed")

    monkeypatch.setattr(database, "migrate", failing_migrate)

    with (
        pytest.raises(duckdb.Error, match="migration failed"),
        open_database(tmp_path / "penniless.duckdb"),
    ):
        pass

    with pytest.raises(duckdb.ConnectionException):
        received[0].execute("SELECT 1")


def test_migrate_rejects_a_database_that_is_newer_than_the_migrations() -> None:
    """Code with fewer migrations than the database version does not know the schema."""
    with duckdb.connect() as connection:
        migrate(connection, [CREATE_A, CREATE_B])

        with pytest.raises(RuntimeError, match="must be at most 1, got 2"):
            migrate(connection, [CREATE_A])


def insert_one_with_a_conflict(
    first: duckdb.DuckDBPyConnection, second: duckdb.DuckDBPyConnection
) -> None:
    """Insert 1 with the second cursor, then let the first cursor commit 1 before it.

    Thus the COMMIT of the second cursor fails.
    """
    with database_transaction(second):
        second.execute("INSERT INTO a VALUES (1)")
        with database_transaction(first):
            first.execute("INSERT INTO a VALUES (1)")


def test_the_connection_works_after_a_failed_commit() -> None:
    """A failed COMMIT stores nothing and does not leave a database transaction open."""
    connection = duckdb.connect()
    connection.execute("CREATE TABLE a (x INTEGER PRIMARY KEY)")
    first, second = connection.cursor(), connection.cursor()

    with pytest.raises(duckdb.TransactionException, match="Failed to commit"):
        insert_one_with_a_conflict(first, second)

    with database_transaction(second):
        second.execute("INSERT INTO a VALUES (2)")
    assert connection.execute("SELECT x FROM a ORDER BY x").fetchall() == [(1,), (2,)]
