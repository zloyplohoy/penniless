"""Tests for the TransactionRepository port, on the SQLite adapter.

The tests use only the methods of the port.
"""

import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    Account,
    AccountType,
    IngestedExport,
    Period,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ports import TransactionRepository


def make_transaction(identity_key: str = "key-1") -> Transaction:
    """Build one valid transaction. Tests give a key and change single fields.

    The source is line 2 of the export with the sha256 "a" * 64.
    """
    return Transaction(
        account="account-a",
        started_on=date(2026, 10, 1),
        description="Transit",
        amount=Decimal("-38.00"),
        identity_key=identity_key,
        source_row=SourceRow(sha256="a" * 64, line=2),
    )


CONTENT = b"export"
ACCOUNT = Account("account-a", AccountType.REVOLUT)


def make_export(sha256: str = "a" * 64) -> IngestedExport:
    """Build one valid ingested export. Tests give a different sha256."""
    return IngestedExport(
        sha256=sha256,
        name="revolut-export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
        period=Period(date(2026, 10, 1), date(2026, 10, 31)),
    )


@pytest.fixture
def repository(connection: sqlite3.Connection) -> TransactionRepository:
    """Build a SQLite repository that has only the registered account ACCOUNT."""
    repository = SQLiteTransactionRepository(connection)
    repository.add_account(ACCOUNT)
    return repository


def test_new_repository_is_empty(connection: sqlite3.Connection) -> None:
    """A new repository has no transactions, no exports and no accounts."""
    repository = SQLiteTransactionRepository(connection)

    assert repository.list_all() == ()
    assert repository.list_accounts() == ()
    assert repository.list_exports() == ()


def test_lists_the_registered_accounts_sorted(
    repository: TransactionRepository,
) -> None:
    """A registered account stays as it is, also after an add with another type."""
    seb_debit = Account("seb", AccountType.SEB_DEBIT)
    first = Account("a-card", AccountType.SEB_CREDIT)

    added = [
        repository.add_account(account)
        for account in (seb_debit, first, Account("seb", AccountType.REVOLUT))
    ]

    assert added == [True, True, False]
    assert repository.list_accounts() == (first, ACCOUNT, seb_debit)


def test_an_export_of_an_account_that_is_not_registered_is_a_bug(
    repository: TransactionRepository,
) -> None:
    """The add raises and stores nothing."""
    with pytest.raises(sqlite3.IntegrityError), repository.exclusive_change() as change:
        change.add_export(
            replace(make_export(), account="unknown"),
            CONTENT,
            (make_transaction(),),
            (),
        )

    assert repository.list_exports() == ()
    assert repository.list_all() == ()


def test_lists_exports_in_the_order_of_first_ingestion(
    repository: TransactionRepository,
) -> None:
    """The register has one export for each add, in the order they were added."""
    first = make_export("b" * 64)
    second = replace(
        make_export("a" * 64),
        name="older-name.csv",
        ingested_at=datetime(2026, 12, 18, 9, 30, tzinfo=UTC),
        period=None,
    )

    with repository.exclusive_change() as change:
        change.add_export(first, CONTENT, (), ())
    with repository.exclusive_change() as change:
        change.add_export(second, CONTENT, (), ())

    assert repository.list_exports() == (first, second)


def test_keeps_the_exact_amount_at_the_limits(
    repository: TransactionRepository,
) -> None:
    """The amounts at both limits and the smallest step come back unchanged."""
    most_out = replace(
        make_transaction("key-1"), amount=Decimal("-9999999999999999.99")
    )
    most_in = replace(make_transaction("key-2"), amount=Decimal("9999999999999999.99"))
    smallest = replace(make_transaction("key-3"), amount=Decimal("0.01"))

    with repository.exclusive_change() as change:
        change.add_export(make_export(), CONTENT, (most_out, most_in, smallest), ())

    assert repository.list_all() == (most_out, most_in, smallest)


def test_keeps_the_description_exactly(repository: TransactionRepository) -> None:
    """Quotes, a semicolon and letters that are not ASCII come back unchanged."""
    t = replace(make_transaction(), description="Café 'Ö'; DROP TABLE x")

    with repository.exclusive_change() as change:
        change.add_export(make_export(), CONTENT, (t,), ())

    assert repository.list_all() == (t,)


def test_gives_the_content_of_each_export(repository: TransactionRepository) -> None:
    """Each export gives back its own bytes."""
    with repository.exclusive_change() as change:
        change.add_export(make_export("a" * 64), b"first", (), ())
    with repository.exclusive_change() as change:
        change.add_export(make_export("b" * 64), b"second", (), ())

    assert repository.export_content("a" * 64) == b"first"
    assert repository.export_content("b" * 64) == b"second"


def test_the_content_of_an_export_that_is_not_stored_is_a_bug(
    repository: TransactionRepository,
) -> None:
    """The error is not a StorageError, so no caller catches it."""
    with pytest.raises(ValueError, match="unpack"):
        repository.export_content("a" * 64)


def test_keeps_the_export_name_exactly(repository: TransactionRepository) -> None:
    """Quotes, a semicolon and letters that are not ASCII come back unchanged."""
    export = replace(make_export(), name="Kontoutdrag 'Ö'; DROP TABLE x.csv")

    with repository.exclusive_change() as change:
        change.add_export(export, CONTENT, (), ())

    assert repository.list_exports() == (export,)


@pytest.mark.parametrize(
    "period", [None, Period(date(2026, 9, 1), date(2026, 9, 30))], ids=["none", "set"]
)
def test_set_period_replaces_the_period_of_one_export(
    repository: TransactionRepository, period: Period | None
) -> None:
    """The transactions, the content and the other export stay."""
    export = replace(make_export("a" * 64), period=period)
    other = make_export("b" * 64)
    with repository.exclusive_change() as change:
        change.add_export(export, CONTENT, (), ())
        change.add_export(other, CONTENT, (make_transaction(),), ())
    november = Period(date(2026, 11, 1), date(2026, 11, 30))

    with repository.exclusive_change() as change:
        change.set_period(export.sha256, november)

    assert repository.list_exports() == (replace(export, period=november), other)
    assert repository.export_content(export.sha256) == CONTENT
    assert repository.list_all() == (make_transaction(),)


def test_replace_transactions_keeps_the_exports_and_their_content(
    repository: TransactionRepository,
) -> None:
    """A replace with no transactions empties only the transactions."""
    export = make_export()
    with repository.exclusive_change() as change:
        change.add_export(export, CONTENT, (make_transaction(),), ())

    with repository.exclusive_change() as change:
        change.replace_transactions((), ())

    assert repository.list_all() == ()
    assert repository.list_exports() == (export,)
    assert repository.export_content(export.sha256) == CONTENT


def source(sha256: str, line: int) -> SourceRow:
    """Build a source row. Tests give the export and the line."""
    return SourceRow(sha256=sha256, line=line)


def test_lists_each_transaction_with_its_source(
    repository: TransactionRepository,
) -> None:
    """Each transaction comes back with the row that gave it."""
    first = replace(make_transaction("key-1"), source_row=source("a" * 64, 2))
    second = replace(make_transaction("key-2"), source_row=source("a" * 64, 4))

    with repository.exclusive_change() as change:
        change.add_export(make_export(), CONTENT, (first, second), ())

    assert [t.source_row for t in repository.list_all()] == [
        source("a" * 64, 2),
        source("a" * 64, 4),
    ]


def test_add_export_with_a_source_that_is_not_a_stored_export_stores_nothing(
    repository: TransactionRepository,
) -> None:
    """The add raises, and the export and its transactions are not stored."""
    good = make_transaction("key-1")
    bad = replace(make_transaction("key-2"), source_row=source("b" * 64, 2))

    with pytest.raises(sqlite3.IntegrityError), repository.exclusive_change() as change:
        change.add_export(make_export(), CONTENT, (good, bad), ())

    assert repository.list_all() == ()
    assert repository.list_exports() == ()


def test_replace_transactions_with_a_source_that_is_not_stored_changes_nothing(
    repository: TransactionRepository,
) -> None:
    """The replace raises, and the transactions from before stay."""
    stored = make_transaction("key-1")
    with repository.exclusive_change() as change:
        change.add_export(make_export(), CONTENT, (stored,), ())
    bad = replace(make_transaction("key-2"), source_row=source("b" * 64, 2))

    with pytest.raises(sqlite3.IntegrityError), repository.exclusive_change() as change:
        change.replace_transactions((make_transaction("key-3"), bad), ())

    (kept,) = repository.list_all()
    assert kept == stored
    assert kept.source_row == stored.source_row


def make_pair(
    key: str,
    started_on: date = date(2026, 10, 7),
    payer: str = "account-a",
    payee: str = "account-b",
) -> TransferPair:
    """Build a top-up of 5000.00 from the payer to the payee.

    Tests give a key for the pair, and change the date and the accounts. The
    source of both transactions is line 2 of the export with the sha256
    "a" * 64.
    """
    outgoing = replace(
        make_transaction(f"{key}-out"),
        account=payer,
        started_on=started_on,
        description="REVOLUT**1111*",
        amount=Decimal("-5000.00"),
    )
    incoming = replace(
        outgoing,
        account=payee,
        description="Top-up by *1111",
        amount=Decimal("5000.00"),
        identity_key=f"{key}-in",
    )
    return TransferPair(outgoing=outgoing, incoming=incoming)


def both_sides(*pairs: TransferPair) -> tuple[Transaction, ...]:
    """Give the transactions of the pairs."""
    return tuple(t for pair in pairs for t in (pair.outgoing, pair.incoming))


def test_add_export_replaces_the_transactions_and_the_transfers(
    repository: TransactionRepository,
) -> None:
    """Only the new transactions and pairs stay, in the new order.

    One identity key can be on two accounts. The exports add up.
    """
    old, new = make_pair("old"), make_pair("new")
    other_account = replace(new.outgoing, account="account-c")
    with repository.exclusive_change() as change:
        change.add_export(make_export("a" * 64), CONTENT, both_sides(old), (old,))

    stored = (other_account, *both_sides(new))
    with repository.exclusive_change() as change:
        change.add_export(make_export("b" * 64), CONTENT, stored, (new,))

    assert repository.list_all() == stored
    assert repository.list_transfers() == (new,)
    assert repository.list_exports() == (make_export("a" * 64), make_export("b" * 64))


def test_replace_transactions_replaces_the_transactions_and_the_transfers(
    repository: TransactionRepository,
) -> None:
    """Only the new transactions and pairs stay. No pairs means no links."""
    old, new = make_pair("old"), make_pair("new")
    with repository.exclusive_change() as change:
        change.add_export(make_export(), CONTENT, both_sides(old), (old,))

    with repository.exclusive_change() as change:
        change.replace_transactions(both_sides(new, old), (new,))
    after_the_first = (repository.list_all(), repository.list_transfers())
    with repository.exclusive_change() as change:
        change.replace_transactions(both_sides(new), ())

    assert after_the_first == (both_sides(new, old), (new,))
    assert (repository.list_all(), repository.list_transfers()) == (both_sides(new), ())


def test_lists_the_transfers_by_date_then_by_the_outgoing_transaction(
    repository: TransactionRepository,
) -> None:
    """The order is the date, then the account and key of the outgoing side.

    The order of the store does not change the order of the list. Each
    transaction of a pair comes back with its source row.
    """
    later = make_pair("a", started_on=date(2026, 10, 8))
    from_b = make_pair("b", payer="account-b", payee="account-c")
    from_a = make_pair("c")
    pairs = (later, from_b, from_a)

    with repository.exclusive_change() as change:
        change.add_export(make_export(), CONTENT, both_sides(*pairs), pairs)

    assert repository.list_transfers() == (from_a, from_b, later)
    assert repository.list_transfers()[0].incoming.source_row == source("a" * 64, 2)


def test_the_same_export_or_the_same_transaction_twice_is_a_bug(
    repository: TransactionRepository,
) -> None:
    """The core gives each of them one time, so the add raises and changes nothing."""
    stored = make_transaction()
    with repository.exclusive_change() as change:
        change.add_export(make_export(), CONTENT, (stored,), ())

    with pytest.raises(sqlite3.IntegrityError), repository.exclusive_change() as change:
        change.add_export(make_export(), CONTENT, (), ())
    with pytest.raises(sqlite3.IntegrityError), repository.exclusive_change() as change:
        change.add_export(make_export("b" * 64), CONTENT, (stored, stored), ())

    assert repository.list_exports() == (make_export(),)
    assert repository.list_all() == (stored,)


STORED = make_pair("stored")


@pytest.mark.parametrize(
    "bad_pairs",
    [
        pytest.param(
            (replace(STORED, incoming=make_pair("other").incoming),),
            id="incoming-not-stored",
        ),
        pytest.param(
            (replace(STORED, outgoing=make_pair("other").outgoing),),
            id="outgoing-not-stored",
        ),
        pytest.param(
            (replace(STORED, incoming=STORED.outgoing),),
            id="same-transaction-on-both-sides",
        ),
        pytest.param(
            (STORED, replace(STORED, incoming=make_pair("second").incoming)),
            id="one-outgoing-in-two-pairs",
        ),
        pytest.param(
            (STORED, replace(STORED, outgoing=make_pair("second").outgoing)),
            id="one-incoming-in-two-pairs",
        ),
    ],
)
def test_a_bad_pair_changes_nothing(
    repository: TransactionRepository, bad_pairs: tuple[TransferPair, ...]
) -> None:
    """The replace raises, and the transactions and the links from before stay."""
    with repository.exclusive_change() as change:
        change.add_export(make_export(), CONTENT, both_sides(STORED), (STORED,))

    with pytest.raises(sqlite3.IntegrityError), repository.exclusive_change() as change:
        change.replace_transactions(both_sides(STORED, make_pair("second")), bad_pairs)

    assert repository.list_all() == both_sides(STORED)
    assert repository.list_transfers() == (STORED,)
