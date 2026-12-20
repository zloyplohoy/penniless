"""Encrypt backups in the age format, https://age-encryption.org."""

from pathlib import Path

import pyrage
from pyrage import x25519

from penniless.ports import InvalidBackupError, InvalidPrivateKeyError, StorageError


class AgeEncryption:
    """Encrypt with the public key in a file. The age tool can decrypt it too."""

    def __init__(self, public_key_path: Path) -> None:
        """Make the adapter.

        Args:
            public_key_path: The file of the public key. It can be missing
                until the first backup.
        """
        self._public_key_path = public_key_path

    def new_private_key(self) -> str:
        """Make an X25519 private key, which each version of age can read."""
        return str(x25519.Identity.generate())

    def use_private_key(self, private_key: str) -> None:
        """Write the public key to its file, in place of an earlier one."""
        public_key = _identity(private_key).to_public()
        try:
            self._public_key_path.parent.mkdir(parents=True, exist_ok=True)
            self._public_key_path.write_text(f"{public_key}\n")
        except OSError as err:
            raise StorageError(f"cannot write the public key: {err}") from err

    def encrypt(self, content: bytes) -> bytes:
        """Encrypt the content with the public key in the file."""
        try:
            public_key = self._public_key_path.read_text().strip()
        except OSError as err:
            raise StorageError(
                "cannot read the public key. To make one, use: penniless backup key"
            ) from err
        return pyrage.encrypt(content, [x25519.Recipient.from_str(public_key)])

    def decrypt(self, content: bytes, private_key: str) -> bytes:
        """Decrypt the content. age finds each changed or missing byte."""
        identity = _identity(private_key)
        try:
            return pyrage.decrypt(content, [identity])
        except pyrage.DecryptError as err:
            raise InvalidBackupError(f"cannot decrypt the backup: {err}") from err


def _identity(private_key: str) -> x25519.Identity:
    try:
        return x25519.Identity.from_str(private_key)
    except pyrage.IdentityError as err:
        raise InvalidPrivateKeyError(
            "this is not a private key. It starts with AGE-SECRET-KEY-1"
        ) from err
