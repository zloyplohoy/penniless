"""Make encrypted backups of the whole database, and restore them."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from penniless.ports import (
    BackupAlert,
    BackupEncryption,
    BackupStorage,
    DatabaseFile,
)


class UnknownBackupError(Exception):
    """Tell that the backup storage does not have the backup."""


@dataclass(frozen=True, slots=True)
class RestoredBackup:
    """Tell what one restore did.

    Attributes:
        timestamp: The timestamp of the backup.
        previous: The file that has the previous database, or ``None`` if
            there was no database.
    """

    timestamp: str
    previous: Path | None


class BackupService:
    """Make, list and restore backups.

    A backup is encrypted before it leaves this computer.
    """

    def __init__(
        self,
        database_file: DatabaseFile,
        encryption: BackupEncryption,
        storage: BackupStorage,
        alert: BackupAlert,
        now: Callable[[], datetime],
    ) -> None:
        """Make the service.

        Args:
            database_file: The database to back up.
            encryption: Encrypts and decrypts the backups.
            storage: Keeps the encrypted backups.
            alert: Hears about each backup.
            now: Gives the current time in UTC.
        """
        self._database_file = database_file
        self._encryption = encryption
        self._storage = storage
        self._alert = alert
        self._now = now

    def new_private_key(self) -> str:
        """Make a private key. Nothing stores it."""
        return self._encryption.new_private_key()

    def use_private_key(self, private_key: str) -> None:
        """Encrypt the next backups for this private key.

        Raises:
            InvalidPrivateKeyError: If the text is not a private key.
            StorageError: If the public key cannot be written.
        """
        self._encryption.use_private_key(private_key)

    def create(self) -> str:
        """Back up the database, and then tell the alert service.

        Returns:
            The timestamp of the backup.

        Raises:
            StorageError: If there is no database or no public key.
            InvalidBackupError: If the database is damaged.
            BackupStorageError: If the backup was not stored, or the alert
                service does not answer.
        """
        timestamp = self._timestamp()
        content = self._encryption.encrypt(self._database_file.snapshot())
        self._storage.store(timestamp, content)
        self._alert.backup_made()
        return timestamp

    def timestamps(self) -> tuple[str, ...]:
        """List the backups, oldest first.

        Raises:
            BackupStorageError: If the storage does not answer.
        """
        return self._storage.timestamps()

    def restore(self, private_key: str, timestamp: str | None) -> RestoredBackup:
        """Replace the database with a backup. Keep the previous database.

        Args:
            private_key: The private key of the owner.
            timestamp: The backup, or ``None`` for the newest one.

        Raises:
            UnknownBackupError: If there is no such backup.
            InvalidPrivateKeyError: If the text is not a private key.
            InvalidBackupError: If the backup cannot be decrypted, or it is
                not a database that this version of the app can read.
            BackupStorageError: If the storage does not answer.
            StorageError: If the new database cannot be written.
        """
        timestamps = self._storage.timestamps()
        if timestamp is None and timestamps:
            timestamp = timestamps[-1]
        if timestamp is None or timestamp not in timestamps:
            raise UnknownBackupError(
                "there are no backups"
                if timestamp is None
                else f"there is no backup {timestamp!r}"
            )
        content = self._encryption.decrypt(self._storage.load(timestamp), private_key)
        previous = self._database_file.replace(content, self._timestamp())
        return RestoredBackup(timestamp, previous)

    def _timestamp(self) -> str:
        return self._now().strftime("%Y-%m-%dT%H%M%SZ")
