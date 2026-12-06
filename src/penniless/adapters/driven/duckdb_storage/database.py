"""Open the DuckDB database and bring its schema to the latest version."""

from collections.abc import Sequence
from pathlib import Path

import duckdb

from penniless.adapters.driven.duckdb_storage.migrations import MIGRATIONS


def open_database(path: Path) -> duckdb.DuckDBPyConnection:
    """Open the database file and apply the migrations that it does not have.

    The function makes the file and its folders if they do not exist.

    Args:
        path: The path of the database file.

    Returns:
        The open connection. The caller owns it and must close it.

    Raises:
        duckdb.Error: If the file cannot be opened, or if a migration fails.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(path)
    migrate(connection)
    return connection


def migrate(
    connection: duckdb.DuckDBPyConnection, migrations: Sequence[str] = MIGRATIONS
) -> None:
    """Apply each migration that is newer than the version of the database.

    The database keeps its version in the one row of the schema_version table.
    Each migration and the change of the version are in one database
    transaction. If a migration fails, the function rolls back that migration
    and raises the error again. The migrations before it stay applied.

    Args:
        connection: The connection to the database.
        migrations: The migrations, oldest first. Tests give their own.

    Raises:
        duckdb.Error: If a migration fails.
    """
    _create_schema_version_table(connection)
    current_version = _get_current_schema_version(connection)

    for version, migration_sql in enumerate(
        migrations[current_version:], start=current_version + 1
    ):
        connection.begin()
        try:
            connection.execute(migration_sql)
            _set_current_schema_version(connection, version)
            connection.commit()
        except duckdb.Error:
            connection.rollback()
            raise


def _create_schema_version_table(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_version
        (
            id      INTEGER PRIMARY KEY CHECK (id = 1),
            version INTEGER NOT NULL
        );
        INSERT INTO schema_version (id, version)
        VALUES (?, ?)
        ON CONFLICT DO NOTHING
        """,
        (1, 0),
    )


def _get_current_schema_version(connection: duckdb.DuckDBPyConnection) -> int:
    version = connection.execute(
        """
        SELECT version
        FROM schema_version
        """
    ).fetchone()
    # _create_schema_version_table creates a seed value
    assert version is not None
    return version[0]


def _set_current_schema_version(
    connection: duckdb.DuckDBPyConnection, version: int
) -> None:
    connection.execute(
        """
        UPDATE schema_version
        SET version=?
        """,
        (version,),
    )
