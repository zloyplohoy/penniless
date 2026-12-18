"""Fixtures and helpers that several test modules share."""

import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from penniless.adapters.driven.json_merchant_list import JsonMerchantList
from penniless.adapters.driven.revolut_export_reader import RevolutExportReader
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
from penniless.ports import TransactionRepository
from penniless.services.ingest_service import IngestService
from penniless.services.list_service import ListService
from penniless.services.merchant_service import MerchantService
from penniless.services.report_service import ReportService

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
"""The time of each ingest that run_cli makes."""

STORAGE_FAILURE = "Cannot operate on a closed database."
"""The end of the message of each StorageError from a closed connection."""


@pytest.fixture
def connection() -> Iterator[sqlite3.Connection]:
    """Yield a connection to a new database in memory, and close it after the test."""
    with open_database(Path(":memory:")) as connection:
        yield connection


@pytest.fixture
def closed() -> sqlite3.Connection:
    """Give a closed connection, so each storage call raises StorageError."""
    with open_database(Path(":memory:")) as connection:
        return connection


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
    queries = SQLiteReportQueries(connection)
    return cli.run(
        argv,
        ingest_service=IngestService(
            (RevolutExportReader(), SebDebitExportReader()), transactions, lambda: NOW
        ),
        list_service=ListService(transactions),
        report_service=ReportService(queries),
        merchant_service=MerchantService(
            SQLiteMerchantRepository(connection), queries, JsonMerchantList()
        ),
    )
