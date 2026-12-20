"""Checks that the migration list only grows at its end."""

import hashlib

from penniless.adapters.driven.sqlite_storage.migrations import MIGRATIONS

APPLIED_MIGRATION_HASHES = (
    "97d9f35200dd445b9f2742a58f8fe3f2227af73581eab36d5bae68649f4361e1",
    "7a8201aac392a5126bb29d39d9b6c7f3efa0f0badb8c57dcec7362cf2d8eb471",
    "22ea21a11123e09a5389cfd9308ffadd4dec9c802f89738f36a073e1afa1afca",
    "e7b2cb7fd7ced97b925f47774ef6035e9149caf212582bf5144de37b68f1c456",
    "f91fc9b9795a0481537e880cae590015b061187a723fab342c0fd55007294946",
    "e0721ce34dd9ff4ea765666eb4add37ee85b5852010344b42ad479b511043139",
    "80203dbe874b1903450a14a79ba761768cf9a459a690231e35259e4164ce88d4",
    "a3e7b0f0e6407249c7c79d4d8530c058bbb5a57d480075631d170d349a3d5418",
    "c471a30cc7d60ed2fba0f17eba0d3ca463f3dc8d9dba35b2598117a8c6d5ea21",
    "e233c0ee6485c4ddd7a91c9b6f6a417edaf74d27c7c3f645cf7d175ec8698cf8",
    "4bd252ed59ca8905b7cfc76f92843b9ae575c1c71f0ab477dac87174bed9c280",
    "97210e87bf844b8ec2efe1add5a1973baac4f604b109261239cd0541f692c213",
    "e9f1a5b3f33d73ffff56084088734e8bbecf0c323bf7adc218c21c952478ce5c",
    "18a3d5b2d73692872c874ea16354c8827939f14e24064ee31c5aff8d85278c08",
    "7062c9cf1f52cd81aa4570490aa405bfc78d96e0c1fe0a1b34cbe777c99ebf9e",
    "f3da3434beef4bd42015f1cade5756156712cd0d206ebbe7cdda0bd201068c24",
    "725f57a078a25dedf8a5828e4773fe86e9751e013402f927c30565445629df1c",
    "1bb9db3229d6c0bbaf472226dcdf9fcefb2a5fc7236f2f06170df57c0c9a5f06",
    "2395fd0642098a94cfa80ea6e6364007515b071f7e7d7d0749396580f92d9fc0",
    "77583d7ce59ae4885dffa2d12d3151935e2d7c5b2e22e104c28c76da718dbddf",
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
