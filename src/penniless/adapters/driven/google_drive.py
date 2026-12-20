"""Keep backups in a folder on Google Drive."""

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from email.message import Message
from functools import cached_property
from pathlib import Path
from typing import Any

from penniless.ports import BackupStorageError

DEVICE_CODE_URL = "https://oauth2.googleapis.com/device/code"
ACCESS_URL = "https://oauth2.googleapis.com/token"
FILES_URL = "https://www.googleapis.com/drive/v3/files"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"

SCOPE = "https://www.googleapis.com/auth/drive.file"
"""Gives access only to the files that this app makes."""

FOLDER = "penniless-backups"
SUFFIX = ".sqlite.age"

_FOLDER_TYPE = "application/vnd.google-apps.folder"


class GoogleLogin:
    """Log in with a code that the owner enters on any device with a browser."""

    def log_in(
        self, client_id: str, client_secret: str, show: Callable[[str, str], None]
    ) -> str:
        """Give the login as JSON. It is valid until the owner revokes it."""
        client = {"client_id": client_id, "client_secret": client_secret}
        device = _post_form(DEVICE_CODE_URL, {"client_id": client_id, "scope": SCOPE})
        show(device["verification_url"], device["user_code"])

        wait = device["interval"]
        deadline = time.monotonic() + device["expires_in"]
        while time.monotonic() < deadline:
            time.sleep(wait)
            try:
                tokens = _post_form(
                    ACCESS_URL,
                    {
                        **client,
                        "device_code": device["device_code"],
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    },
                )
            except _RefusedError as err:
                if err.reason == "slow_down":
                    wait += 5
                elif err.reason != "authorization_pending":
                    raise
            else:
                return json.dumps({**client, "refresh_token": tokens["refresh_token"]})
        raise BackupStorageError("the code expired. Log in again")


class GoogleDriveStorage:
    """Keep each backup as one file in the folder penniless-backups."""

    def __init__(self, login_path: Path) -> None:
        """Make the adapter. It connects only when a method needs it.

        Args:
            login_path: The file with the login that GoogleLogin gave.
        """
        self._login_path = login_path

    def store(self, timestamp: str, content: bytes) -> None:
        """Upload a file, and compare the checksum of Google with its bytes."""
        name = {"name": f"{timestamp}{SUFFIX}", "parents": [self._folder_id]}
        headers, _ = self._send(
            "POST",
            f"{UPLOAD_URL}?uploadType=resumable&fields=md5Checksum",
            json.dumps(name).encode(),
        )
        _, answer = self._send("PUT", headers["Location"], content)
        _check(content, json.loads(answer))

    def timestamps(self) -> tuple[str, ...]:
        """List the files that have the name of a backup."""
        return tuple(sorted(self._backups()))

    def load(self, timestamp: str) -> bytes:
        """Download a file, and compare the checksum of Google with its bytes."""
        file = self._backups()[timestamp]
        _, content = self._send("GET", f"{FILES_URL}/{file['id']}?alt=media")
        _check(content, file)
        return content

    @cached_property
    def _access_token(self) -> str:
        try:
            login = json.loads(self._login_path.read_text())
        except OSError as err:
            raise BackupStorageError("there is no Google login") from err
        return _post_form(ACCESS_URL, {**login, "grant_type": "refresh_token"})[
            "access_token"
        ]

    @cached_property
    def _folder_id(self) -> str:
        folders = self._find(f"name = '{FOLDER}' and mimeType = '{_FOLDER_TYPE}'")
        if folders:
            return folders[0]["id"]
        folder = {"name": FOLDER, "mimeType": _FOLDER_TYPE}
        _, answer = self._send("POST", FILES_URL, json.dumps(folder).encode())
        return json.loads(answer)["id"]

    def _backups(self) -> dict[str, dict[str, str]]:
        return {
            file["name"].removesuffix(SUFFIX): file
            for file in self._find(f"'{self._folder_id}' in parents")
            if file["name"].endswith(SUFFIX)
        }

    def _find(self, query: str) -> list[dict[str, str]]:
        files: list[dict[str, str]] = []
        page: dict[str, str] = {}
        while True:
            fields = urllib.parse.urlencode(
                {
                    "q": f"{query} and trashed = false",
                    "fields": "nextPageToken,files(id,name,md5Checksum)",
                    "pageSize": 1000,
                    **page,
                }
            )
            answer = json.loads(self._send("GET", f"{FILES_URL}?{fields}")[1])
            files += answer["files"]
            if "nextPageToken" not in answer:
                return files
            page = {"pageToken": answer["nextPageToken"]}

    def _send(
        self, method: str, url: str, body: bytes | None = None
    ) -> tuple[Message, bytes]:
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
        }
        return _request(urllib.request.Request(url, body, headers, method=method))


class _RefusedError(BackupStorageError):
    """Google answered with an error. The reason is its code, or its whole text."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(f"Google answered {status}: {reason}")
        self.reason = reason


def _post_form(url: str, fields: dict[str, str]) -> dict[str, Any]:
    body = urllib.parse.urlencode(fields).encode()
    return json.loads(_request(urllib.request.Request(url, body))[1])


def _request(request: urllib.request.Request) -> tuple[Message, bytes]:
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.headers, response.read()
    except urllib.error.HTTPError as err:
        with err:
            text = err.read().decode(errors="replace")
        try:
            reason = json.loads(text)["error"]
        except ValueError, KeyError:
            reason = text
        raise _RefusedError(err.code, str(reason)) from err
    except OSError as err:
        raise BackupStorageError(f"cannot reach {request.host}: {err}") from err


def _check(content: bytes, file: dict[str, str]) -> None:
    checksum = hashlib.md5(content, usedforsecurity=False).hexdigest()
    if checksum != file["md5Checksum"]:
        raise BackupStorageError("the backup was damaged on the way. Try again")
