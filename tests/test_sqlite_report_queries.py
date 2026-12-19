"""Checks for the SQLite report queries.

The tests store transactions with the SQLite repository, then read the
report from the view on the same connection.
"""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import migrate, open_database
from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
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
    Merchant,
    MerchantList,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ports import (
    CategoryCount,
    CategoryTotals,
    MerchantCount,
    MerchantKeyCount,
    MonthlyTotals,
    StorageError,
    UncategorizedTotal,
)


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


def test_monthly_totals_give_a_transfer_apart_from_income_and_expense(
    connection: sqlite3.Connection,
) -> None:
    """The top-up is not income on Revolut and not expense on the card account.

    The transfer total of each account has the amount of its side. A second
    top-up with the same amount and no link stays income.
    """
    outgoing, incoming, *_ = store(
        connection,
        (
            *TOP_UP,
            ("seb-credit", date(2026, 10, 9), "Pharmacy", Decimal("-67.23")),
            ("revolut", date(2026, 10, 12), "Transit", Decimal("-38.00")),
            ("revolut", date(2026, 10, 8), "Top-up by *1111", Decimal("5000.00")),
        ),
    )

    link(connection, outgoing, incoming)

    assert SQLiteReportQueries(connection).monthly_totals() == (
        MonthlyTotals(
            "revolut",
            date(2026, 10, 1),
            income=Decimal("5000.00"),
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


def test_category_totals_net_refunds_and_leave_transfers_out(
    connection: sqlite3.Connection,
) -> None:
    """A refund offsets the expenses of its category in the month of the refund.

    The bill is a transfer, so its category has no item. Kiosk has no category
    and Salary has no merchant, so they share the item without a category. It
    comes last in its month, after the categories from the largest expense up.
    """
    outgoing, incoming, *_ = store(
        connection,
        (
            ("revolut", date(2026, 10, 7), "Card bill", Decimal("-500.00")),
            ("seb-credit", date(2026, 10, 7), "Payment", Decimal("500.00")),
            ("revolut", date(2026, 9, 30), "Tailor", Decimal("-300.00")),
            ("revolut", date(2026, 10, 1), "Tailor", Decimal("100.00")),
            ("revolut", date(2026, 10, 2), "Tailor", Decimal("-120.50")),
            ("seb-credit", date(2026, 10, 3), "Grocer", Decimal("-80.00")),
            ("revolut", date(2026, 10, 31), "Bakery", Decimal("-40.00")),
            ("revolut", date(2026, 10, 5), "Kiosk", Decimal("-900.00")),
            ("revolut", date(2026, 10, 25), "Salary", Decimal("25000.00")),
        ),
    )
    link(connection, outgoing, incoming)
    SQLiteMerchantRepository(connection).replace_merchant_list(
        MerchantList(
            frozenset({"Bills", "Clothes", "Food"}),
            (
                Merchant("Bank", frozenset({"card bill", "payment"}), "Bills"),
                Merchant("Tailor", frozenset({"tailor"}), "Clothes"),
                Merchant("Grocer", frozenset({"grocer"}), "Food"),
                Merchant("Bakery", frozenset({"bakery"}), "Food"),
                Merchant("Kiosk", frozenset({"kiosk"})),
            ),
        )
    )

    september, october = date(2026, 9, 1), date(2026, 10, 1)
    totals = SQLiteReportQueries(connection).category_totals()

    assert totals == (
        CategoryTotals("Clothes", september, Decimal(0), Decimal("-300.00")),
        CategoryTotals("Food", october, Decimal(0), Decimal("-120.00")),
        CategoryTotals("Clothes", october, Decimal("100.00"), Decimal("-120.50")),
        CategoryTotals(None, october, Decimal("25000.00"), Decimal("-900.00")),
    )
    assert totals[2].total == Decimal("-20.50")


def test_uncategorized_totals_list_merchants_and_unassigned_keys_by_spend(
    connection: sqlite3.Connection,
) -> None:
    """The largest spend comes first, so income comes last.

    The two keys of Kiosk count together, and its refund offsets its expense.
    Grocer has a category, and the card bill is a transfer, so neither is in
    the list. Bakery and Cafe have the same total, so their names give the
    order, whichever of them is a merchant.
    """
    day = date(2026, 10, 7)
    outgoing, incoming, *_ = store(
        connection,
        (
            ("revolut", day, "Card bill", Decimal("-500.00")),
            ("seb-credit", day, "Payment", Decimal("500.00")),
            ("revolut", day, "Salary", Decimal("25000.00")),
            ("revolut", day, "Cafe", Decimal("-40.00")),
            ("revolut", day, "Bakery", Decimal("-40.00")),
            ("revolut", day, "Grocer", Decimal("-700.00")),
            ("revolut", day, "Kiosk", Decimal("-90.00")),
            ("seb-credit", date(2026, 9, 1), "Kiosk North", Decimal("-30.50")),
            ("revolut", day, "Kiosk", Decimal("20.00")),
            ("revolut", day, "TAILOR 12", Decimal("-150.00")),
            ("revolut", day, "Tailor", Decimal("-150.00")),
        ),
    )
    link(connection, outgoing, incoming)
    SQLiteMerchantRepository(connection).replace_merchant_list(
        MerchantList(
            frozenset({"Food"}),
            (
                Merchant("Cafe", frozenset({"cafe"})),
                Merchant("Grocer", frozenset({"grocer"}), "Food"),
                Merchant("Kiosk", frozenset({"kiosk", "kiosk north"})),
            ),
        )
    )

    assert SQLiteReportQueries(connection).uncategorized_totals() == (
        UncategorizedTotal(None, "tailor", 2, Decimal("-300.00")),
        UncategorizedTotal("Kiosk", None, 3, Decimal("-100.50")),
        UncategorizedTotal(None, "bakery", 1, Decimal("-40.00")),
        UncategorizedTotal("Cafe", None, 1, Decimal("-40.00")),
        UncategorizedTotal(None, "salary", 1, Decimal("25000.00")),
    )


def on_one_day(*descriptions: str) -> tuple[tuple[str, date, str, Decimal], ...]:
    """Give the values of one expense on one account for each description."""
    return tuple(
        ("revolut", date(2026, 10, 1), description, Decimal("-10.00"))
        for description in descriptions
    )


def test_merchant_key_counts_count_the_transactions_of_each_key(
    connection: sqlite3.Connection,
) -> None:
    """Spellings of one key count together, the largest count first.

    Keys with the same count are sorted by the key. A key gives the merchant
    that has it as an alias, or None.
    """
    store(
        connection,
        on_one_day("Cafe", "Zoo", "BAKERY 12", "CAFÉ", "Arcade 5", "Bakery", "arcade"),
    )
    merchants = SQLiteMerchantRepository(connection)
    merchants.add_merchant("Bakery")
    merchants.add_alias("bakery", "Bakery")

    assert SQLiteReportQueries(connection).merchant_key_counts() == (
        MerchantKeyCount("arcade", None, 2),
        MerchantKeyCount("bakery", "Bakery", 2),
        MerchantKeyCount("cafe", None, 2),
        MerchantKeyCount("zoo", None, 1),
    )


def test_merchant_counts_sum_the_counts_of_the_aliases(
    connection: sqlite3.Connection,
) -> None:
    """Two keys aliased to one merchant give one merchant with the sum.

    A merchant without transactions is in the list with a count of 0. The
    largest count comes first, then the names in order.
    """
    store(
        connection,
        on_one_day("GROCER 12", "Grocer", "Grocer Northside", "Cafe", "Zoo"),
    )
    merchants = SQLiteMerchantRepository(connection)
    merchants.replace_merchant_list(
        MerchantList(
            frozenset({"Food"}),
            (
                Merchant("Grocer", frozenset({"grocer", "grocer northside"}), "Food"),
                Merchant("Cafe", frozenset({"cafe"})),
                Merchant("Bakery", frozenset({"bakery"}), "Food"),
                Merchant("Arcade"),
            ),
        )
    )

    assert SQLiteReportQueries(connection).merchant_counts() == (
        MerchantCount("Grocer", "Food", aliases=2, transactions=3),
        MerchantCount("Cafe", None, aliases=1, transactions=1),
        MerchantCount("Arcade", None, aliases=0, transactions=0),
        MerchantCount("Bakery", "Food", aliases=1, transactions=0),
    )


def test_category_counts_sum_the_counts_of_the_merchants(
    connection: sqlite3.Connection,
) -> None:
    """Each merchant and each transaction counts one time for its category.

    A category without merchants is in the list with counts of 0. The largest
    count of transactions comes first, then the names in order. Zoo has no
    merchant, and Kiosk has no category, so no category counts them.
    """
    store(
        connection,
        on_one_day("GROCER 12", "Grocer", "Grocer Northside", "Bakery", "Kiosk", "Zoo"),
    )
    SQLiteMerchantRepository(connection).replace_merchant_list(
        MerchantList(
            frozenset({"Clothes", "Food", "Books"}),
            (
                Merchant("Grocer", frozenset({"grocer", "grocer northside"}), "Food"),
                Merchant("Bakery", frozenset({"bakery", "bread"}), "Food"),
                Merchant("Tailor", frozenset({"tailor"}), "Clothes"),
                Merchant("Kiosk", frozenset({"kiosk"})),
            ),
        )
    )

    assert SQLiteReportQueries(connection).category_counts() == (
        CategoryCount("Food", merchants=2, transactions=4),
        CategoryCount("Books", merchants=0, transactions=0),
        CategoryCount("Clothes", merchants=1, transactions=0),
    )


def test_a_category_applies_to_the_transactions_stored_before_it(
    connection: sqlite3.Connection,
) -> None:
    """The category of a transaction comes from its merchant when it is read.

    Thus a change of a category or of an alias moves the counts of the old
    transactions, and a rebuild keeps the categories.
    """
    transactions = store(connection, on_one_day("Grocer", "GROCER 7", "Cafe"))
    queries = SQLiteReportQueries(connection)
    merchants = SQLiteMerchantRepository(connection)
    merchants.replace_merchant_list(
        MerchantList(
            frozenset({"Eating out", "Food"}),
            (Merchant("Cafe", category="Eating out"), Merchant("Grocer")),
        )
    )
    merchants.add_alias("grocer", "Grocer")

    merchants.set_category("Grocer", "Food")
    assert queries.category_counts() == (
        CategoryCount("Food", merchants=1, transactions=2),
        CategoryCount("Eating out", merchants=1, transactions=0),
    )

    merchants.set_category("Grocer", "Eating out")
    assert queries.category_counts() == (
        CategoryCount("Eating out", merchants=2, transactions=2),
        CategoryCount("Food", merchants=0, transactions=0),
    )

    merchants.add_alias("cafe", "Cafe")
    after_the_alias = (
        CategoryCount("Eating out", merchants=2, transactions=3),
        CategoryCount("Food", merchants=0, transactions=0),
    )
    assert queries.category_counts() == after_the_alias

    SQLiteTransactionRepository(connection).replace_transactions(transactions)
    assert queries.category_counts() == after_the_alias


def test_merchant_and_category_counts_include_transfers(
    connection: sqlite3.Connection,
) -> None:
    """A transaction in a transfer link still counts for its merchant and category."""
    outgoing, incoming = store(connection, TOP_UP)
    link(connection, outgoing, incoming)
    merchants = SQLiteMerchantRepository(connection)
    merchants.add_merchant("Revolut")
    merchants.add_alias("revolut", "Revolut")
    merchants.add_alias("top up by", "Revolut")
    merchants.add_category("Own accounts")
    merchants.set_category("Revolut", "Own accounts")
    queries = SQLiteReportQueries(connection)

    assert queries.merchant_counts() == (
        MerchantCount("Revolut", "Own accounts", aliases=2, transactions=2),
    )
    assert queries.category_counts() == (
        CategoryCount("Own accounts", merchants=1, transactions=2),
    )


def test_a_new_description_gives_the_transaction_a_new_merchant_key(
    connection: sqlite3.Connection,
) -> None:
    """A reload that changes a description changes the merchant key too."""
    (transaction,) = store(connection, on_one_day("Grocer"))

    SQLiteTransactionRepository(connection).add_export(
        EXPORT, (), (replace(transaction, description="Bakery 4"),)
    )

    assert SQLiteReportQueries(connection).merchant_key_counts() == (
        MerchantKeyCount("bakery", None, 1),
    )


def test_a_database_from_before_the_merchants_gets_the_merchant_keys(
    tmp_path: Path,
) -> None:
    """The script that adds merchants gives each stored transaction its key."""
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        migrate(connection, MIGRATIONS[:11])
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
                ('revolut', '2026-10-01', 'GROCER 12', -1000, 'key-2', 1),
                ('revolut', '2026-10-02', 'Q*Grocer', -1000, 'key-3', 1),
                ('revolut', '2026-10-03', 'Åre Café', -1000, 'key-4', 1)
            """
        )

    with open_database(path) as connection:
        assert SQLiteReportQueries(connection).merchant_key_counts() == (
            MerchantKeyCount("grocer", None, 2),
            MerchantKeyCount("are cafe", None, 1),
        )
        assert SQLiteMerchantRepository(connection).merchant_list() == MerchantList()


QUERIES: dict[str, Callable[[SQLiteReportQueries], object]] = {
    "read the monthly totals": lambda q: q.monthly_totals(),
    "read the category totals": lambda q: q.category_totals(),
    "read the uncategorized totals": lambda q: q.uncategorized_totals(),
    "read the merchant keys": lambda q: q.merchant_key_counts(),
    "read the merchants": lambda q: q.merchant_counts(),
    "read the categories": lambda q: q.category_counts(),
}


@pytest.mark.parametrize(("action", "query"), QUERIES.items(), ids=list(QUERIES))
def test_a_closed_database_raises_storage_error(
    tmp_path: Path, action: str, query: Callable[[SQLiteReportQueries], object]
) -> None:
    """Each query on a closed connection raises StorageError from the sqlite3 error."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        queries = SQLiteReportQueries(connection)

    with pytest.raises(StorageError, match=f"^cannot {action}: ") as excinfo:
        query(queries)

    assert isinstance(excinfo.value.__cause__, sqlite3.ProgrammingError)
