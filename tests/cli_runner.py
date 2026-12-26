"""Run the command line on the SQLite adapters, for the CLI tests."""

import sqlite3
from datetime import UTC, datetime

from penniless.adapters.driven.json_merchant_list import JsonMerchantList
from penniless.adapters.driven.revolut_export_reader import RevolutExportReader
from penniless.adapters.driven.seb_credit_export_reader import SebCreditExportReader
from penniless.adapters.driven.seb_debit_export_reader import SebDebitExportReader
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

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
"""The time of each ingest that run_cli makes."""

OCTOBER = ("--from", "2026-10-01", "--to", "2026-10-31")
"""The period of an export, as arguments of the export add command."""


def run_cli(
    argv: list[str],
    connection: sqlite3.Connection,
    repository: TransactionRepository | None = None,
) -> int:
    """Build the services on the SQLite adapters and run the command line once.

    Args:
        argv: The arguments of the command line.
        connection: The database of all services.
        repository: A transaction repository in place of the SQLite one, for a
            test that needs a storage failure that a closed connection cannot
            give.

    Returns:
        The exit code of the command.
    """
    transactions = repository or SQLiteTransactionRepository(connection)
    merchants = SQLiteMerchantRepository(connection)
    return cli.run(
        cli.parse(argv),
        ingest_service=IngestService(
            (RevolutExportReader(), SebDebitExportReader(), SebCreditExportReader()),
            transactions,
            lambda: NOW,
        ),
        transaction_repository=transactions,
        report_service=ReportService(transactions, merchants),
        merchant_service=MerchantService(merchants, JsonMerchantList(), transactions),
    )
