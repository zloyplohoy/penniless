"""Checks for the SQLite report queries.

The tests store transactions with the SQLite repository, then read the
report from the view on the same connection.
"""

import sqlite3
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import open_database
from penniless.adapters.driven.sqlite_storage.report_queries import (
    SQLiteReportQueries,
)
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import IngestedExport, Transaction
from penniless.ports import MonthlyTotals, StorageError


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a connection to a new database on the current schema."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        yield connection


def test_monthly_totals_sums_in_and_out_per_account_and_month(
    connection: sqlite3.Connection,
) -> None:
    """Positive amounts sum to money in, negative amounts to money out.

    Items come ordered by month, then by account, whatever the insert order.
    """
    export = IngestedExport(
        sha256="a" * 64,
        name="export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
    )
    SQLiteTransactionRepository(connection).add_export(
        export,
        (),
        (
            Transaction(
                "seb", date(2026, 10, 31), "Rent", Decimal("-9000.00"), "key-1"
            ),
            Transaction(
                "revolut", date(2026, 10, 1), "Salary", Decimal("25000.00"), "key-2"
            ),
            Transaction(
                "revolut", date(2026, 10, 2), "Transit", Decimal("-38.00"), "key-3"
            ),
            Transaction(
                "revolut", date(2026, 10, 3), "Coffee", Decimal("-42.50"), "key-4"
            ),
            Transaction(
                "revolut", date(2026, 10, 4), "Refund", Decimal("0.01"), "key-5"
            ),
            Transaction(
                "revolut", date(2026, 9, 30), "Transit", Decimal("-38.00"), "key-6"
            ),
        ),
    )

    assert SQLiteReportQueries(connection).monthly_totals() == (
        MonthlyTotals("revolut", date(2026, 9, 1), Decimal("0.00"), Decimal("-38.00")),
        MonthlyTotals(
            "revolut", date(2026, 10, 1), Decimal("25000.01"), Decimal("-80.50")
        ),
        MonthlyTotals("seb", date(2026, 10, 1), Decimal("0.00"), Decimal("-9000.00")),
    )


def test_monthly_totals_of_an_empty_database_is_empty(
    connection: sqlite3.Connection,
) -> None:
    """Without transactions, there are no monthly totals."""
    assert SQLiteReportQueries(connection).monthly_totals() == ()


def test_monthly_totals_raises_storage_error_if_the_database_fails(
    tmp_path: Path,
) -> None:
    """monthly_totals on a closed connection raises StorageError."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        queries = SQLiteReportQueries(connection)

    with pytest.raises(StorageError, match="cannot read the monthly totals") as excinfo:
        queries.monthly_totals()

    assert isinstance(excinfo.value.__cause__, sqlite3.ProgrammingError)


def test_a_missing_view_is_not_a_storage_error() -> None:
    """monthly_totals without the view raises sqlite3.OperationalError."""
    connection = sqlite3.connect(":memory:", isolation_level=None)
    try:
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            SQLiteReportQueries(connection).monthly_totals()
    finally:
        connection.close()
