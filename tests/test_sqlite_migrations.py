"""Checks that the migration list only grows at its end, and keeps the data."""

import hashlib
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import migrate, open_database
from penniless.adapters.driven.sqlite_storage.migrations import MIGRATIONS
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import IngestedExport

APPLIED_MIGRATION_HASHES = (
    "c88e0210731dc563b7e4e8af609ff9a0fd61670e76ea7795b62c8277bfde3ef2",
    "56e1746ee2233018c4d0ff66ced12756e7649a5b01d7e161888c45b75674082e",
)


def sha256(script: str) -> str:
    """Return the SHA-256 of a migration script as hex text."""
    return hashlib.sha256(script.encode()).hexdigest()


def test_each_migration_has_a_stored_hash() -> None:
    """The test stores a hash for each migration, so it can check all of them."""
    missing = "".join(
        f'    "{sha256(script)}",\n'
        for script in MIGRATIONS[len(APPLIED_MIGRATION_HASHES) :]
    )

    assert len(MIGRATIONS) == len(APPLIED_MIGRATION_HASHES), (
        f"MIGRATIONS has {len(MIGRATIONS)} scripts, but "
        f"APPLIED_MIGRATION_HASHES has {len(APPLIED_MIGRATION_HASHES)}. "
        "If you added a migration, add these lines at the end of "
        f"APPLIED_MIGRATION_HASHES:\n{missing}"
    )


def test_applied_migrations_do_not_change() -> None:
    """Each applied migration keeps its text and its position.

    A real database stores only the number of the last migration that it
    applied. If an applied migration changes, that database does not get the
    change. To correct an applied migration, add a new migration at the end.
    """
    hashes = tuple(
        sha256(script) for script in MIGRATIONS[: len(APPLIED_MIGRATION_HASHES)]
    )

    assert hashes == APPLIED_MIGRATION_HASHES, (
        "An applied migration changed, moved or was removed. Restore it, and "
        "add a new migration at the end of MIGRATIONS for the change."
    )


def test_an_export_from_before_periods_has_none(tmp_path: Path) -> None:
    """The migration keeps the export and does not guess its period.

    The database also refuses a period with only one of its days.
    """
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:1])
        connection.execute("INSERT INTO accounts VALUES ('revolut', 'revolut')")
        connection.execute(
            """
            INSERT INTO exports (sha256, name, ingested_at, content, account)
            VALUES (?, 'account-statement_2026-10-01_2026-10-31_sv_a1.csv',
                    '2026-12-17T10:00:00+00:00', x'00', 'revolut')
            """,
            ("a" * 64,),
        )

    with open_database(path) as connection:
        repository = SQLiteTransactionRepository(connection)
        assert repository.list_exports() == (
            IngestedExport(
                sha256="a" * 64,
                name="account-statement_2026-10-01_2026-10-31_sv_a1.csv",
                ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
                account="revolut",
                period=None,
            ),
        )
        assert repository.export_content("a" * 64) == b"\0"
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            connection.execute("UPDATE exports SET first_day = '2026-10-01'")
