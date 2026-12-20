"""The composition root, and the entry points of the command line and the web.

This is the only module that builds concrete adapters.
"""

import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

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
"""The database file, relative to the current folder."""


@dataclass(frozen=True, slots=True)
class _Services:
    ingest_service: IngestService
    transaction_repository: TransactionRepository
    report_service: ReportService
    merchant_service: MerchantService


def _now() -> datetime:
    return datetime.now(UTC)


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
    argv: Sequence[str] | None = None, *, database_path: Path = DATABASE_PATH
) -> int:
    """Build the adapters and the services, and run one command.

    Open the database before the command and close it after the command. Help and
    invalid arguments end the process before that, so they make no database file.
    The server command opens no database here, because each request opens its own.

    Args:
        argv: The arguments of the command line, without the program name.
            If it is None, main uses the arguments of the process
            (``sys.argv[1:]``). The entry point gives None.
        database_path: The database file. Tests give a temporary file.

    Returns:
        The exit code of the command.
    """
    if argv is None:
        argv = sys.argv[1:]

    args = cli.parse(argv)
    if args.command == "server":
        return _run_server(args.port, database_path)

    with _open_services(database_path) as services:
        return cli.run(
            args,
            ingest_service=services.ingest_service,
            transaction_repository=services.transaction_repository,
            report_service=services.report_service,
            merchant_service=services.merchant_service,
        )


def _run_server(port: int, database_path: Path) -> int:
    import uvicorn

    uvicorn.run(web_app(database_path=database_path), host="127.0.0.1", port=port)
    return 0


def web_app(*, database_path: Path = DATABASE_PATH) -> FastAPI:
    """Build the web app, once for each start of the web server.

    The server command calls this. `just dev` gives its name to uvicorn, which can
    then load the code again after a change.

    Each request opens the database and closes it, as each command does.

    Args:
        database_path: The database file. Tests give a temporary file. The
            web server gives none.

    Returns:
        The web app.
    """
    # Import the web framework only here and in _run_server. It more than doubles
    # the start time of each other command.
    from penniless.adapters.driving import web

    @contextmanager
    def open_report_service() -> Generator[ReportService]:
        with _open_services(database_path) as services:
            yield services.report_service

    return web.create_app(open_report_service)
