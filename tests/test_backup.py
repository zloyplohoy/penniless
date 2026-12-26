"""Tests for the backup commands, on a Google server that runs in the test.

The commands run through main, with the real encryption and a real database
file. Only Google and the typing of the owner are replaced.
"""

import hashlib
import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import pyrage
import pytest
from fastapi.testclient import TestClient
from pyrage import x25519

import penniless.main
from penniless.adapters.driven import google_drive
from penniless.main import main, web_app

LOGIN = {"client_id": "id", "client_secret": "secret", "refresh_token": "refresh"}


class Google:
    """What the Google server of the test has and answers.

    Attributes:
        files: Each stored file by its ID.
        errors: The answers that the next requests get, as a status and a body.
        alerts: The number of times that the alert address was opened.
        expires_in: The seconds that a login code is valid.
        address: The address of the server.
    """

    def __init__(self) -> None:
        """Make a server without files."""
        self.files: dict[str, dict[str, Any]] = {}
        self.errors: list[tuple[int, str]] = []
        self.alerts = 0
        self.expires_in = 60
        self.address = ""

    def answer(
        self, method: str, url: str, body: bytes
    ) -> tuple[int, dict[str, str], Any]:
        """Answer one request with a status, headers and a body."""
        path, query = urlsplit(url).path, dict(parse_qsl(urlsplit(url).query))
        if self.errors:
            status, text = self.errors.pop(0)
            return status, {}, text.encode()
        match method, path:
            case "GET", "/alert":
                self.alerts += 1
                return 200, {}, b""
            case "POST", "/device":
                assert dict(parse_qsl(body.decode()))["scope"].endswith("/drive.file")
                device = {"device_code": "device", "user_code": "ABCD-EFGH"}
                times = {"interval": 0, "expires_in": self.expires_in}
                page = {"verification_url": "https://google.test/device"}
                return 200, {}, device | times | page
            case "POST", "/token":
                return 200, {}, {"access_token": "access", "refresh_token": "refresh"}
            case "GET", "/files":
                return 200, {}, self._list(query)
            case "POST", "/files":
                self.files["folder"] = json.loads(body)
                return 200, {}, {"id": "folder"}
            case "POST", "/upload":
                new = f"file{len(self.files)}"
                self.files[new] = json.loads(body)
                return 200, {"Location": f"{self.address}/upload?id={new}"}, b""
            case "PUT", "/upload":
                file = self.files[query["id"]]
                file["content"] = body
                file["md5Checksum"] = hashlib.md5(body).hexdigest()
                return 200, {}, {"md5Checksum": file["md5Checksum"]}
        return 200, {}, self.files[path.removeprefix("/files/")]["content"]

    def _list(self, query: dict[str, str]) -> dict[str, Any]:
        # One file on each page, so that a list of two needs the next page
        wants_folder = "mimeType" in query["q"]
        found = [
            {"id": key, "name": file["name"], "md5Checksum": file.get("md5Checksum")}
            for key, file in self.files.items()
            if ("mimeType" in file) == wants_folder
        ]
        start = int(query.get("pageToken", 0))
        rest = {"nextPageToken": str(start + 1)} if len(found) > start + 1 else {}
        return {"files": found[start : start + 1], **rest}


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Iterator[Google]:
    """Run a Google server, and make the app use it."""
    google = Google()

    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            status, headers, answer = google.answer(self.command, self.path, body)
            content = answer if isinstance(answer, bytes) else json.dumps(answer)
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(
                content if isinstance(content, bytes) else content.encode()
            )

        do_GET = do_POST = do_PUT = _handle

        def log_message(self, format: str, *args: object) -> None:
            """Print nothing."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        google.address = f"http://127.0.0.1:{server.server_port}"
        for name, path in {
            "DEVICE_CODE_URL": "device",
            "ACCESS_URL": "token",
            "FILES_URL": "files",
            "UPLOAD_URL": "upload",
        }.items():
            monkeypatch.setattr(google_drive, name, f"{google.address}/{path}")
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        yield google
        server.shutdown()


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Give the list of what the owner types next."""
    typed: list[str] = []
    monkeypatch.setattr("getpass.getpass", lambda prompt: typed.pop(0))
    monkeypatch.setattr("builtins.input", lambda: typed.pop(0))
    return typed


@pytest.fixture
def database(tmp_path: Path) -> Path:
    """Give a database file with one account."""
    path = tmp_path / "app" / "penniless.sqlite"
    assert (
        main(["account", "add", "first", "--type", "revolut"], database_path=path) == 0
    )
    return path


@pytest.fixture
def backup(
    tmp_path: Path,
    database: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Callable[..., tuple[int, str, str]]:
    """Give a function that runs one backup command, each a minute after the last.

    It returns the exit code, stdout and stderr.
    """
    credentials = tmp_path / "credentials"
    credentials.mkdir()
    (credentials / "google").write_text(json.dumps(LOGIN))
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(credentials))
    minutes = iter(range(60))
    start = datetime(2026, 12, 20, 2, 0, tzinfo=UTC)
    monkeypatch.setattr(
        penniless.main, "_now", lambda: start + timedelta(minutes=next(minutes))
    )

    def run(*argv: str) -> tuple[int, str, str]:
        capsys.readouterr()
        exit_code = main(["backup", *argv], database_path=database)
        return exit_code, *capsys.readouterr()

    return run


@pytest.fixture
def private_key(backup: Callable[..., tuple[int, str, str]], typed: list[str]) -> str:
    """Set a private key that the owner has already."""
    key = "AGE-SECRET-KEY-1N9JEPW6DWJ0ZQUDX63F5A03GX8QUW7PXDE39N8UYF82VZ9PC8UFS3M7XA9"
    typed.append(key)
    assert backup("key") == (
        0,
        (
            "If you have a private key already, paste it. It does not show.\n"
            "the next backups use this key\n"
        ),
        "",
    )
    return key


def accounts(database: Path) -> list[str]:
    """Give the names of the accounts in a database file."""
    with sqlite3.connect(database) as connection:
        names = [name for (name,) in connection.execute("SELECT name FROM accounts")]
    connection.close()
    return names


def test_restore_gives_the_data_of_the_backup_and_keeps_the_previous_database(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    database: Path,
    typed: list[str],
    private_key: str,
) -> None:
    """Without a timestamp, restore takes the newest backup."""
    assert backup("create") == (0, "stored the backup 2026-12-20T020000Z\n", "")
    main(["account", "add", "second", "--type", "revolut"], database_path=database)
    assert backup("create") == (0, "stored the backup 2026-12-20T020100Z\n", "")
    main(["account", "add", "third", "--type", "revolut"], database_path=database)
    assert backup("list") == (0, "2026-12-20T020000Z\n2026-12-20T020100Z\n", "")

    typed.append(private_key)
    newest = backup("restore")

    kept = database.with_name("2026-12-20T020200Z.bak")
    assert newest == (
        0,
        f"restored the backup 2026-12-20T020100Z\nthe previous database is {kept}\n",
        "",
    )
    assert accounts(database) == ["first", "second"]
    assert accounts(kept) == ["first", "second", "third"]

    typed.append(private_key)
    assert backup("restore", "2026-12-20T020000Z")[0] == 0
    assert accounts(database) == ["first"]


def test_google_gets_no_readable_data(
    google: Google, backup: Callable[..., tuple[int, str, str]], private_key: str
) -> None:
    """The only file outside the folder is an age file with the backup name."""
    backup("create")

    (file,) = (file for key, file in google.files.items() if key != "folder")
    assert file["name"] == "2026-12-20T020000Z.sqlite.age"
    assert file["parents"] == ["folder"]
    assert file["content"].startswith(b"age-encryption.org/v1")
    assert b"SQLite format" not in file["content"]


def test_restore_on_a_new_computer_makes_a_database_that_only_its_owner_can_read(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    database: Path,
    typed: list[str],
    private_key: str,
) -> None:
    """There is no previous database, so the command names none."""
    backup("create")
    database.unlink()
    database.parent.joinpath("backup-key.pub").unlink()
    database.parent.rmdir()

    typed.append(private_key)
    assert backup("restore") == (0, "restored the backup 2026-12-20T020000Z\n", "")

    assert accounts(database) == ["first"]
    assert database.stat().st_mode & 0o777 == 0o600


def test_restore_moves_the_journal_of_the_previous_database(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    database: Path,
    typed: list[str],
    private_key: str,
) -> None:
    """A journal that a crash left must not change the restored database."""
    backup("create")
    journal = database.with_name("penniless.sqlite-journal")
    journal.write_bytes(b"old")

    typed.append(private_key)
    backup("restore")

    assert not journal.exists()
    kept = database.with_name("2026-12-20T020100Z.bak-journal")
    assert kept.read_bytes() == b"old"


def test_a_new_private_key_is_used_only_after_the_owner_saved_it(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    database: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The owner pastes the new key back. A different text changes nothing."""
    public_key = database.with_name("backup-key.pub")
    shown: list[str] = []

    def paste_wrong(prompt: str) -> str:
        return "" if "new one" in prompt else "wrong"

    monkeypatch.setattr("getpass.getpass", paste_wrong)
    exit_code, _, error = backup("key")
    assert exit_code == 1
    assert error == (
        "penniless: the two keys are different, so nothing changed. Try again\n"
    )
    assert not public_key.exists()

    def paste_shown(prompt: str) -> str:
        if "new one" in prompt:
            return ""
        shown.extend(
            line
            for line in capsys.readouterr().out.splitlines()
            if line.startswith("AGE-SECRET-KEY-1")
        )
        return shown[0]

    monkeypatch.setattr("getpass.getpass", paste_shown)
    assert backup("key") == (0, "the next backups use this key\n", "")
    assert public_key.read_text().startswith("age1")

    backup("create")
    monkeypatch.setattr("getpass.getpass", lambda prompt: shown[0])
    assert backup("restore")[0] == 0


def test_login_waits_for_the_owner_and_prints_only_the_login_to_stdout(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    typed: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The address and the code go to stderr. slow_down makes the wait longer."""
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        # Google gives the code first. Then it answers that it has to wait.
        if not waits:
            google.errors += [
                (428, '{"error": "authorization_pending"}'),
                (403, '{"error": "slow_down"}'),
            ]
        waits.append(seconds)

    monkeypatch.setattr("time.sleep", sleep)
    typed += ["id", "secret"]

    exit_code, out, error = backup("login")

    assert exit_code == 0
    assert json.loads(out) == LOGIN
    assert error == (
        "Google client ID:\n"
        "\nOpen https://google.test/device\nand enter the code ABCD-EFGH\n\n"
    )
    assert waits == [0, 0, 5]


def test_login_stops_when_the_owner_refuses_or_is_too_late(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    typed: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both print no login, so no program stores one."""
    typed += ["id", "secret", "id", "secret"]
    monkeypatch.setattr(
        "time.sleep",
        lambda seconds: google.errors.append((403, '{"error": "access_denied"}')),
    )
    exit_code, out, error = backup("login")
    assert (exit_code, out) == (1, "")
    assert error.endswith("penniless: Google answered 403: access_denied\n")

    google.errors.clear()
    google.expires_in = 0
    exit_code, out, error = backup("login")
    assert (exit_code, out) == (1, "")
    assert error.endswith("penniless: the code expired. Log in again\n")


def test_each_backup_opens_the_alert_address(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    tmp_path: Path,
    private_key: str,
) -> None:
    """A failed backup does not open it. A bad address is an error."""
    alert = tmp_path / "credentials" / "alert"
    alert.write_text(f"{google.address}/alert")

    assert backup("create")[0] == 0
    assert google.alerts == 1

    google.errors.append((503, "down"))
    assert backup("create") == (1, "", "penniless: Google answered 503: down\n")
    assert google.alerts == 1

    alert.write_text("not an address")
    exit_code, _, error = backup("create")
    assert exit_code == 1
    assert error.startswith(
        "penniless: the backup is stored, but the alert service failed: "
    )


def test_backup_tells_what_is_missing(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    database: Path,
    tmp_path: Path,
    typed: list[str],
) -> None:
    """It names the key, the login, the server and the database in turn."""
    _, _, error = backup("create")
    assert error == (
        "penniless: cannot read the public key."
        " To make one, use: penniless backup key\n"
    )

    typed.append("not a key")
    _, _, error = backup("key")
    assert error == (
        "penniless: this is not a private key. It starts with AGE-SECRET-KEY-1\n"
    )

    database.unlink()
    _, _, error = backup("create")
    assert error == (f"penniless: cannot back up: there is no database at {database}\n")
    assert not database.exists()

    (tmp_path / "credentials" / "google").unlink()
    assert backup("list") == (1, "", "penniless: there is no Google login\n")


def test_a_server_that_cannot_be_reached_is_an_error(
    backup: Callable[..., tuple[int, str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Port 9 of this computer has no server."""
    monkeypatch.setattr(google_drive, "ACCESS_URL", "http://127.0.0.1:9/token")

    exit_code, _, error = backup("list")

    assert exit_code == 1
    assert error.startswith("penniless: cannot reach 127.0.0.1:9: ")


def test_backup_of_a_database_in_the_middle_of_a_change_has_the_state_before_it(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    database: Path,
    typed: list[str],
    private_key: str,
) -> None:
    """The app can write while the backup runs."""
    connection = sqlite3.connect(database, isolation_level=None)
    connection.execute("BEGIN IMMEDIATE")
    connection.execute("INSERT INTO accounts VALUES ('open', 'revolut')")
    assert backup("create")[0] == 0
    connection.execute("ROLLBACK")
    connection.close()

    typed.append(private_key)
    backup("restore")

    assert accounts(database) == ["first"]


def newer_version(content: bytes) -> bytes:
    """Give a database with the schema version of a later app."""
    with sqlite3.connect(":memory:") as connection:
        connection.deserialize(content)
        connection.execute("PRAGMA user_version = 999")
        changed = connection.serialize()
    connection.close()
    return changed


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda content: b"not a database" * 100, "the backup is not a database: "),
        (
            lambda content: content[:-4096] + b"\xff" * 4096,
            "the backup is damaged: ",
        ),
        (newer_version, "the schema version of the backup must be from 1 to "),
    ],
    ids=["text", "damaged", "newer"],
)
def test_restore_does_not_replace_the_database_with_a_bad_one(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    database: Path,
    typed: list[str],
    private_key: str,
    change: Callable[[bytes], bytes],
    problem: str,
) -> None:
    """The backup decrypts, but the app could not use its database."""
    backup("create")
    key = x25519.Identity.from_str(private_key)
    file = google.files["file1"]
    content = change(pyrage.decrypt(file["content"], [key]))
    file["content"] = pyrage.encrypt(content, [key.to_public()])
    file["md5Checksum"] = hashlib.md5(file["content"]).hexdigest()
    before = database.read_bytes()

    typed.append(private_key)
    exit_code, _, error = backup("restore")

    assert exit_code == 1
    assert error.startswith(f"penniless: {problem}")
    assert database.read_bytes() == before
    assert not list(database.parent.glob("*.bak"))


def test_restore_explains_a_wrong_key_a_damaged_file_and_an_unknown_backup(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    typed: list[str],
    private_key: str,
) -> None:
    """The database does not change in any of these cases."""
    typed += [private_key] * 2
    assert backup("restore")[2] == "penniless: there are no backups\n"
    assert backup("restore", "1999")[2] == "penniless: there is no backup '1999'\n"

    backup("create")
    typed += [str(x25519.Identity.generate()), private_key]
    assert backup("restore")[2] == (
        "penniless: cannot decrypt the backup: No matching keys found\n"
    )
    google.files["file1"]["content"] += b"more"
    assert backup("restore")[2] == (
        "penniless: the backup was damaged on the way. Try again\n"
    )


def test_a_damaged_database_is_not_backed_up(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    database: Path,
    private_key: str,
) -> None:
    """Google gets no file, so each stored backup can be restored."""
    content = database.read_bytes()
    database.write_bytes(content[:-4096] + b"\xff" * 4096)
    _, _, error = backup("create")
    assert error.startswith("penniless: the backup is damaged: ")

    database.write_bytes(b"not a database" * 100)
    _, _, error = backup("create")
    assert error == ("penniless: cannot back up the database: file is not a database\n")
    assert google.files == {}


def test_a_folder_that_cannot_be_written_is_an_error(
    google: Google,
    backup: Callable[..., tuple[int, str, str]],
    database: Path,
    typed: list[str],
    private_key: str,
) -> None:
    """Neither the public key nor the database changes."""
    backup("create")
    database.parent.chmod(0o500)
    database.with_name("backup-key.pub").chmod(0o400)
    typed += [private_key, private_key]
    _, _, key_error = backup("key")
    _, _, restore_error = backup("restore")
    database.parent.chmod(0o700)

    assert key_error.startswith("penniless: cannot write the public key: ")
    assert restore_error.startswith("penniless: cannot restore the database: ")
    assert accounts(database) == ["first"]


def test_files_with_other_names_are_not_backups(
    google: Google, backup: Callable[..., tuple[int, str, str]], private_key: str
) -> None:
    """The owner can put other files in the folder."""
    backup("create")
    google.files["note"] = {"name": "note.txt"}

    assert backup("list")[1] == "2026-12-20T020000Z\n"


def test_the_owner_sets_the_database_in_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The commands and the web app use PENNILESS_DATABASE, in any folder."""
    path = tmp_path / "elsewhere" / "penniless.sqlite"
    monkeypatch.setenv("PENNILESS_DATABASE", str(path))
    monkeypatch.chdir(tmp_path)

    assert main(["account", "add", "first", "--type", "revolut"]) == 0
    assert TestClient(web_app()).get("/").status_code == 200

    assert accounts(path) == ["first"]
    assert [entry.name for entry in tmp_path.iterdir()] == ["elsewhere"]
