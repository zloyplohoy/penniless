"""Tests for the report service on the SQLite adapters.

The reports have their own tests in tests/test_ledger.py. These tests check
that the service gives them what is stored now.
"""

import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    Account,
    AccountType,
    Category,
    IngestedExport,
    Kind,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ledger import (
    CategoryCount,
    CategoryTrend,
    MerchantCount,
    MonthlyTotals,
)
from penniless.services.report_service import ReportService

EXPORT = IngestedExport(
    sha256="a" * 64,
    name="export.csv",
    ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
    account="account-a",
    period=None,
)


def expense(line: int, description: str) -> Transaction:
    """Build an expense of 10.00 from one line of the export."""
    return Transaction(
        account=EXPORT.account,
        started_on=date(2026, 10, 1),
        description=description,
        amount=Decimal("-10.00"),
        identity_key=f"key-{line}",
        source_row=SourceRow(EXPORT.sha256, line),
    )


def test_a_change_applies_to_the_transactions_that_are_stored_already(
    connection: sqlite3.Connection,
) -> None:
    """A new alias, a new category and a new description move the counts."""
    transactions = SQLiteTransactionRepository(connection)
    transactions.add_account(Account(EXPORT.account, AccountType.REVOLUT))
    stored = (expense(2, "Grocer"), expense(3, "GROCER 7"), expense(4, "Cafe"))
    with transactions.exclusive_change() as change:
        change.add_export(EXPORT, b"export", stored, ())
    merchants = SQLiteMerchantRepository(connection)
    for category in ("Eating out", "Food"):
        merchants.add_category(Category(category, Kind.EXPENSE))
    merchants.add_alias("grocer", "Grocer")
    merchants.add_alias("grocer 7", "Grocer")
    service = ReportService(transactions, merchants)

    merchants.set_category("Grocer", "Food")
    assert service.category_counts() == (
        CategoryCount("Food", Kind.EXPENSE, merchants=1, transactions=2),
        CategoryCount("Eating out", Kind.EXPENSE, merchants=0, transactions=0),
    )

    merchants.set_category("Grocer", "Eating out")
    merchants.add_alias("cafe", "Lunch")
    merchants.set_category("Lunch", "Eating out")
    assert service.category_counts() == (
        CategoryCount("Eating out", Kind.EXPENSE, merchants=2, transactions=3),
        CategoryCount("Food", Kind.EXPENSE, merchants=0, transactions=0),
    )

    with transactions.exclusive_change() as change:
        change.replace_transactions(
            (*stored[:2], replace(stored[2], description="Bakery 4")), ()
        )
    assert service.merchant_counts() == (
        MerchantCount("Grocer", "Eating out", aliases=2, transactions=2),
        MerchantCount("Bakery 4", None, aliases=0, transactions=1),
    )


def test_the_stored_pairs_make_the_transfers(connection: sqlite3.Connection) -> None:
    """Without the pair, the two sides are an expense and an income."""
    transactions = SQLiteTransactionRepository(connection)
    transactions.add_account(Account(EXPORT.account, AccountType.REVOLUT))
    outgoing = expense(2, "Bill")
    incoming = replace(
        outgoing, account="card", amount=Decimal("10.00"), identity_key="key-3"
    )
    with transactions.exclusive_change() as change:
        change.add_export(
            EXPORT, b"export", (outgoing, incoming), (TransferPair(outgoing, incoming),)
        )
    service = ReportService(transactions, SQLiteMerchantRepository(connection))

    assert service.monthly_totals() == tuple(
        MonthlyTotals(account, date(2026, 10, 1), Decimal(0), Decimal(0), transfer)
        for account, transfer in (
            ("account-a", Decimal("-10.00")),
            ("card", Decimal("10.00")),
        )
    )
    october = date(2026, 10, 1)
    report = service.month_report(october, october)
    assert (report.expense, len(report.entries)) == (Decimal(0), 2)
    assert report.trends == (CategoryTrend(None, (Decimal(0),)),)
