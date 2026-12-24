"""Tests for the ledger and its reports. They use no storage."""

from datetime import date
from decimal import Decimal

import pytest

from penniless.domain import (
    Category,
    Kind,
    Merchant,
    MerchantList,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ledger import (
    CategoryCount,
    CategoryTotals,
    CategoryTrend,
    Ledger,
    MerchantCount,
    MonthlyTotals,
    MonthReport,
    UncategorizedTotal,
    category_counts,
    category_totals,
    entries_newest_first,
    merchant_counts,
    month_report,
    monthly_totals,
    uncategorized_totals,
)

Values = tuple[str, date, str, Decimal]


def make_ledger(
    values: tuple[Values, ...],
    merchant_list: MerchantList | None = None,
    *,
    first_two_are_a_transfer: bool = False,
) -> Ledger:
    """Build a ledger with one transaction for each tuple of values.

    Each tuple has the account, the started-on date, the description and the
    amount. In a transfer, the outgoing transaction comes first.
    """
    transactions = tuple(
        Transaction(*value, f"key-{line}", SourceRow("a" * 64, line))
        for line, value in enumerate(values, start=2)
    )
    pairs = (TransferPair(*transactions[:2]),) if first_two_are_a_transfer else ()
    return Ledger(transactions, pairs, merchant_list or MerchantList())


def test_monthly_totals_sums_income_and_expense_per_account_and_month() -> None:
    """Without categories, positive amounts are income and negative are expense.

    Items come ordered by month, then by account, whatever the insert order.
    """
    values = (
        ("seb", date(2026, 10, 31), "Rent", Decimal("-9000.00")),
        ("revolut", date(2026, 10, 1), "Salary", Decimal("25000.00")),
        ("revolut", date(2026, 10, 2), "Transit", Decimal("-38.00")),
        ("revolut", date(2026, 10, 3), "Coffee", Decimal("-42.50")),
        ("revolut", date(2026, 10, 4), "Refund", Decimal("0.01")),
        ("revolut", date(2026, 9, 30), "Transit", Decimal("-38.00")),
    )

    assert monthly_totals(make_ledger(values)) == (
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


def test_the_kind_is_income_from_zero_up_and_expense_below_zero() -> None:
    """A zero amount is income. It adds nothing to a sum, so no report shows it.

    Only a pair makes a transfer. Its amount does not tell it.
    """
    day = date(2026, 10, 1)
    ledger = make_ledger(
        (
            ("seb-credit", day, "REVOLUT**1111*", Decimal("-5000.00")),
            ("revolut", day, "Top-up by *1111", Decimal("5000.00")),
            ("revolut", day, "Salary", Decimal("25000.00")),
            ("revolut", day, "Free trial", Decimal("0.00")),
            ("revolut", day, "Coffee", Decimal("-0.01")),
        ),
        first_two_are_a_transfer=True,
    )

    assert [entry.kind for entry in ledger.entries] == [
        Kind.TRANSFER,
        Kind.TRANSFER,
        Kind.INCOME,
        Kind.INCOME,
        Kind.EXPENSE,
    ]


def test_entries_newest_first_keep_the_order_of_the_ledger_in_one_date() -> None:
    """The entries go from the newest date to the oldest one."""
    values = (
        ("revolut", date(2026, 10, 1), "Transit", Decimal("-38.00")),
        ("revolut", date(2026, 10, 12), "Pizza Place", Decimal("-237.00")),
        ("seb", date(2026, 9, 30), "Rent", Decimal("-9000.00")),
        ("seb", date(2026, 10, 12), "Coffee", Decimal("-42.50")),
    )

    entries = entries_newest_first(make_ledger(values))

    assert [entry.transaction.description for entry in entries] == [
        "Pizza Place",
        "Coffee",
        "Transit",
        "Rent",
    ]


TOP_UP = (
    ("seb-credit", date(2026, 10, 7), "REVOLUT**1111*", Decimal("-5000.00")),
    ("revolut", date(2026, 10, 7), "Top-up by *1111", Decimal("5000.00")),
)


def test_monthly_totals_give_a_transfer_apart_from_income_and_expense() -> None:
    """The top-up is not income on Revolut and not expense on the card account.

    The transfer total of each account has the amount of its side. A second
    top-up with the same amount and no link stays income.
    """
    values = (
        *TOP_UP,
        ("seb-credit", date(2026, 10, 9), "Pharmacy", Decimal("-67.23")),
        ("revolut", date(2026, 10, 12), "Transit", Decimal("-38.00")),
        ("revolut", date(2026, 10, 8), "Top-up by *1111", Decimal("5000.00")),
    )

    assert monthly_totals(make_ledger(values, first_two_are_a_transfer=True)) == (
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


def test_monthly_totals_without_transactions_are_empty() -> None:
    """Without transactions, there are no monthly totals."""
    assert monthly_totals(make_ledger(())) == ()


def test_category_totals_net_refunds_and_leave_transfers_out() -> None:
    """A refund makes the expense of its category smaller, and is not income.

    The bill is a transfer, so its category has no item. Kiosk has no category
    and Salary has an automatic merchant, so they share the item without a category. It
    comes last in its month, after the categories from the largest expense up.
    """
    values = (
        ("revolut", date(2026, 10, 7), "Card bill", Decimal("-500.00")),
        ("seb-credit", date(2026, 10, 7), "Payment", Decimal("500.00")),
        ("revolut", date(2026, 9, 30), "Tailor", Decimal("-300.00")),
        ("revolut", date(2026, 10, 1), "Tailor", Decimal("100.00")),
        ("revolut", date(2026, 10, 2), "Tailor", Decimal("-120.50")),
        ("seb-credit", date(2026, 10, 3), "Grocer", Decimal("-80.00")),
        ("revolut", date(2026, 10, 31), "Bakery", Decimal("-40.00")),
        ("revolut", date(2026, 10, 5), "Kiosk", Decimal("-900.00")),
        ("revolut", date(2026, 10, 25), "Salary", Decimal("25000.00")),
    )
    merchant_list = MerchantList(
        (
            Category("Bills", Kind.TRANSFER),
            Category("Clothes", Kind.EXPENSE),
            Category("Food", Kind.EXPENSE),
        ),
        (
            Merchant("Bank", frozenset({"card bill", "payment"}), "Bills"),
            Merchant("Tailor", frozenset({"tailor"}), "Clothes"),
            Merchant("Grocer", frozenset({"grocer"}), "Food"),
            Merchant("Bakery", frozenset({"bakery"}), "Food"),
            Merchant("Kiosk", frozenset({"kiosk"})),
        ),
    )

    september, october = date(2026, 9, 1), date(2026, 10, 1)
    totals = category_totals(
        make_ledger(values, merchant_list, first_two_are_a_transfer=True)
    )

    assert totals == (
        CategoryTotals("Clothes", september, Decimal(0), Decimal("-300.00")),
        CategoryTotals("Food", october, Decimal(0), Decimal("-120.00")),
        CategoryTotals("Clothes", october, Decimal(0), Decimal("-20.50")),
        CategoryTotals(None, october, Decimal("25000.00"), Decimal("-900.00")),
    )
    assert totals[3].total == Decimal("24100.00")


def test_uncategorized_totals_list_merchants_by_spend() -> None:
    """The largest spend comes first, so income comes last.

    The two aliases of Kiosk count together, and its refund offsets its expense.
    Grocer has a category, and the card bill is a transfer, so neither is in
    the list. Bakery and Cafe have the same total, so their names give the
    order, whichever of them is automatic. The app does not group the two
    descriptions of the tailor.
    """
    day = date(2026, 10, 7)
    values = (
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
    )
    merchant_list = MerchantList(
        (Category("Food", Kind.EXPENSE),),
        (
            Merchant("Cafe", frozenset({"cafe"})),
            Merchant("Grocer", frozenset({"grocer"}), "Food"),
            Merchant("Kiosk", frozenset({"kiosk", "kiosk north"})),
        ),
    )

    assert uncategorized_totals(
        make_ledger(values, merchant_list, first_two_are_a_transfer=True)
    ) == (
        UncategorizedTotal("Tailor", 1, Decimal("-150.00")),
        UncategorizedTotal("TAILOR 12", 1, Decimal("-150.00")),
        UncategorizedTotal("Kiosk", 3, Decimal("-100.50")),
        UncategorizedTotal("Bakery", 1, Decimal("-40.00")),
        UncategorizedTotal("Cafe", 1, Decimal("-40.00")),
        UncategorizedTotal("Salary", 1, Decimal("25000.00")),
    )


def on_one_day(*descriptions: str) -> tuple[tuple[str, date, str, Decimal], ...]:
    """Give the values of one expense on one account for each description."""
    return tuple(
        ("revolut", date(2026, 10, 1), description, Decimal("-10.00"))
        for description in descriptions
    )


def test_merchant_counts_sum_the_counts_of_the_aliases() -> None:
    """Two aliases of one merchant give one merchant with the sum.

    A merchant without transactions is hidden. An automatic merchant has no
    aliases. The largest count comes first, then the names in order.
    """
    values = on_one_day("GROCER 12", "Grocer", "Grocer Northside", "Cafe", "Zoo")
    merchant_list = MerchantList(
        (Category("Food", Kind.EXPENSE),),
        (
            Merchant(
                "Grocer", frozenset({"grocer", "grocer 12", "grocer northside"}), "Food"
            ),
            Merchant("Cafe", frozenset({"cafe"})),
            Merchant("Bakery", frozenset({"bakery"}), "Food"),
        ),
    )

    assert merchant_counts(make_ledger(values, merchant_list)) == (
        MerchantCount("Grocer", "Food", aliases=3, transactions=3),
        MerchantCount("Cafe", None, aliases=1, transactions=1),
        MerchantCount("Zoo", None, aliases=0, transactions=1),
    )


def test_category_counts_sum_the_counts_of_the_merchants() -> None:
    """Each merchant and each transaction counts one time for its category.

    A category without merchants is in the list with counts of 0. The largest
    count of transactions comes first, then the names in order. Zoo and Kiosk
    have no category, so no category counts them.
    """
    values = on_one_day(
        "GROCER 12", "Grocer", "Grocer Northside", "Bakery", "Kiosk", "Zoo"
    )
    merchant_list = MerchantList(
        (
            Category("Clothes", Kind.EXPENSE),
            Category("Food", Kind.EXPENSE),
            Category("Books", Kind.EXPENSE),
        ),
        (
            Merchant(
                "Grocer", frozenset({"grocer", "grocer 12", "grocer northside"}), "Food"
            ),
            Merchant("Bakery", frozenset({"bakery", "bread"}), "Food"),
            Merchant("Tailor", frozenset({"tailor"}), "Clothes"),
            Merchant("Kiosk", frozenset({"kiosk"})),
        ),
    )

    assert category_counts(make_ledger(values, merchant_list)) == (
        CategoryCount("Food", Kind.EXPENSE, merchants=2, transactions=4),
        CategoryCount("Books", Kind.EXPENSE, merchants=0, transactions=0),
        CategoryCount("Clothes", Kind.EXPENSE, merchants=1, transactions=0),
    )


def test_merchant_and_category_counts_include_transfers() -> None:
    """A transaction in a transfer still counts for its merchant and category."""
    revolut = Merchant(
        "Revolut", frozenset({"REVOLUT**1111*", "Top-up by *1111"}), "Own accounts"
    )
    ledger = make_ledger(
        TOP_UP,
        MerchantList((Category("Own accounts", Kind.TRANSFER),), (revolut,)),
        first_two_are_a_transfer=True,
    )

    assert merchant_counts(ledger) == (
        MerchantCount("Revolut", "Own accounts", aliases=2, transactions=2),
    )
    assert category_counts(ledger) == (
        CategoryCount("Own accounts", Kind.TRANSFER, merchants=1, transactions=2),
    )


def test_uncategorized_totals_order_equal_totals_by_name_without_the_case() -> None:
    """The order is the same for stored and automatic merchants."""
    values = on_one_day("Zoo", "bakery 1", "CAFE", "Öst", "Arcade")
    merchant_list = MerchantList(
        merchants=(Merchant("bakery", frozenset({"Bakery 1"})),)
    )

    totals = uncategorized_totals(make_ledger(values, merchant_list))

    assert [item.merchant for item in totals] == [
        "Arcade",
        "bakery",
        "CAFE",
        "Zoo",
        "Öst",
    ]


DAY = date(2026, 10, 1)


@pytest.mark.parametrize("category_kind", [None, *Kind])
@pytest.mark.parametrize("in_transfer", [True, False])
@pytest.mark.parametrize("amount", ["-10.00", "0.00", "10.00"])
def test_the_kind_comes_from_the_pair_then_the_category_then_the_sign(
    amount: str, in_transfer: bool, category_kind: Kind | None
) -> None:
    """The first rule that applies wins. The kind of a category ignores the sign."""
    merchant_list = MerchantList()
    if category_kind is not None:
        merchant_list = MerchantList(
            (Category("Label", category_kind),),
            (Merchant("Shop", frozenset({"shop"}), "Label"),),
        )
    shop = ("revolut", DAY, "Shop", Decimal(amount))
    other = ("seb-credit", DAY, "Other side", -Decimal(amount))

    ledger = make_ledger(
        (shop, other), merchant_list, first_two_are_a_transfer=in_transfer
    )

    sign_kind = Kind.EXPENSE if amount == "-10.00" else Kind.INCOME
    expected = Kind.TRANSFER if in_transfer else category_kind or sign_kind
    assert ledger.entries[0].kind is expected


def test_the_kind_of_a_category_moves_its_transactions_in_the_reports() -> None:
    """A refund lowers the expense, and a top-up without its pair is no income.

    The refund of November is larger than the purchases of November, so the
    expense of that month is more than zero. A merchant without a category
    keeps the sign rule.
    """
    november = date(2026, 11, 1)
    values = (
        ("revolut", DAY, "Tailor", Decimal("-800.00")),
        ("revolut", DAY, "Tailor", Decimal("300.00")),
        ("revolut", november, "Tailor", Decimal("50.00")),
        ("revolut", DAY, "Employer", Decimal("25000.00")),
        ("revolut", DAY, "Top-up by *1111", Decimal("5000.00")),
        ("revolut", DAY, "Kiosk", Decimal("20.00")),
    )
    merchant_list = MerchantList(
        (
            Category("Clothes", Kind.EXPENSE),
            Category("Own accounts", Kind.TRANSFER),
            Category("Salary", Kind.INCOME),
        ),
        (
            Merchant("Tailor", frozenset({"tailor"}), "Clothes"),
            Merchant("Bank", frozenset({"Top-up by *1111"}), "Own accounts"),
            Merchant("Employer", frozenset({"employer"}), "Salary"),
            Merchant("Kiosk", frozenset({"kiosk"})),
        ),
    )
    ledger = make_ledger(values, merchant_list)

    assert monthly_totals(ledger) == (
        MonthlyTotals(
            "revolut",
            DAY,
            income=Decimal("25020.00"),
            expense=Decimal("-500.00"),
            transfer=Decimal("5000.00"),
        ),
        MonthlyTotals(
            "revolut",
            november,
            income=Decimal(0),
            expense=Decimal("50.00"),
            transfer=Decimal(0),
        ),
    )
    assert category_totals(ledger) == (
        CategoryTotals("Clothes", DAY, Decimal(0), Decimal("-500.00")),
        CategoryTotals("Salary", DAY, Decimal("25000.00"), Decimal(0)),
        CategoryTotals(None, DAY, Decimal("20.00"), Decimal(0)),
        CategoryTotals("Clothes", november, Decimal(0), Decimal("50.00")),
    )


def test_the_monthly_totals_add_up_to_the_sum_of_all_transactions() -> None:
    """Each transaction counts one time, also one of a transfer."""
    values = (
        *TOP_UP,
        ("revolut", date(2026, 9, 30), "Salary", Decimal("25000.00")),
        ("revolut", date(2026, 10, 1), "Coffee", Decimal("-42.50")),
        ("seb-credit", date(2026, 10, 2), "Refund", Decimal("0.01")),
    )

    totals = monthly_totals(make_ledger(values, first_two_are_a_transfer=True))

    assert sum(t.income + t.expense + t.transfer for t in totals) == sum(
        amount for *_, amount in values
    )


AUGUST, SEPTEMBER, OCTOBER, NOVEMBER = (date(2026, month, 1) for month in range(8, 12))
MONTH_VALUES = (
    *TOP_UP,
    ("revolut", date(2026, 8, 31), "Grocer", Decimal("-80.00")),
    ("revolut", date(2026, 10, 1), "Grocer", Decimal("-120.00")),
    ("seb-credit", date(2026, 10, 31), "Tailor", Decimal("30.50")),
    ("seb-credit", date(2026, 10, 12), "Kiosk", Decimal("-9.75")),
    ("revolut", date(2026, 10, 25), "Employer", Decimal("25000.00")),
    ("revolut", date(2026, 10, 26), "Unknown refund", Decimal("5.00")),
)
MONTH_LIST = MerchantList(
    (
        Category("Salary", Kind.INCOME),
        Category("food", Kind.EXPENSE),
        Category("Travel", Kind.EXPENSE),
        Category("Own accounts", Kind.TRANSFER),
        Category("Clothes", Kind.EXPENSE),
    ),
    (
        Merchant("Grocer", frozenset({"grocer"}), "food"),
        Merchant("Tailor", frozenset({"tailor"}), "Clothes"),
        Merchant("Employer", frozenset({"employer"}), "Salary"),
    ),
)


def test_month_report_has_the_month_and_the_trends_of_all_months() -> None:
    """Income and transfers are in the entries, but not in the expense.

    The refund of the tailor makes the expense smaller. September has no
    transaction, and the current month is after the last one. Travel has no
    transaction, but it keeps its place. The categories are in the order of
    their names without regard to case.
    """
    ledger = make_ledger(MONTH_VALUES, MONTH_LIST, first_two_are_a_transfer=True)

    report = month_report(ledger, OCTOBER, NOVEMBER)

    zero = Decimal(0)
    entries = {entry.transaction.description: entry for entry in ledger.entries}
    assert report == MonthReport(
        month=OCTOBER,
        expense=Decimal("-99.25"),
        entries=tuple(
            entries[description]
            for description in (
                *("Tailor", "Unknown refund", "Employer", "Kiosk"),
                *("REVOLUT**1111*", "Top-up by *1111"),
                # The last Grocer in the values is the one of October.
                "Grocer",
            )
        ),
        months=(AUGUST, SEPTEMBER, OCTOBER, NOVEMBER),
        trends=(
            CategoryTrend("Clothes", (zero, zero, Decimal("30.50"), zero)),
            CategoryTrend("food", (Decimal("-80.00"), zero, Decimal("-120.00"), zero)),
            CategoryTrend("Travel", (zero, zero, zero, zero)),
            CategoryTrend(None, (zero, zero, Decimal("-9.75"), zero)),
        ),
    )


@pytest.mark.parametrize(
    "month", [AUGUST, SEPTEMBER, NOVEMBER, date(1, 1, 1), date(9999, 12, 1)]
)
def test_the_selected_month_changes_only_the_expense_and_the_entries(
    month: date,
) -> None:
    """A month before the first transaction or after the last one adds no month.

    The trends of a month add up to the expense of that month.
    """
    ledger = make_ledger(MONTH_VALUES, MONTH_LIST, first_two_are_a_transfer=True)
    october = month_report(ledger, OCTOBER, NOVEMBER)

    report = month_report(ledger, month, NOVEMBER)

    assert (report.months, report.trends) == (october.months, october.trends)
    expenses = {
        month: sum(trend.expenses[position] for trend in report.trends)
        for position, month in enumerate(report.months)
    }
    assert report.expense == expenses.get(month, 0)
    assert [entry.transaction.amount for entry in report.entries] == (
        [Decimal("-80.00")] if month == AUGUST else []
    )


@pytest.mark.parametrize(
    ("days", "current_month", "months"),
    [
        pytest.param(
            [date(2025, 11, 30), date(2026, 2, 1)],
            date(2025, 12, 1),
            [date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 1)],
            id="last-transaction-after-the-current-month",
        ),
        pytest.param([date(2026, 10, 31)], OCTOBER, [OCTOBER], id="one-month"),
        pytest.param(
            [date(9999, 11, 30), date(9999, 12, 31)],
            OCTOBER,
            [date(9999, 11, 1), date(9999, 12, 1)],
            id="last-month-of-the-calendar",
        ),
        pytest.param([], OCTOBER, [], id="no-transactions"),
    ],
)
def test_the_months_go_from_the_first_transaction_without_gaps(
    days: list[date], current_month: date, months: list[date]
) -> None:
    """The last month is the later of the current one and the last transaction."""
    ledger = make_ledger(
        tuple(("revolut", day, "Kiosk", Decimal("-1.00")) for day in days)
    )

    report = month_report(ledger, current_month, current_month)

    assert list(report.months) == months
    assert [len(trend.expenses) for trend in report.trends] == [len(months)]
