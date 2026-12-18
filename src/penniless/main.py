"""The composition root and the entry point of the command line.

This is the only module that builds concrete adapters.
"""

import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from penniless.adapters.driven.json_merchant_list import JsonMerchantList
from penniless.adapters.driven.revolut_export_reader import RevolutExportReader
from penniless.adapters.driven.seb_credit_export_reader import SebCreditExportReader
from penniless.adapters.driven.seb_debit_export_reader import SebDebitExportReader
from penniless.adapters.driven.sqlite_storage.database import open_database
from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
from penniless.adapters.driven.sqlite_storage.report_queries import (
    SQLiteReportQueries,
)
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.adapters.driving import cli
from penniless.services.ingest_service import IngestService
from penniless.services.list_service import ListService
from penniless.services.merchant_service import MerchantService
from penniless.services.report_service import ReportService

DATABASE_PATH = Path("data") / "penniless.sqlite"
"""The database file, relative to the current folder."""


def _now() -> datetime:
    return datetime.now(UTC)


def main(
    argv: Sequence[str] | None = None, *, database_path: Path = DATABASE_PATH
) -> int:
    """Build the adapters and the services, and run one command.

    Open the database before the command and close it after the command.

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

    with open_database(database_path) as connection:
        transaction_repository = SQLiteTransactionRepository(connection)

        export_readers = (
            RevolutExportReader(),
            SebDebitExportReader(),
            SebCreditExportReader(),
        )
        ingest_service = IngestService(export_readers, transaction_repository, _now)
        list_service = ListService(transaction_repository)
        report_queries = SQLiteReportQueries(connection)
        report_service = ReportService(report_queries)
        merchant_service = MerchantService(
            SQLiteMerchantRepository(connection), report_queries, JsonMerchantList()
        )

        return cli.run(
            argv,
            ingest_service=ingest_service,
            list_service=list_service,
            report_service=report_service,
            merchant_service=merchant_service,
        )
