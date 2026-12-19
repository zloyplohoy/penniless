"""Core types. Transactions use one money convention."""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise

AMOUNT_LIMIT = Decimal("1E+16")
"""The absolute value of an amount must be less than this limit."""

AMOUNT_QUANTUM = Decimal("0.01")
"""The smallest step of an amount. Each amount is a multiple of this step."""

_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class Transaction:
    """One movement of money on one account.

    Attributes:
        account: The account that the transaction belongs to.
        started_on: The date the transaction was made. It is not the date the
            bank posted it.
        description: The text that the source gives for the counterparty or
            purpose.
        amount: The change to the account balance, in SEK. A negative amount is
            money out. The amount includes fees. After construction, the
            amount always has the same exponent as AMOUNT_QUANTUM.
        identity_key: Text that the export reader makes from the row fields
            that stay the same across exports of its source. Two transactions
            with the same account and the same identity key are the same
            transaction. The core does not take the key apart. It only
            compares keys as whole text.
        source_row: The row of an ingested export that gave the transaction.
            Two transactions with the same values in all other fields are
            equal, also if they came from different rows or exports.
    """

    account: str
    started_on: date
    description: str
    amount: Decimal
    identity_key: str
    source_row: SourceRow = field(compare=False)

    def __post_init__(self) -> None:
        """Check the fields. Reject a value that is not valid.

        Set the amount to the same value with the exponent of AMOUNT_QUANTUM.

        Raises:
            ValueError: If the account or the identity key is blank, the
                amount is not finite, the absolute value of the amount is not
                less than AMOUNT_LIMIT, or the amount is not a multiple of
                AMOUNT_QUANTUM.
            TypeError: If started_on is not a date.
        """
        if self.account.strip() == "":
            raise ValueError(f"account must not be blank, got {self.account!r}")

        if self.identity_key.strip() == "":
            raise ValueError(
                f"identity_key must not be blank, got {self.identity_key!r}"
            )

        if not self.amount.is_finite():
            raise ValueError(f"amount must be finite, got {self.amount!r}")

        if not abs(self.amount) < AMOUNT_LIMIT:
            raise ValueError(
                f"amount must be less than {AMOUNT_LIMIT} in absolute value,"
                f" got {self.amount!r}"
            )

        quantized_amount = self.amount.quantize(AMOUNT_QUANTUM)
        if quantized_amount != self.amount:
            raise ValueError(
                f"amount must be a multiple of {AMOUNT_QUANTUM}, got {self.amount!r}"
            )
        object.__setattr__(self, "amount", quantized_amount)

        if type(self.started_on) is not date:
            raise TypeError(
                f"started_on must be a date, got {type(self.started_on).__name__}"
            )

    @property
    def identity(self) -> tuple[str, str]:
        """The account and the identity key, which tell transactions apart."""
        return self.account, self.identity_key


@dataclass(frozen=True, slots=True)
class TransferPair:
    """Two transactions that move the same money between two own accounts.

    Attributes:
        outgoing: The transaction that takes the money out of one account.
            Its amount is less than zero.
        incoming: The transaction that puts the money in to a different
            account on the same started-on date. Its amount is the outgoing
            amount with the opposite sign.
    """

    outgoing: Transaction
    incoming: Transaction


def deduplicate(transactions: Iterable[Transaction]) -> tuple[Transaction, ...]:
    """Keep each transaction one time, with the values that came last.

    Two transactions are the same transaction if they have the same identity.
    If the values of a later one are equal, the earlier one stays, with its
    source row. If they are different, the later one takes its place.

    Args:
        transactions: The transactions of all exports, in the order of the
            register.

    Returns:
        The transactions, in the order in which each identity came first.
    """
    by_identity: dict[tuple[str, str], Transaction] = {}
    for transaction in transactions:
        if by_identity.get(transaction.identity) != transaction:
            by_identity[transaction.identity] = transaction
    return tuple(by_identity.values())


def match_transfers(transactions: Iterable[Transaction]) -> tuple[TransferPair, ...]:
    """Find the transfers between own accounts in the transactions.

    Matching is a pure function of the core. It does not use storage and does
    no input or output. Thus tests can examine the rule alone, and the same
    transactions always give the same pairs.

    An outgoing transaction and an incoming transaction are candidates for a
    pair if they are on different accounts, have the same started-on date,
    and their amounts add up to exactly zero. A zero amount moves no money,
    so it is never in a pair. For one date and amount, the outgoing
    transactions of account A are paired with the incoming transactions of
    account B only if B is the only other account with an incoming
    candidate, and A is the only other account with an outgoing candidate.
    The two sides are paired one to one, each in the order of the identity
    key, so the order of the input does not change the pairs. Extra
    transactions on one side stay unmatched. Each transaction is in at most
    one pair.

    Args:
        transactions: The transactions to examine, in any order.

    Returns:
        The pairs, sorted by the started-on date, then by the account and the
        identity key of the outgoing transaction.
    """
    outgoing_by_group: defaultdict[tuple[date, Decimal], list[Transaction]] = (
        defaultdict(list)
    )
    incoming_by_group: defaultdict[tuple[date, Decimal], list[Transaction]] = (
        defaultdict(list)
    )
    for transaction in transactions:
        if transaction.amount < 0:
            group = (transaction.started_on, -transaction.amount)
            outgoing_by_group[group].append(transaction)
        elif transaction.amount > 0:
            group = (transaction.started_on, transaction.amount)
            incoming_by_group[group].append(transaction)

    pairs: list[TransferPair] = []
    for group, outgoing in outgoing_by_group.items():
        outgoing_by_account = _by_account_in_key_order(outgoing)
        incoming_by_account = _by_account_in_key_order(incoming_by_group[group])
        for payer, payer_outgoing in outgoing_by_account.items():
            payees = incoming_by_account.keys() - {payer}
            if len(payees) != 1:
                continue
            (payee,) = payees
            if outgoing_by_account.keys() - {payee} != {payer}:
                continue
            pairs.extend(
                TransferPair(outgoing=sent, incoming=received)
                for sent, received in zip(
                    payer_outgoing, incoming_by_account[payee], strict=False
                )
            )

    return tuple(
        sorted(
            pairs,
            key=lambda pair: (
                pair.outgoing.started_on,
                pair.outgoing.account,
                pair.outgoing.identity_key,
            ),
        )
    )


def _by_account_in_key_order(
    transactions: list[Transaction],
) -> dict[str, list[Transaction]]:
    by_account: defaultdict[str, list[Transaction]] = defaultdict(list)
    for transaction in sorted(transactions, key=lambda t: t.identity_key):
        by_account[transaction.account].append(transaction)
    return by_account


_PROCESSOR_CODE = re.compile(r"[a-z]{0,3}")
_NOT_LETTER_OR_DIGIT = re.compile(r"[^a-z0-9]+")


def merchant_key(description: str) -> str:
    """Make the merchant key of a description.

    Sources spell the description of one merchant in different ways. The
    merchant key is one text for these spellings, so that the transactions of
    one merchant can be counted and categorized together. The same rule
    applies to the descriptions of all sources. No transaction stores its
    key, so a change of this rule applies to all transactions at once.

    The steps, in order:

    1. Casefold, and remove accents and other marks from letters. Sources
       differ in case and in Swedish letters: "Åre Café" and "ARE CAFE" get
       the same key.
    2. If the description contains "*", keep only one side of the first "*".
       Payment processors put a code of 1 to 3 letters before the "*", such as
       "NYX*" or "Q*". Then the merchant is after the "*", so the text after
       it is kept. This also applies when nothing is before the "*". In other
       descriptions, the text after the "*" is a trip, a city or a card
       number, so the text before it is kept: "TAXI *TRIP" gets "taxi".
    3. Replace each run of characters other than a to z and 0 to 9 with one
       space, and split the text into words. Thus "shop.example" and
       "SHOP EXAMPLE" get the same key.
    4. While more than one word is left, remove the last word if it contains
       a digit. Sources add store numbers and order codes at the end:
       "BAKERY 238" and "Bakery" get the same key. A description of only one
       word, such as a phone number, keeps that word.

    A wrong merge is worse than a missed merge, because it puts the
    transactions of two merchants under one category. Thus the rule does not
    remove a store name or a place after the merchant: "GROCER NORTHSIDE" and
    "Grocer" get different keys. A general rule cannot tell such a word from
    a part of the name of the merchant.

    Args:
        description: The description of a transaction.

    Returns:
        The words of the merchant key, separated by one space. A description
        without letters or digits gives an empty text.
    """
    text = "".join(
        character
        for character in unicodedata.normalize("NFKD", description.casefold())
        if not unicodedata.combining(character)
    )
    before, star, after = text.partition("*")
    if star:
        text = after if _PROCESSOR_CODE.fullmatch(before.strip()) else before
    words = _NOT_LETTER_OR_DIGIT.sub(" ", text).split()
    while len(words) > 1 and any(character.isdigit() for character in words[-1]):
        words.pop()
    return " ".join(words)


class Kind(StrEnum):
    """The kind of a transaction. Each transaction has exactly one.

    The ledger gives a transaction its kind. The owner gives a kind only to a
    category. The value is stored and typed on the command line.
    """

    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"


@dataclass(frozen=True, slots=True)
class Category:
    """A label that the owner gives to merchants.

    Attributes:
        name: The name of the category. It is not blank and has no white space
            at its start or end.
        kind: The kind of the transactions of the category. Thus a refund in
            an expense category makes the expense smaller, and is not income.
    """

    name: str
    kind: Kind

    def __post_init__(self) -> None:
        """Check the name.

        Raises:
            ValueError: If the name is blank or has white space at its start or
                end.
        """
        _check_name("category", self.name)


@dataclass(frozen=True, slots=True)
class Merchant:
    """A shop or a counterparty that the owner adds by name.

    No transaction stores its merchant. A transaction is a transaction of the
    merchant that has its merchant key as an alias. Thus a new alias applies
    to the transactions that are stored already.

    Attributes:
        name: The name that the owner gives the merchant. It is not blank and
            has no white space at its start or end.
        aliases: The merchant keys that the owner gives the merchant. Each
            alias is a whole merchant key, so it is not empty and
            ``merchant_key(alias)`` gives the alias again. A merchant can have
            no aliases.
        category: The name of the category that the owner gives the merchant,
            or None. It is the category of each transaction of the merchant.
            MerchantList checks that it is in the list of categories.
    """

    name: str
    aliases: frozenset[str] = frozenset()
    category: str | None = None

    def __post_init__(self) -> None:
        """Check the fields. Reject a value that is not valid.

        Raises:
            ValueError: If the name is blank or has white space at its start or
                end, or an alias is empty or is not a merchant key.
        """
        _check_name("name", self.name)

        for alias in sorted(self.aliases):
            if alias == "":
                raise ValueError(f"alias must not be empty, got {alias!r}")
            if merchant_key(alias) != alias:
                raise ValueError(
                    f"alias must be a merchant key, got {alias!r},"
                    f" whose merchant key is {merchant_key(alias)!r}"
                )


@dataclass(frozen=True, slots=True)
class MerchantList:
    """The categories and the merchants that the owner keeps.

    A merchant key has at most one merchant, so that each transaction has at
    most one merchant. Storage, and the export and import of a backup file,
    rely on the checks of this type.

    Attributes:
        categories: The categories, sorted by name after construction. A
            category can have no merchants.
        merchants: The merchants, sorted by name after construction. Thus two
            lists with the same merchants are equal, also if the caller gives
            them in a different order.
    """

    categories: tuple[Category, ...] = ()
    merchants: tuple[Merchant, ...] = ()

    def __post_init__(self) -> None:
        """Sort the items, and check that they can be stored together.

        Raises:
            ValueError: If two categories or two merchants have the same name,
                an alias belongs to two merchants, or the category of a
                merchant is not in categories. The message names the alias and
                both merchants, or the category and its merchant.
        """
        categories = tuple(sorted(self.categories, key=lambda category: category.name))
        object.__setattr__(self, "categories", categories)
        category_names = {category.name for category in categories}
        for category, following in pairwise(categories):
            if category.name == following.name:
                raise ValueError(
                    "category must be different for each category, got"
                    f" {category.name!r} two times"
                )

        merchants = tuple(sorted(self.merchants, key=lambda merchant: merchant.name))
        object.__setattr__(self, "merchants", merchants)
        names: set[str] = set()
        owners: dict[str, str] = {}
        for merchant in merchants:
            if merchant.name in names:
                raise ValueError(
                    f"name must be different for each merchant, got {merchant.name!r}"
                    " two times"
                )
            names.add(merchant.name)
            for alias in sorted(merchant.aliases):
                owner = owners.setdefault(alias, merchant.name)
                if owner != merchant.name:
                    raise ValueError(
                        f"alias must belong to one merchant, got {alias!r} in"
                        f" {owner!r} and in {merchant.name!r}"
                    )
            if merchant.category is not None and (
                merchant.category not in category_names
            ):
                raise ValueError(
                    "category must be in the list of categories, got"
                    f" {merchant.category!r} in {merchant.name!r}"
                )


class AccountType(StrEnum):
    """The type of an account. It decides which exports the account gets.

    The owner gives an account its type when the account is registered, and
    the type does not change. Each type has one export reader. The value is
    stored and typed on the command line. It names the kind of account, not
    the format of its exports, because a bank can change the format.
    """

    REVOLUT = "revolut"
    SEB_DEBIT = "seb-debit"
    SEB_CREDIT = "seb-credit"


@dataclass(frozen=True, slots=True)
class Account:
    """A registered account of the owner.

    Attributes:
        name: The name that the owner gives the account.
        type: The type of the account.
    """

    name: str
    type: AccountType

    def __post_init__(self) -> None:
        """Check the name.

        Raises:
            ValueError: If the name is blank.
        """
        if not self.name.strip():
            raise ValueError(f"account must not be blank, got {self.name!r}")


@dataclass(frozen=True, slots=True)
class IngestedExport:
    """One export file that the app ingested.

    Attributes:
        sha256: The SHA-256 hash of the bytes of the export, as 64 lowercase
            hexadecimal characters. Two files with the same bytes have the
            same hash, also if their names are different.
        name: The name of the export file, without its folder.
        ingested_at: The time of the first ingestion of the export. It has a
            time zone.
        account: The name of the account that all transactions of the export
            belong to. The person who ingests the export gives it, because an
            export does not always name its account. The type of the account
            tells which export reader reads the export.
    """

    sha256: str
    name: str
    ingested_at: datetime
    account: str

    def __post_init__(self) -> None:
        """Check the fields. Reject a value that is not valid.

        Raises:
            TypeError: If sha256, name or account is not a str, or ingested_at
                is not a datetime.
            ValueError: If sha256 is not 64 lowercase hexadecimal characters,
                the name or the account is blank, or ingested_at has no time
                zone.
        """
        _check_sha256(self.sha256)

        if not isinstance(self.name, str):
            raise TypeError(f"name must be a str, got {type(self.name).__name__}")
        if self.name.strip() == "":
            raise ValueError(f"name must not be blank, got {self.name!r}")

        if not isinstance(self.ingested_at, datetime):
            raise TypeError(
                f"ingested_at must be a datetime, got {type(self.ingested_at).__name__}"
            )
        if self.ingested_at.utcoffset() is None:
            raise ValueError(
                f"ingested_at must have a time zone, got {self.ingested_at!r}"
            )

        if not isinstance(self.account, str):
            raise TypeError(f"account must be a str, got {type(self.account).__name__}")
        if self.account.strip() == "":
            raise ValueError(f"account must not be blank, got {self.account!r}")


@dataclass(frozen=True, slots=True)
class SourceRow:
    """The row of an ingested export that gave a transaction.

    Attributes:
        sha256: The SHA-256 hash of the export, as in ``IngestedExport``.
        line: The line of the row in the export. The first line of the file
            is line 1. In a sheet, a line is a sheet row.
    """

    sha256: str
    line: int

    def __post_init__(self) -> None:
        """Check the fields. Reject a value that is not valid.

        Raises:
            TypeError: If sha256 is not a str, or line is not an int.
            ValueError: If sha256 is not 64 lowercase hexadecimal characters,
                or line is less than 1.
        """
        _check_sha256(self.sha256)
        _check_line(self.line)


def _check_name(field_name: str, name: str) -> None:
    if name.strip() == "":
        raise ValueError(f"{field_name} must not be blank, got {name!r}")
    if name != name.strip():
        raise ValueError(
            f"{field_name} must not start or end with white space, got {name!r}"
        )


def _check_sha256(sha256: object) -> None:
    if not isinstance(sha256, str):
        raise TypeError(f"sha256 must be a str, got {type(sha256).__name__}")
    if not _SHA256_PATTERN.fullmatch(sha256):
        raise ValueError(
            f"sha256 must be 64 lowercase hexadecimal characters, got {sha256!r}"
        )


def _check_line(line: object) -> None:
    if type(line) is not int:
        raise TypeError(f"line must be an int, got {type(line).__name__}")
    if line < 1:
        raise ValueError(f"line must be 1 or more, got {line!r}")
