"""Checks that the migration list only grows at its end."""

import hashlib

from penniless.adapters.driven.sqlite_storage.migrations import MIGRATIONS

APPLIED_MIGRATION_HASHES = (
    "c88e0210731dc563b7e4e8af609ff9a0fd61670e76ea7795b62c8277bfde3ef2",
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
