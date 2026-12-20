"""Open a SQLite file and apply the schema scripts it does not have yet."""

import sqlite3
from collections.abc import Generator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path

from penniless.adapters.driven.sqlite_storage.migrations import MIGRATIONS
from penniless.domain import comparison_text
from penniless.ports import StorageError


@contextmanager
def open_database(path: Path) -> Generator[sqlite3.Connection]:
    """Open a SQLite file, apply pending scripts, and yield the connection.

    Create any missing parent folder. Close the connection when control leaves
    this context. Close it when migrate fails too.

    Args:
        path: Path of the database file.

    Yields:
        An open connection. isolation_level is None. SQLite enforces
        foreign keys. The SQL function comparison_text is the one of the
        domain. The schema matches MIGRATIONS.

    Raises:
        OSError: A parent folder cannot be created.
        sqlite3.Error: The file cannot be opened, or a script fails.
        RuntimeError: The stored schema version is newer than MIGRATIONS.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # With the default isolation_level, sqlite3 opens a database transaction
    # before a write. None leaves BEGIN and COMMIT to this module.
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        # SQLite does not enforce foreign keys by default. SQLite ignores this
        # statement in an open database transaction, so it comes before migrate.
        connection.execute("PRAGMA foreign_keys = ON")
        connection.create_function(
            "comparison_text", 1, comparison_text, deterministic=True
        )
        # An old migration calls merchant_key to fill a column that a later
        # migration drops, so the result does not matter.
        connection.create_function("merchant_key", 1, str)
        migrate(connection)
        yield connection
    finally:
        connection.close()


def migrate(
    connection: sqlite3.Connection, migrations: Sequence[str] = MIGRATIONS
) -> None:
    """Apply each script whose version is above the stored schema version.

    schema_version holds one integer. The script and the new version commit
    together, or neither is kept. One script can hold several SQL statements.
    Those statements share that database transaction.

    Call migrate only outside an open database transaction. The connection
    must use isolation_level None.

    Args:
        connection: Open SQLite connection.
        migrations: Scripts from oldest to newest. The default is MIGRATIONS.
            Tests pass a different sequence.

    Raises:
        sqlite3.Error: A statement fails. That script is rolled back.
        RuntimeError: The stored version is higher than len(migrations).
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
            # execute accepts one statement. executescript commits first, so
            # it would end this database transaction before the script runs.
            for statement in _statements(migration_sql):
                connection.execute(statement)
            _set_current_schema_version(connection, version)


@contextmanager
def database_transaction(connection: sqlite3.Connection) -> Generator[None]:
    """Run the body between BEGIN and COMMIT.

    On any exception from the body, roll back and raise that exception again.
    If ROLLBACK raises sqlite3.Error, suppress it. The caller still sees the
    original exception.

    When COMMIT fails, roll back and raise the COMMIT error. The connection
    is then outside a database transaction. An interrupt inside ROLLBACK can
    leave the database transaction open. Close the connection in that case.

    COMMIT runs only after the body returns. Do not enter this context during
    an open database transaction. The connection must use isolation_level None.

    Args:
        connection: Open SQLite connection.

    Raises:
        sqlite3.Error: BEGIN fails, or COMMIT fails. A failed COMMIT keeps
            none of the writes from the body.
    """
    connection.execute("BEGIN")
    try:
        yield
    except BaseException:
        _rollback(connection)
        raise
    else:
        try:
            connection.execute("COMMIT")
        except BaseException:
            _rollback(connection)
            raise


@contextmanager
def storage_failures(action: str) -> Generator[None]:
    """Raise StorageError for a closed or locked database inside the body.

    Each other sqlite3.Error is a bug, so it leaves the body unchanged.

    Args:
        action: What the body does, for example "store the transactions".

    Raises:
        StorageError: The connection is closed, or the database is locked.
    """
    try:
        yield
    except sqlite3.Error as err:
        # A missing table is OperationalError as well. Only a closed connection
        # and a lock are storage failures.
        closed = "closed database" in str(err)
        locked = getattr(err, "sqlite_errorname", None) in {
            "SQLITE_BUSY",
            "SQLITE_LOCKED",
        }
        if closed or locked:
            raise StorageError(f"cannot {action}: {err}") from err
        raise


def _rollback(connection: sqlite3.Connection) -> None:
    with suppress(sqlite3.Error):
        connection.execute("ROLLBACK")


def _statements(sql: str) -> tuple[str, ...]:
    statements: list[str] = []
    pending = ""
    for character in sql:
        pending += character
        if sqlite3.complete_statement(pending):
            statements.append(pending.strip())
            pending = ""
    if pending.strip():
        statements.append(pending.strip())
    return tuple(statements)


def _create_schema_version_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_version
        (
            id      INTEGER PRIMARY KEY CHECK (id = 1),
            version INTEGER NOT NULL
        )
        """
    )
    connection.execute(
        """
        INSERT INTO schema_version (id, version)
        VALUES (?, ?)
        ON CONFLICT DO NOTHING
        """,
        (1, 0),
    )


def _get_current_schema_version(connection: sqlite3.Connection) -> int:
    version = connection.execute(
        """
        SELECT version
        FROM schema_version
        """
    ).fetchone()
    assert version is not None
    return version[0]


def _set_current_schema_version(connection: sqlite3.Connection, version: int) -> None:
    connection.execute(
        """
        UPDATE schema_version
        SET version=?
        """,
        (version,),
    )
