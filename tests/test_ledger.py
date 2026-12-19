"""Tests for the ledger and its reports. They use no storage."""

from datetime import date
from decimal import Decimal

from penniless.domain import (
    Merchant,
    MerchantList,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ledger import (
    CategoryCount,
    CategoryTotals,
    Kind,
    Ledger,
    MerchantCount,
    MerchantKeyCount,
    MonthlyTotals,
    UncategorizedTotal,
    category_counts,
    category_totals,
    merchant_counts,
    merchant_key_counts,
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
    """Positive amounts sum to income, negative amounts to expense.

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
    """A refund offsets the expenses of its category in the month of the refund.

    The bill is a transfer, so its category has no item. Kiosk has no category
    and Salary has no merchant, so they share the item without a category. It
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
        frozenset({"Bills", "Clothes", "Food"}),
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
        CategoryTotals("Clothes", october, Decimal("100.00"), Decimal("-120.50")),
        CategoryTotals(None, october, Decimal("25000.00"), Decimal("-900.00")),
    )
    assert totals[2].total == Decimal("-20.50")


def test_uncategorized_totals_list_merchants_and_unassigned_keys_by_spend() -> None:
    """The largest spend comes first, so income comes last.

    The two keys of Kiosk count together, and its refund offsets its expense.
    Grocer has a category, and the card bill is a transfer, so neither is in
    the list. Bakery and Cafe have the same total, so their names give the
    order, whichever of them is a merchant.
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
        frozenset({"Food"}),
        (
            Merchant("Cafe", frozenset({"cafe"})),
            Merchant("Grocer", frozenset({"grocer"}), "Food"),
            Merchant("Kiosk", frozenset({"kiosk", "kiosk north"})),
        ),
    )

    assert uncategorized_totals(
        make_ledger(values, merchant_list, first_two_are_a_transfer=True)
    ) == (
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


def test_merchant_key_counts_count_the_transactions_of_each_key() -> None:
    """Spellings of one key count together, the largest count first.

    Keys with the same count are sorted by the key. A key gives the merchant
    that has it as an alias, or None.
    """
    values = on_one_day(
        "Cafe", "Zoo", "BAKERY 12", "CAFÉ", "Arcade 5", "Bakery", "arcade"
    )
    merchant_list = MerchantList(merchants=(Merchant("Bakery", frozenset({"bakery"})),))

    assert merchant_key_counts(make_ledger(values, merchant_list)) == (
        MerchantKeyCount("arcade", None, 2),
        MerchantKeyCount("bakery", "Bakery", 2),
        MerchantKeyCount("cafe", None, 2),
        MerchantKeyCount("zoo", None, 1),
    )


def test_merchant_counts_sum_the_counts_of_the_aliases() -> None:
    """Two keys aliased to one merchant give one merchant with the sum.

    A merchant without transactions is in the list with a count of 0. The
    largest count comes first, then the names in order.
    """
    values = on_one_day("GROCER 12", "Grocer", "Grocer Northside", "Cafe", "Zoo")
    merchant_list = MerchantList(
        frozenset({"Food"}),
        (
            Merchant("Grocer", frozenset({"grocer", "grocer northside"}), "Food"),
            Merchant("Cafe", frozenset({"cafe"})),
            Merchant("Bakery", frozenset({"bakery"}), "Food"),
            Merchant("Arcade"),
        ),
    )

    assert merchant_counts(make_ledger(values, merchant_list)) == (
        MerchantCount("Grocer", "Food", aliases=2, transactions=3),
        MerchantCount("Cafe", None, aliases=1, transactions=1),
        MerchantCount("Arcade", None, aliases=0, transactions=0),
        MerchantCount("Bakery", "Food", aliases=1, transactions=0),
    )


def test_category_counts_sum_the_counts_of_the_merchants() -> None:
    """Each merchant and each transaction counts one time for its category.

    A category without merchants is in the list with counts of 0. The largest
    count of transactions comes first, then the names in order. Zoo has no
    merchant, and Kiosk has no category, so no category counts them.
    """
    values = on_one_day(
        "GROCER 12", "Grocer", "Grocer Northside", "Bakery", "Kiosk", "Zoo"
    )
    merchant_list = MerchantList(
        frozenset({"Clothes", "Food", "Books"}),
        (
            Merchant("Grocer", frozenset({"grocer", "grocer northside"}), "Food"),
            Merchant("Bakery", frozenset({"bakery", "bread"}), "Food"),
            Merchant("Tailor", frozenset({"tailor"}), "Clothes"),
            Merchant("Kiosk", frozenset({"kiosk"})),
        ),
    )

    assert category_counts(make_ledger(values, merchant_list)) == (
        CategoryCount("Food", merchants=2, transactions=4),
        CategoryCount("Books", merchants=0, transactions=0),
        CategoryCount("Clothes", merchants=1, transactions=0),
    )


def test_merchant_and_category_counts_include_transfers() -> None:
    """A transaction in a transfer still counts for its merchant and category."""
    revolut = Merchant("Revolut", frozenset({"revolut", "top up by"}), "Own accounts")
    ledger = make_ledger(
        TOP_UP,
        MerchantList(frozenset({"Own accounts"}), (revolut,)),
        first_two_are_a_transfer=True,
    )

    assert merchant_counts(ledger) == (
        MerchantCount("Revolut", "Own accounts", aliases=2, transactions=2),
    )
    assert category_counts(ledger) == (
        CategoryCount("Own accounts", merchants=1, transactions=2),
    )


def test_uncategorized_totals_order_equal_totals_by_name_without_the_case() -> None:
    """Only the letters a to z lose their case, so "Ö" comes after "z".

    A merchant key comes before a merchant with the same text.
    """
    values = on_one_day("Zoo", "Other bakery", "Cafe", "Cafe North", "Ost", "Arcade")
    merchants = {"bakery": "other bakery", "CAFE": "cafe north", "Öst": "ost"}
    merchant_list = MerchantList(
        merchants=tuple(
            Merchant(name, frozenset({alias})) for name, alias in merchants.items()
        )
    )

    totals = uncategorized_totals(make_ledger(values, merchant_list))

    assert [(item.merchant, item.merchant_key) for item in totals] == [
        (None, "arcade"),
        ("bakery", None),
        (None, "cafe"),
        ("CAFE", None),
        (None, "zoo"),
        ("Öst", None),
    ]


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
