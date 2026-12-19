"""The ledger: the kind, the merchant and the category of each transaction.

The reports are pure functions of the ledger. They use no storage, so each
type of storage gives the same reports.
"""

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
    merchant_key,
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
        merchant_key: The merchant key of the description.
        merchant: The merchant that has the key as an alias, or None.
    """

    transaction: Transaction
    kind: Kind
    merchant_key: str
    merchant: Merchant | None

    @property
    def category(self) -> str | None:
        """The category of the merchant, or None without a merchant or a category."""
        return None if self.merchant is None else self.merchant.category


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
        merchants = {
            alias: merchant
            for merchant in merchant_list.merchants
            for alias in merchant.aliases
        }
        kinds = {category.name: category.kind for category in merchant_list.categories}
        self.merchant_list = merchant_list
        entries: list[LedgerEntry] = []
        for transaction in transactions:
            key = merchant_key(transaction.description)
            merchant = merchants.get(key)
            category = None if merchant is None else merchant.category
            kind = _kind(
                transaction,
                in_transfer=transaction.identity in in_transfer,
                category_kind=None if category is None else kinds[category],
            )
            entries.append(LedgerEntry(transaction, kind, key, merchant))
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
class MerchantKeyCount:
    """The number of transactions of one merchant key.

    Attributes:
        merchant_key: The merchant key of the descriptions.
        merchant: The name of the merchant that has the key as an alias, or
            None if no merchant has it.
        transactions: The number of transactions with this merchant
            key. Transfers are counted too.
    """

    merchant_key: str
    merchant: str | None
    transactions: int


@dataclass(frozen=True, slots=True)
class MerchantCount:
    """The category of one merchant, and its number of aliases and transactions.

    Attributes:
        merchant: The name of the merchant.
        category: The name of the category of the merchant, or None if it has
            no category.
        aliases: The number of aliases of the merchant.
        transactions: The number of transactions whose merchant key is
            an alias of the merchant. Transfers are counted too.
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
    """The total of one merchant without a category, or of one unassigned key.

    Attributes:
        merchant: The name of the merchant, or None for a merchant key that no
            merchant has.
        merchant_key: The merchant key that no merchant has, or None for a
            merchant.
        transactions: The number of transactions, without transfers.
        total: The sum of their amounts. A refund offsets an expense.
    """

    merchant: str | None
    merchant_key: str | None
    transactions: int
    total: Decimal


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
        One item for each merchant without a category, and one for each
        merchant key without a merchant, that has a transaction that is not a
        transfer. They are ordered by the total from the largest spend up,
        then by the merchant or the merchant key. This order ignores the case
        of the letters a to z. A merchant key comes before a merchant with
        the same text.
    """
    groups: defaultdict[tuple[str | None, str | None], list[Decimal]] = defaultdict(
        list
    )
    for entry in ledger.entries:
        if entry.kind is not Kind.TRANSFER and entry.category is None:
            group = (
                (None, entry.merchant_key)
                if entry.merchant is None
                else (entry.merchant.name, None)
            )
            groups[group].append(entry.transaction.amount)
    totals = [
        UncategorizedTotal(
            merchant=merchant,
            merchant_key=key,
            transactions=len(amounts),
            total=sum(amounts, start=_ZERO),
        )
        for (merchant, key), amounts in groups.items()
    ]

    def order(item: UncategorizedTotal) -> tuple[Decimal, bytes, str]:
        name = item.merchant or item.merchant_key or ""
        # lower() of bytes changes only the letters A to Z.
        return item.total, name.encode().lower(), item.merchant or ""

    return tuple(sorted(totals, key=order))


def merchant_key_counts(ledger: Ledger) -> tuple[MerchantKeyCount, ...]:
    """Count the transactions of each merchant key, and give its merchant.

    Args:
        ledger: The ledger.

    Returns:
        One item for each merchant key that a transaction has, sorted by the
        count from high to low, then by the merchant key.
    """
    counts = Counter((entry.merchant_key, entry.merchant) for entry in ledger.entries)
    items = [
        MerchantKeyCount(
            merchant_key=key,
            merchant=None if merchant is None else merchant.name,
            transactions=count,
        )
        for (key, merchant), count in counts.items()
    ]
    return tuple(
        sorted(items, key=lambda item: (-item.transactions, item.merchant_key))
    )


def merchant_counts(ledger: Ledger) -> tuple[MerchantCount, ...]:
    """Count the aliases and the transactions of each merchant.

    Args:
        ledger: The ledger.

    Returns:
        One item for each merchant, also for a merchant without transactions,
        sorted by the count of transactions from high to low, then by the
        name.
    """
    counts = Counter(entry.merchant for entry in ledger.entries)
    items = [
        MerchantCount(
            merchant=merchant.name,
            category=merchant.category,
            aliases=len(merchant.aliases),
            transactions=counts[merchant],
        )
        for merchant in ledger.merchant_list.merchants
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


def _total(entries: list[LedgerEntry], kind: Kind) -> Decimal:
    return sum(
        (entry.transaction.amount for entry in entries if entry.kind is kind),
        start=_ZERO,
    )
