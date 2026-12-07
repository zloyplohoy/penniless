"""Open the DuckDB database and bring its schema to the latest version."""

from collections.abc import Generator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path

import duckdb

from penniless.adapters.driven.duckdb_storage.migrations import MIGRATIONS


@contextmanager
def open_database(path: Path) -> Generator[duckdb.DuckDBPyConnection]:
    """Open the database file and apply the migrations that it does not have.

    The function makes the file and its folders if they do not exist. Use it
    in a with statement. The connection closes when the with block ends, also
    after an error.

    Args:
        path: The path of the database file.

    Yields:
        The open connection, with the latest schema.

    Raises:
        OSError: If the folders of the path cannot be made.
        duckdb.Error: If the file cannot be opened, or if a migration fails.
        RuntimeError: If the database is newer than the migrations of the app.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(path) as connection:
        migrate(connection)
        yield connection


def migrate(
    connection: duckdb.DuckDBPyConnection, migrations: Sequence[str] = MIGRATIONS
) -> None:
    """Apply each migration that is newer than the version of the database.

    The database keeps its version in the one row of the schema_version table.
    The function applies each migration and the change of the version together,
    between BEGIN and COMMIT: both or neither. If a migration fails, or if a
    different exception occurs, for example KeyboardInterrupt, the function
    rolls back that migration and raises the exception again. The migrations
    before it stay applied. After a KeyboardInterrupt, close the connection.
    An interrupt during COMMIT or during the rollback can leave the database
    transaction open, and closing the connection discards it.

    The connection must not be between BEGIN and COMMIT when you call this
    function, because the function starts and ends its own.

    Args:
        connection: The connection to the database.
        migrations: The migrations, oldest first. Tests give their own.

    Raises:
        duckdb.Error: If a migration fails.
        RuntimeError: If the version of the database is higher than the number
            of migrations. Then a newer version of the app has changed the
            database, and this version does not know its schema.
    """
    _create_schema_version_table(connection)
    current_version = _get_current_schema_version(connection)
    if current_version > len(migrations):
        raise RuntimeError(
            f"schema version must be at most {len(migrations)}, got {current_version}"
        )

    for version, migration_sql in enumerate(
        migrations[current_version:], start=current_version + 1
    ):
        with database_transaction(connection):
            connection.execute(migration_sql)
            _set_current_schema_version(connection, version)


@contextmanager
def database_transaction(
    connection: duckdb.DuckDBPyConnection,
) -> Generator[None]:
    """Run the with block between BEGIN and COMMIT: all of it or none of it.

    If the with block raises an exception of any type, also
    KeyboardInterrupt, roll back and raise that exception again. If the
    rollback fails with duckdb.Error, for example because the with block
    ended the database transaction, ignore the error of the rollback. The
    caller gets the exception that caused the failure.

    An interrupt, such as KeyboardInterrupt, during COMMIT or during the
    rollback can leave the connection in the database transaction. Then the
    next BEGIN fails. After such an interrupt, close the connection.

    COMMIT runs only after the with block ends without an exception. Thus
    an exception after a successful COMMIT does not cause a rollback, and
    the caller is not told that the changes are not stored.

    The connection must not be between BEGIN and COMMIT when the with block
    starts. DuckDB cannot put a database transaction in another one.

    Args:
        connection: The connection to the database.

    Raises:
        duckdb.Error: If BEGIN or COMMIT fails. If COMMIT fails, DuckDB
            ends the database transaction and does not store the changes of
            the with block.
    """
    connection.begin()
    try:
        yield
    except BaseException:
        with suppress(duckdb.Error):
            connection.rollback()
        raise
    else:
        connection.commit()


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
