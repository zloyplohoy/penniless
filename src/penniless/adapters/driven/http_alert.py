"""Tell an alert service, such as healthchecks.io, about each backup."""

import urllib.request
from pathlib import Path

from penniless.ports import BackupStorageError


class HttpAlert:
    """Open the address that the alert service gave to the owner."""

    def __init__(self, address_path: Path) -> None:
        """Make the adapter.

        Args:
            address_path: The file of the address. If it is missing, no
                service is told.
        """
        self._address_path = address_path

    def backup_made(self) -> None:
        """Open the address. The answer does not matter, only that there is one."""
        if not self._address_path.exists():
            return
        try:
            urllib.request.urlopen(self._address_path.read_text(), timeout=30).close()
        except (OSError, ValueError) as err:
            raise BackupStorageError(
                f"the backup is stored, but the alert service failed: {err}"
            ) from err
