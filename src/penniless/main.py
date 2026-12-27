"""The composition root, and the entry points of the command line and the web.

This is the only module that builds concrete adapters.
"""

import argparse
import os
import sys
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from penniless.adapters.driven.json_merchant_list import JsonMerchantList
from penniless.adapters.driven.revolut_export_reader import RevolutExportReader
from penniless.adapters.driven.seb_credit_export_reader import SebCreditExportReader
from penniless.adapters.driven.seb_debit_export_reader import SebDebitExportReader
from penniless.adapters.driven.sqlite_storage.database import open_database
from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.adapters.driving import cli
from penniless.ports import TransactionRepository
from penniless.services.ingest_service import IngestService
from penniless.services.merchant_service import MerchantService
from penniless.services.report_service import ReportService

if TYPE_CHECKING:
    from fastapi import FastAPI

DATABASE_PATH = Path("data") / "penniless.sqlite"
"""The database file, relative to the current folder, if the owner sets no other."""


def _database_path() -> Path:
    return Path(os.environ.get("PENNILESS_DATABASE", DATABASE_PATH))


def _credentials_path() -> Path:
    # systemd sets this variable to a folder that only the service can read
    return Path(os.environ.get("CREDENTIALS_DIRECTORY", Path("data") / "credentials"))


@dataclass(frozen=True, slots=True)
class _Services:
    ingest_service: IngestService
    transaction_repository: TransactionRepository
    report_service: ReportService
    merchant_service: MerchantService


def _now() -> datetime:
    return datetime.now(UTC)


def _today() -> date:
    # The dates in the exports are Swedish dates, so the current month is too
    return _now().astimezone(ZoneInfo("Europe/Stockholm")).date()


@contextmanager
def _open_services(database_path: Path) -> Generator[_Services]:
    with open_database(database_path) as connection:
        transaction_repository = SQLiteTransactionRepository(connection)
        merchant_repository = SQLiteMerchantRepository(connection)
        export_readers = (
            RevolutExportReader(),
            SebDebitExportReader(),
            SebCreditExportReader(),
        )
        yield _Services(
            ingest_service=IngestService(export_readers, transaction_repository, _now),
            transaction_repository=transaction_repository,
            report_service=ReportService(transaction_repository, merchant_repository),
            merchant_service=MerchantService(
                merchant_repository, JsonMerchantList(), transaction_repository
            ),
        )


def main(
    argv: Sequence[str] | None = None, *, database_path: Path | None = None
) -> int:
    """Build the adapters and the services, and run one command.

    Open the database before the command and close it after the command. Help and
    invalid arguments end the process before that, so they make no database file.
    The server command opens no database here, because each request opens its own.
    The backup commands open none either: a restore replaces the file, and a backup
    must not run a migration first.

    Args:
        argv: The arguments of the command line, without the program name.
            If it is None, main uses the arguments of the process
            (``sys.argv[1:]``). The entry point gives None.
        database_path: The database file. Tests give a temporary file. If it is
            None, main uses the environment variable PENNILESS_DATABASE, and
            without it DATABASE_PATH.

    Returns:
        The exit code of the command.
    """
    if argv is None:
        argv = sys.argv[1:]

    args = cli.parse(argv)
    database_path = database_path or _database_path()
    if args.command == "server":
        return _run_server(args.port, database_path, reload=args.reload)
    if args.command.startswith("backup "):
        return _run_backup(args, database_path)

    with _open_services(database_path) as services:
        return cli.run(
            args,
            ingest_service=services.ingest_service,
            transaction_repository=services.transaction_repository,
            report_service=services.report_service,
            merchant_service=services.merchant_service,
        )


def _run_server(port: int, database_path: Path, *, reload: bool) -> int:
    import uvicorn

    host = "127.0.0.1"
    if not reload:
        uvicorn.run(web_app(database_path=database_path), host=host, port=port)
        return 0

    # Each reload builds the app in a new process, which gets only the name of
    # web_app and the environment
    os.environ["PENNILESS_DATABASE"] = str(database_path)
    uvicorn.run(
        "penniless.main:web_app",
        factory=True,
        host=host,
        port=port,
        reload=True,
        reload_dirs=[str(Path(__file__).parent)],
    )
    return 0


def _run_backup(args: argparse.Namespace, database_path: Path) -> int:
    # The other commands do not need these modules, so they start faster
    from penniless.adapters.driven.age_encryption import AgeEncryption
    from penniless.adapters.driven.google_drive import GoogleDriveStorage, GoogleLogin
    from penniless.adapters.driven.http_alert import HttpAlert
    from penniless.adapters.driven.sqlite_storage.database_file import (
        SQLiteDatabaseFile,
    )
    from penniless.services.backup_service import BackupService

    credentials = _credentials_path()
    backup_service = BackupService(
        SQLiteDatabaseFile(database_path),
        AgeEncryption(database_path.with_name("backup-key.pub")),
        GoogleDriveStorage(credentials / "google"),
        HttpAlert(credentials / "alert"),
        _now,
    )
    return cli.run_backup(
        args, backup_service=backup_service, storage_login=GoogleLogin()
    )


def web_app(
    *, database_path: Path | None = None, today: Callable[[], date] | None = None
) -> FastAPI:
    """Build the web app, once for each start of the web server.

    The server command calls this. With --reload it gives the name of this function to
    uvicorn, which can then load the code again after a change.

    Each request opens the database and closes it, as each command does.

    Args:
        database_path: The database file, as for main. Tests give a temporary
            file. The web server gives none.
        today: Gives the date of today. Tests give a fixed date. If it is None,
            the clock gives the date.

    Returns:
        The web app.
    """
    # Import the web framework only here and in _run_server. It more than doubles
    # the start time of each other command.
    from penniless.adapters.driving import web

    path = database_path or _database_path()
    return web.create_app(lambda: _open_services(path), today or _today)
