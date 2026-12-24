"""Tests on the sample database.

The totals are added up by hand from the tables in tests/sample_data.py.
"""

import sqlite3
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sample_data import FIRST_REVOLUT_PERIOD, TODAY, build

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
from penniless.ledger import MonthReport
from penniless.main import web_app
from penniless.services.ingest_service import IngestService
from penniless.services.report_service import ReportService


@pytest.fixture
def sample_connection(sample_database: Path) -> Iterator[sqlite3.Connection]:
    """Yield a connection to a copy of the sample database."""
    with open_database(sample_database) as connection:
        yield connection


def _reports(connection: sqlite3.Connection) -> ReportService:
    return ReportService(
        SQLiteTransactionRepository(connection), SQLiteMerchantRepository(connection)
    )


def _by_category(report: MonthReport) -> dict[str | None, Decimal]:
    """Give the expense of each category that has one in the month."""
    totals = {trend.category: sum(trend.expenses) for trend in report.trends}
    return {name: Decimal(total) for name, total in totals.items() if total}


def test_current_month_has_the_expense_of_each_category(
    sample_connection: sqlite3.Connection,
) -> None:
    """Fees and refunds count. Transfers, pending and reverted payments do not."""
    report = _reports(sample_connection).month_report(date(2026, 10, 1), TODAY)

    assert _by_category(report) == {
        "Clothes": Decimal("-849.00"),
        "Eating out": Decimal("-435.00"),
        "Entertainment": Decimal("-189.00"),
        "Groceries": Decimal("-849.60"),
        "Health": Decimal("-523.00"),
        "Home": Decimal("-9800.00"),
        "Subscriptions": Decimal("-283.74"),
        "Transport": Decimal("-210.00"),
        "Utilities": Decimal("-889.00"),
        None: Decimal("-2985.00"),
    }
    assert report.expense == Decimal("-17013.34")


def test_months_differ_as_the_graph_needs(
    sample_connection: sqlite3.Connection,
) -> None:
    """One month has only bills, one a very large expense, and one a net refund."""
    reports = _reports(sample_connection)

    quiet = reports.month_report(date(2026, 2, 1), TODAY)
    expensive = reports.month_report(date(2025, 12, 1), TODAY)
    refunded = reports.month_report(date(2026, 6, 1), TODAY)

    assert quiet.expense == Decimal("-12011.74")
    assert _by_category(expensive)["Home"] == Decimal("-34790.00")
    assert _by_category(refunded)["Clothes"] == Decimal("899.00")


def test_overlapping_exports_give_each_transaction_once(
    sample_connection: sqlite3.Connection,
) -> None:
    """The later export gives the description, and completes a pending payment."""
    transactions = SQLiteTransactionRepository(sample_connection).list_all()
    june = [
        (transaction.started_on.day, transaction.description)
        for transaction in transactions
        if transaction.account == "revolut"
        and transaction.started_on.replace(day=1) == date(2026, 6, 1)
    ]

    coffee_days = [day for day, description in june if description == "Coffee Bar"]
    assert sorted(coffee_days) == [6, 13, 20, 27]
    assert "COFFEE BAR" not in {description for _, description in june}
    assert june.count((30, "Transit")) == 1


@pytest.mark.parametrize(
    ("change", "pairs"),
    [
        pytest.param("nothing", 26, id="as-built"),
        pytest.param("rebuild", 26, id="after-a-rebuild"),
        pytest.param("remove the first revolut export", 18, id="after-a-removal"),
        pytest.param("remove and add it again", 26, id="after-a-late-ingest"),
    ],
)
def test_no_money_appears_or_disappears(
    sample_connection: sqlite3.Connection, tmp_path: Path, change: str, pairs: int
) -> None:
    """Each transfer pair adds up to zero, and the monthly report to all money."""
    repository = SQLiteTransactionRepository(sample_connection)
    ingest_service = IngestService(
        (RevolutExportReader(), SebDebitExportReader(), SebCreditExportReader()),
        repository,
        lambda: datetime(2026, 10, 15, 12, 0, tzinfo=UTC),
    )
    if change == "rebuild":
        ingest_service.rebuild()
    elif change.startswith("remove"):
        ((sha256, content),) = sample_connection.execute(
            "SELECT sha256, content FROM exports WHERE name = 'revolut-1.csv'"
        ).fetchall()
        ingest_service.remove_export(sha256)
        if change == "remove and add it again":
            export = tmp_path / "revolut-1.csv"
            export.write_bytes(content)
            with export.open("rb") as file:
                ingest_service.ingest(
                    file, export.name, "revolut", FIRST_REVOLUT_PERIOD
                )

    transfers = repository.list_transfers()
    months = _reports(sample_connection).monthly_totals()

    assert len(transfers) == pairs
    assert {pair.outgoing.amount + pair.incoming.amount for pair in transfers} == {0}
    assert sum(m.income + m.expense + m.transfer for m in months) == sum(
        transaction.amount for transaction in repository.list_all()
    )


@pytest.mark.parametrize("path", ["/", "/merchants", "/categories", "/exports/add"])
def test_each_page_shows_the_sample(sample_database: Path, path: str) -> None:
    """Each page works with all the data, and text from a bank adds no tag."""
    client = TestClient(web_app(database_path=sample_database, today=lambda: TODAY))

    response = client.get(path)

    assert response.status_code == 200
    assert '<b>"KAFFE"' not in response.text


def test_web_app_starts_on_the_day_that_it_gets(sample_database: Path) -> None:
    """The home page does not depend on the clock of the computer."""
    client = TestClient(web_app(database_path=sample_database, today=lambda: TODAY))

    page = client.get("/").text

    assert "<title>October 2026 · Penniless</title>" in page
    assert "17,013.34" in page


def test_build_does_not_replace_a_file(tmp_path: Path) -> None:
    """A wrong path must not cost the owner real data."""
    database = tmp_path / "penniless.sqlite"
    database.write_bytes(b"real data")

    with pytest.raises(FileExistsError):
        build(database)

    assert database.read_bytes() == b"real data"
