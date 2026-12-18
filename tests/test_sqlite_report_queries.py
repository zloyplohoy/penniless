"""Checks for the SQLite report queries.

The tests store transactions with the SQLite repository, then read the
report from the view on the same connection.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import migrate, open_database
from penniless.adapters.driven.sqlite_storage.migrations import MIGRATIONS
from penniless.adapters.driven.sqlite_storage.report_queries import (
    SQLiteReportQueries,
)
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    ExportRow,
    IngestedExport,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ports import MonthlyTotals, StorageError


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a connection to a new database on the current schema."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        yield connection


EXPORT = IngestedExport(
    sha256="a" * 64,
    name="export.csv",
    ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
    account="account-a",
    source="Revolut CSV",
)


def store(
    connection: sqlite3.Connection,
    values: tuple[tuple[str, date, str, Decimal], ...],
) -> tuple[Transaction, ...]:
    """Store one transaction for each tuple of values, and return them.

    Each tuple has the account, the started-on date, the description and the
    amount.
    """
    lines = range(2, 2 + len(values))
    transactions = tuple(
        Transaction(*value, f"key-{line}", SourceRow(EXPORT.sha256, line))
        for value, line in zip(values, lines, strict=True)
    )
    SQLiteTransactionRepository(connection).add_export(
        EXPORT, tuple(ExportRow(line=line, cells={}) for line in lines), transactions
    )
    return transactions


def link(
    connection: sqlite3.Connection, outgoing: Transaction, incoming: Transaction
) -> None:
    """Store a transfer link from the outgoing to the incoming transaction."""
    SQLiteTransactionRepository(connection).replace_transfers(
        (TransferPair(outgoing=outgoing, incoming=incoming),)
    )


def kinds(connection: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """Read the account, the description and the kind of each transaction."""
    return connection.execute(
        """
        SELECT t.account, t.description, k.kind
        FROM transaction_kinds AS k
        JOIN transactions AS t ON t.id = k.transaction_id
        ORDER BY t.id
        """
    ).fetchall()


def test_monthly_totals_sums_income_and_expense_per_account_and_month(
    connection: sqlite3.Connection,
) -> None:
    """Positive amounts sum to income, negative amounts to expense.

    Items come ordered by month, then by account, whatever the insert order.
    """
    store(
        connection,
        (
            ("seb", date(2026, 10, 31), "Rent", Decimal("-9000.00")),
            ("revolut", date(2026, 10, 1), "Salary", Decimal("25000.00")),
            ("revolut", date(2026, 10, 2), "Transit", Decimal("-38.00")),
            ("revolut", date(2026, 10, 3), "Coffee", Decimal("-42.50")),
            ("revolut", date(2026, 10, 4), "Refund", Decimal("0.01")),
            ("revolut", date(2026, 9, 30), "Transit", Decimal("-38.00")),
        ),
    )

    assert SQLiteReportQueries(connection).monthly_totals() == (
        MonthlyTotals(
            "revolut", date(2026, 9, 1), Decimal("0.00"), Decimal("-38.00"), Decimal(0)
        ),
        MonthlyTotals(
            "revolut",
            date(2026, 10, 1),
            Decimal("25000.01"),
            Decimal("-80.50"),
            Decimal(0),
        ),
        MonthlyTotals(
            "seb", date(2026, 10, 1), Decimal("0.00"), Decimal("-9000.00"), Decimal(0)
        ),
    )


def test_a_refund_on_a_card_account_is_income(
    connection: sqlite3.Connection,
) -> None:
    """A refund does not make the expense of the card account smaller.

    The refund is income until categories net it against the purchase.
    """
    store(
        connection,
        (
            ("seb-credit", date(2026, 10, 1), "Shoes", Decimal("-800.00")),
            ("seb-credit", date(2026, 10, 9), "Shoes refund", Decimal("800.00")),
        ),
    )

    assert SQLiteReportQueries(connection).monthly_totals() == (
        MonthlyTotals(
            "seb-credit",
            date(2026, 10, 1),
            Decimal("800.00"),
            Decimal("-800.00"),
            Decimal(0),
        ),
    )


def test_the_kind_view_gives_income_from_zero_up_and_expense_below_zero(
    connection: sqlite3.Connection,
) -> None:
    """A zero amount is income, and a negative amount is expense.

    A zero amount adds nothing to a sum, so only the view can show its kind.
    Each report view reads the kind from this view.
    """
    store(
        connection,
        (
            ("revolut", date(2026, 10, 1), "Salary", Decimal("25000.00")),
            ("revolut", date(2026, 10, 2), "Free trial", Decimal("0.00")),
            ("revolut", date(2026, 10, 3), "Coffee", Decimal("-0.01")),
        ),
    )

    assert kinds(connection) == [
        ("revolut", "Salary", "income"),
        ("revolut", "Free trial", "income"),
        ("revolut", "Coffee", "expense"),
    ]


TOP_UP = (
    ("seb-credit", date(2026, 10, 7), "REVOLUT**1111*", Decimal("-5000.00")),
    ("revolut", date(2026, 10, 7), "Top-up by *1111", Decimal("5000.00")),
)
"""A top-up from the SEB credit card account to Revolut: two transactions."""


def test_the_kind_view_gives_transfer_for_both_sides_of_a_link(
    connection: sqlite3.Connection,
) -> None:
    """A linked transaction is a transfer, whatever the sign of its amount.

    A transaction with the same amount and no link keeps its kind by sign.
    """
    outgoing, incoming = store(
        connection,
        (
            *TOP_UP,
            ("revolut", date(2026, 10, 8), "Top-up by *1111", Decimal("5000.00")),
        ),
    )[:2]

    link(connection, outgoing, incoming)

    assert kinds(connection) == [
        ("seb-credit", "REVOLUT**1111*", "transfer"),
        ("revolut", "Top-up by *1111", "transfer"),
        ("revolut", "Top-up by *1111", "income"),
    ]


def test_monthly_totals_give_a_transfer_apart_from_income_and_expense(
    connection: sqlite3.Connection,
) -> None:
    """The top-up is not income on Revolut and not expense on the card account.

    The transfer total of each account has the amount of its side.
    """
    outgoing, incoming, *_ = store(
        connection,
        (
            *TOP_UP,
            ("seb-credit", date(2026, 10, 9), "Pharmacy", Decimal("-67.23")),
            ("revolut", date(2026, 10, 12), "Transit", Decimal("-38.00")),
        ),
    )

    link(connection, outgoing, incoming)

    assert SQLiteReportQueries(connection).monthly_totals() == (
        MonthlyTotals(
            "revolut",
            date(2026, 10, 1),
            income=Decimal("0.00"),
            expense=Decimal("-38.00"),
            transfer=Decimal("5000.00"),
        ),
        MonthlyTotals(
            "seb-credit",
            date(2026, 10, 1),
            income=Decimal("0.00"),
            expense=Decimal("-67.23"),
            transfer=Decimal("-5000.00"),
        ),
    )


def test_a_database_from_before_the_kinds_keeps_its_transactions(
    tmp_path: Path,
) -> None:
    """A database from before the kind view gets the report by kind.

    The new script changes only views, so the stored transactions stay.
    """
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:8])
        connection.execute(
            """
            INSERT INTO exports (sha256, name, ingested_at, account, source)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                EXPORT.sha256,
                EXPORT.name,
                "2026-12-17T10:00:00+00:00",
                "seb",
                "SEB debit CSV",
            ),
        )
        connection.execute(
            "INSERT INTO export_rows (export_id, line, cells) VALUES (1, 2, '{}')"
        )
        connection.execute(
            "INSERT INTO export_rows (export_id, line, cells) VALUES (1, 3, '{}')"
        )
        connection.execute(
            """
            INSERT INTO transactions
                (account, started_on, description, amount, identity_key,
                 export_row_id)
            VALUES
                ('seb', '2026-10-01', 'Salary', 2500000, 'key-2', 1),
                ('seb', '2026-10-02', 'Rent', -900000, 'key-3', 2)
            """
        )

    with open_database(path) as connection:
        assert [
            transaction.description
            for transaction in SQLiteTransactionRepository(connection).list_all()
        ] == ["Salary", "Rent"]
        assert SQLiteReportQueries(connection).monthly_totals() == (
            MonthlyTotals(
                "seb",
                date(2026, 10, 1),
                Decimal("25000.00"),
                Decimal("-9000.00"),
                Decimal(0),
            ),
        )


def test_a_database_from_before_transfer_links_keeps_its_transactions(
    tmp_path: Path,
) -> None:
    """A database from before the links has no links, and keeps its transactions.

    Each transaction keeps its kind by sign until a link names it.
    """
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:9])
        connection.execute(
            """
            INSERT INTO exports (sha256, name, ingested_at, account, source)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                EXPORT.sha256,
                EXPORT.name,
                "2026-12-17T10:00:00+00:00",
                "revolut",
                "Revolut CSV",
            ),
        )
        connection.execute(
            "INSERT INTO export_rows (export_id, line, cells) VALUES (1, 2, '{}')"
        )
        connection.execute(
            """
            INSERT INTO transactions
                (account, started_on, description, amount, identity_key,
                 export_row_id)
            VALUES
                ('seb-credit', '2026-10-07', 'REVOLUT**1111*', -500000, 'key-2', 1),
                ('revolut', '2026-10-07', 'Top-up by *1111', 500000, 'key-3', 1)
            """
        )

    with open_database(path) as connection:
        repository = SQLiteTransactionRepository(connection)
        assert repository.list_transfers() == ()
        assert kinds(connection) == [
            ("seb-credit", "REVOLUT**1111*", "expense"),
            ("revolut", "Top-up by *1111", "income"),
        ]

        link(connection, *repository.list_all())

        assert kinds(connection) == [
            ("seb-credit", "REVOLUT**1111*", "transfer"),
            ("revolut", "Top-up by *1111", "transfer"),
        ]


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
