"""Copy or replace the whole SQLite file."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from penniless.adapters.driven.sqlite_storage.database import storage_failures
from penniless.adapters.driven.sqlite_storage.migrations import MIGRATIONS
from penniless.ports import InvalidBackupError, StorageError


class SQLiteDatabaseFile:
    """The SQLite file of the app, as one piece."""

    def __init__(self, path: Path) -> None:
        """Make the adapter. It opens the file only when a method needs it.

        Args:
            path: Path of the database file.
        """
        self._path = path

    def snapshot(self) -> bytes:
        """Copy the database in memory, so that no unencrypted copy is on disk."""
        if not self._path.is_file():
            raise StorageError(f"cannot back up: there is no database at {self._path}")
        # mode=rw does not make a missing file, and it lets SQLite undo a write
        # that a crash interrupted.
        address = f"{self._path.absolute().as_uri()}?mode=rw"
        try:
            with (
                storage_failures("back up the database"),
                closing(sqlite3.connect(address, uri=True)) as database,
                closing(sqlite3.connect(":memory:")) as copy,
            ):
                database.backup(copy)
                content = copy.serialize()
        except sqlite3.DatabaseError as err:
            raise StorageError(f"cannot back up the database: {err}") from err
        _check(content)
        return content

    def replace(self, content: bytes, timestamp: str) -> Path | None:
        """Keep the previous file as <timestamp>.bak in the same folder."""
        _check(content)
        new = self._path.with_name(f"{timestamp}.restoring")
        previous = self._path.with_name(f"{timestamp}.bak")
        journal = self._path.with_name(f"{self._path.name}-journal")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            _write(new, content)
            existed = self._path.exists()
            if existed:
                previous.hardlink_to(self._path)
            if journal.exists():
                # SQLite would apply the journal of the old file to the new one
                journal.rename(previous.with_name(f"{previous.name}-journal"))
            new.replace(self._path)
        except OSError as err:
            raise StorageError(f"cannot restore the database: {err}") from err
        return previous if existed else None


def _write(path: Path, content: bytes) -> None:
    # Only the owner of the file can read it, as it has all transactions
    with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "wb") as file:
        file.write(content)
        file.flush()
        os.fsync(file.fileno())


def _check(content: bytes) -> None:
    with closing(sqlite3.connect(":memory:")) as database:
        try:
            database.deserialize(content)
            ((problem, *_), *_) = database.execute("PRAGMA integrity_check")
            ((version,),) = database.execute("PRAGMA user_version")
        except sqlite3.DatabaseError as err:
            raise InvalidBackupError(f"the backup is not a database: {err}") from err
    if problem != "ok":
        raise InvalidBackupError(f"the backup is damaged: {problem}")
    if not 1 <= version <= len(MIGRATIONS):
        raise InvalidBackupError(
            f"the schema version of the backup must be from 1 to {len(MIGRATIONS)},"
            f" got {version}. If it is higher, update the app first"
        )
