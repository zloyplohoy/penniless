"""The ledger: the kind, the merchant and the category of each transaction.

The reports are pure functions of the ledger. They use no storage, so each
type of storage gives the same reports.
"""

from calendar import monthrange
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from penniless.domain import (
    Kind,
    Merchant,
    MerchantList,
    Transaction,
    TransferPair,
)

_ZERO = Decimal("0.00")


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    """One transaction with the facts that other data gives it.

    Attributes:
        transaction: The transaction.
        kind: Transfer if a transfer pair names the transaction. Else the kind
            of its category. Without a category, income if the amount is zero
            or more, and expense if it is less.
        merchant: The merchant that the description belongs to. It can be an
            automatic merchant.
    """

    transaction: Transaction
    kind: Kind
    merchant: Merchant

    @property
    def category(self) -> str | None:
        """The category of the merchant, or None if it has no category."""
        return self.merchant.category


class Ledger:
    """All transactions with their kind, merchant and category.

    This is the one place with the rules for them. No transaction stores
    these facts, because transfer pairs and the merchant list can change.
    Thus a change applies to old and new transactions.

    Attributes:
        entries: One entry for each transaction, in the order of the
            transactions.
        merchant_list: The categories and the merchants of the owner.
    """

    def __init__(
        self,
        transactions: Iterable[Transaction],
        pairs: Iterable[TransferPair],
        merchant_list: MerchantList,
    ) -> None:
        """Find the kind and the merchant of each transaction.

        Args:
            transactions: All transactions.
            pairs: All transfer pairs in these transactions.
            merchant_list: The categories and the merchants of the owner.
        """
        in_transfer = {
            side.identity for pair in pairs for side in (pair.outgoing, pair.incoming)
        }
        transactions = tuple(transactions)
        merchants = merchant_list.merchants_of(t.description for t in transactions)
        kinds = {category.name: category.kind for category in merchant_list.categories}
        self.merchant_list = merchant_list
        entries: list[LedgerEntry] = []
        for transaction, merchant in zip(transactions, merchants, strict=True):
            category = merchant.category
            kind = _kind(
                transaction,
                in_transfer=transaction.identity in in_transfer,
                category_kind=None if category is None else kinds[category],
            )
            entries.append(LedgerEntry(transaction, kind, merchant))
        self.entries = tuple(entries)


def _kind(
    transaction: Transaction, *, in_transfer: bool, category_kind: Kind | None
) -> Kind:
    if in_transfer:
        return Kind.TRANSFER
    if category_kind is not None:
        return category_kind
    return Kind.INCOME if transaction.amount >= 0 else Kind.EXPENSE


@dataclass(frozen=True, slots=True)
class MerchantCount:
    """The category of one merchant, and its number of aliases and transactions.

    Attributes:
        merchant: The name of the merchant.
        category: The name of the category of the merchant, or None if it has
            no category.
        aliases: The number of aliases of the merchant. An automatic merchant
            has none.
        transactions: The number of transactions of the merchant. Transfers
            are counted too.
    """

    merchant: str
    category: str | None
    aliases: int
    transactions: int


@dataclass(frozen=True, slots=True)
class CategoryCount:
    """The number of merchants and transactions of one category.

    Attributes:
        category: The name of the category.
        kind: The kind of the category.
        merchants: The number of merchants with this category.
        transactions: The number of transactions whose merchant has
            this category. Transfers are counted too.
    """

    category: str
    kind: Kind
    merchants: int
    transactions: int


@dataclass(frozen=True, slots=True)
class MonthlyTotals:
    """The income, the expense and the transfers of one account in one month.

    Attributes:
        account: The account.
        month: The first day of the month. The month of a transaction is the
            month of its started-on date.
        income: The sum of the amounts of the income transactions.
        expense: The sum of the amounts of the expense transactions. It is
            more than 0 if the refunds of the month are larger than the
            purchases.
        transfer: The sum of the amounts of the transfer transactions. A
            transfer out of the account makes it smaller, and a transfer in to
            the account makes it larger.
    """

    account: str
    month: date
    income: Decimal
    expense: Decimal
    transfer: Decimal


@dataclass(frozen=True, slots=True)
class CategoryTotals:
    """The income and the expense of one category in one month, without transfers.

    Attributes:
        category: The name of the category, or None for the transactions
            without a category.
        month: The first day of the month. The month of a transaction is the
            month of its started-on date.
        income: The sum of the amounts of the income transactions. It is 0 for
            an expense category, also if the category has refunds.
        expense: The sum of the amounts of the expense transactions. It is 0
            for an income category.
    """

    category: str | None
    month: date
    income: Decimal
    expense: Decimal

    @property
    def total(self) -> Decimal:
        """The sum of the income and the expense."""
        return self.income + self.expense


@dataclass(frozen=True, slots=True)
class UncategorizedTotal:
    """The total of one merchant without a category.

    Attributes:
        merchant: The name of the merchant.
        transactions: The number of transactions, without transfers.
        total: The sum of their amounts. A refund offsets an expense.
    """

    merchant: str
    transactions: int
    total: Decimal


@dataclass(frozen=True, slots=True)
class CategoryTrend:
    """The expense of one category on each day of a report.

    Attributes:
        category: The name of the category, or None for the transactions
            without a category.
        expenses: The sum of the amounts of the expense transactions of each
            day, in the order of the days of the report. A sum is more than 0
            if the refunds of the day are larger than the purchases.
    """

    category: str | None
    expenses: tuple[Decimal, ...]


@dataclass(frozen=True, slots=True)
class MonthReport:
    """One month in detail, with the expense of each category on each day.

    Attributes:
        month: The first day of the month that the owner selected.
        expense: The sum of the amounts of the expense transactions of the
            month, in all accounts.
        entries: The entries of the month of each kind, from new to old.
        months: The first day of each month that the owner can select, without
            gaps. The selected month can be outside them.
        days: The days of the month that the trends have, from the first day
            on, without gaps. Days that did not come yet are not there.
        trends: One item for each category of the kind expense, also for one
            without transactions, in the order of their names. The item
            without a category is always there, and is the last one. Thus the
            place of a category does not depend on the selected month.
    """

    month: date
    expense: Decimal
    entries: tuple[LedgerEntry, ...]
    months: tuple[date, ...]
    days: tuple[date, ...]
    trends: tuple[CategoryTrend, ...]


def entries_newest_first(ledger: Ledger) -> tuple[LedgerEntry, ...]:
    """Order the entries for a list that the owner reads.

    Args:
        ledger: The ledger.

    Returns:
        All entries, ordered by the started-on date from new to old. Entries
        of the same date keep the order of the ledger.
    """
    # With reverse=True, sorted keeps the order of entries with equal dates.
    return tuple(
        sorted(
            ledger.entries, key=lambda entry: entry.transaction.started_on, reverse=True
        )
    )


def month_report(ledger: Ledger, month: date, today: date) -> MonthReport:
    """Report one month, and the trend of each expense category in it.

    Args:
        ledger: The ledger.
        month: The first day of the month to report. It can be any month.
        today: The date of today.

    Returns:
        The report. Its months go from the first transaction to the current
        month, or to the last transaction if that is later. Without
        transactions, it has no months. Its days go to the end of the month,
        but in the current month only to today, or to the last transaction if
        that is later.
    """
    entries = [
        entry for entry in entries_newest_first(ledger) if _month(entry) == month
    ]
    days = _days(entries, month, today)
    expenses: defaultdict[tuple[str | None, date], Decimal] = defaultdict(lambda: _ZERO)
    for entry in entries:
        if entry.kind is Kind.EXPENSE:
            transaction = entry.transaction
            expenses[entry.category, transaction.started_on] += transaction.amount
    categories = sorted(
        (
            category.name
            for category in ledger.merchant_list.categories
            if category.kind is Kind.EXPENSE
        ),
        key=str.casefold,
    )
    return MonthReport(
        month=month,
        expense=_total(entries, Kind.EXPENSE),
        entries=tuple(entries),
        months=_months(ledger, today.replace(day=1)),
        days=days,
        trends=tuple(
            CategoryTrend(category, tuple(expenses[category, day] for day in days))
            for category in (*categories, None)
        ),
    )


def monthly_totals(ledger: Ledger) -> tuple[MonthlyTotals, ...]:
    """Sum the income, the expense and the transfers of each account and month.

    Args:
        ledger: The ledger.

    Returns:
        One item for each account and month that has a transaction, ordered by
        month, then by account.
    """
    groups: defaultdict[tuple[date, str], list[LedgerEntry]] = defaultdict(list)
    for entry in ledger.entries:
        groups[_month(entry), entry.transaction.account].append(entry)
    return tuple(
        MonthlyTotals(
            account=account,
            month=month,
            income=_total(entries, Kind.INCOME),
            expense=_total(entries, Kind.EXPENSE),
            transfer=_total(entries, Kind.TRANSFER),
        )
        for (month, account), entries in sorted(
            groups.items(), key=lambda group: group[0]
        )
    )


def category_totals(ledger: Ledger) -> tuple[CategoryTotals, ...]:
    """Sum the income and the expense of each category and month.

    Args:
        ledger: The ledger.

    Returns:
        One item for each category and month that has a transaction that is
        not a transfer, ordered by month, then by the total from the largest
        expense up, then by the category. The item without a category is the
        last one of its month.
    """
    groups: defaultdict[tuple[date, str | None], list[LedgerEntry]] = defaultdict(list)
    for entry in ledger.entries:
        if entry.kind is not Kind.TRANSFER:
            groups[_month(entry), entry.category].append(entry)
    totals = [
        CategoryTotals(
            category=category,
            month=month,
            income=_total(entries, Kind.INCOME),
            expense=_total(entries, Kind.EXPENSE),
        )
        for (month, category), entries in groups.items()
    ]
    return tuple(
        sorted(
            totals,
            key=lambda item: (
                item.month,
                item.category is None,
                item.total,
                item.category or "",
            ),
        )
    )


def uncategorized_totals(ledger: Ledger) -> tuple[UncategorizedTotal, ...]:
    """Sum what the owner can still give a category.

    Args:
        ledger: The ledger.

    Returns:
        One item for each merchant without a category that has a transaction
        that is not a transfer, also for an automatic merchant. They are
        ordered by the total from the largest spend up, then by the name
        without regard to case.
    """
    groups: defaultdict[str, list[Decimal]] = defaultdict(list)
    for entry in ledger.entries:
        if entry.kind is not Kind.TRANSFER and entry.category is None:
            groups[entry.merchant.name].append(entry.transaction.amount)
    totals = [
        UncategorizedTotal(merchant, len(amounts), sum(amounts, start=_ZERO))
        for merchant, amounts in groups.items()
    ]
    return tuple(
        sorted(totals, key=lambda item: (item.total, item.merchant.casefold()))
    )


def merchant_counts(ledger: Ledger) -> tuple[MerchantCount, ...]:
    """Count the aliases and the transactions of each merchant.

    Args:
        ledger: The ledger.

    Returns:
        One item for each merchant that has a transaction, also for an
        automatic merchant, sorted by the count of transactions from high to
        low, then by the name.
    """
    counts = Counter(entry.merchant for entry in ledger.entries)
    items = [
        MerchantCount(
            merchant=merchant.name,
            category=merchant.category,
            aliases=len(merchant.aliases),
            transactions=count,
        )
        for merchant, count in counts.items()
    ]
    items.sort(key=lambda item: (-item.transactions, item.merchant))
    return tuple(items)


def category_counts(ledger: Ledger) -> tuple[CategoryCount, ...]:
    """Count the merchants and the transactions of each category.

    Args:
        ledger: The ledger.

    Returns:
        One item for each category, also for a category without merchants,
        sorted by the count of transactions from high to low, then by the
        name.
    """
    transactions = Counter(entry.category for entry in ledger.entries)
    merchants = Counter(
        merchant.category for merchant in ledger.merchant_list.merchants
    )
    items = [
        CategoryCount(
            category=category.name,
            kind=category.kind,
            merchants=merchants[category.name],
            transactions=transactions[category.name],
        )
        for category in ledger.merchant_list.categories
    ]
    items.sort(key=lambda item: (-item.transactions, item.category))
    return tuple(items)


def _month(entry: LedgerEntry) -> date:
    return entry.transaction.started_on.replace(day=1)


def _months(ledger: Ledger, current_month: date) -> tuple[date, ...]:
    with_transactions = {_month(entry) for entry in ledger.entries}
    if not with_transactions:
        return ()
    first, last = min(with_transactions), max(*with_transactions, current_month)
    # Count in months, because no date is after the last month of the calendar.
    return tuple(
        date(number // 12, number % 12 + 1, 1)
        for number in range(_month_number(first), _month_number(last) + 1)
    )


def _days(entries: list[LedgerEntry], month: date, today: date) -> tuple[date, ...]:
    length = monthrange(month.year, month.month)[1]
    current_month = today.replace(day=1)
    if month < current_month:
        last = length
    else:
        last = max(
            0,
            today.day if month == current_month else 0,
            *(entry.transaction.started_on.day for entry in entries),
        )
    return tuple(month.replace(day=day) for day in range(1, last + 1))


def _month_number(month: date) -> int:
    return month.year * 12 + month.month - 1


def _total(entries: list[LedgerEntry], kind: Kind) -> Decimal:
    return sum(
        (entry.transaction.amount for entry in entries if entry.kind is kind),
        start=_ZERO,
    )
