"""Contract tests for the TransactionRepository port.

Each test runs once for each adapter. To add an adapter, write a fixture that
builds a new, empty repository, and add the name of the fixture to the
`repository` fixture params.
"""

import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.in_memory_transaction_repository import (
    InMemoryTransactionRepository,
)
from penniless.adapters.driven.sqlite_storage.database import open_database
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
from penniless.ports import StoredCounts, TransactionRepository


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


def make_row(line: int, description: str = "Transit") -> ExportRow:
    """Build one row of an export. Tests give the line and a description."""
    return ExportRow(line=line, cells={"Description": description, "Amount": "-38.00"})


ROWS = (make_row(2), make_row(3, "Coffee"), make_row(4, "Rent"))
"""Rows on lines 2 to 4. Tests that are not about rows give them to each export."""


def make_export(sha256: str = "a" * 64) -> IngestedExport:
    """Build one valid ingested export. Tests give a different sha256."""
    return IngestedExport(
        sha256=sha256,
        name="revolut-export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
        source="Revolut CSV",
    )


# Adapter fixtures. The return type makes ty check that each adapter fits the port.


@pytest.fixture
def memory_repository() -> TransactionRepository:
    """Build a new, empty in-memory repository."""
    return InMemoryTransactionRepository()


@pytest.fixture
def sqlite_repository(tmp_path: Path) -> Iterator[TransactionRepository]:
    """Yield an empty SQLite repository on a temporary file."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        yield SQLiteTransactionRepository(connection)


@pytest.fixture(params=["memory_repository", "sqlite_repository"])
def repository(request: pytest.FixtureRequest) -> TransactionRepository:
    """Build a new, empty repository for each adapter in params."""
    return request.getfixturevalue(request.param)


# The contract


def test_new_repository_is_empty(repository: TransactionRepository) -> None:
    """A new repository has no transactions, no exports, no rows and no accounts."""
    assert repository.list_all() == ()
    assert repository.list_accounts() == ()
    assert repository.list_exports() == ()
    assert repository.list_rows("a" * 64) == ()


def test_lists_the_registered_accounts_sorted(
    repository: TransactionRepository,
) -> None:
    """A new account is registered. An account that is registered stays one time."""
    added = [
        repository.add_account(account)
        for account in ("seb-debit", "revolut", "seb-debit")
    ]

    assert added == [True, True, False]
    assert repository.list_accounts() == ("revolut", "seb-debit")


def test_lists_added_transactions_in_order(repository: TransactionRepository) -> None:
    """The repository gives the transactions in the order they were added."""
    first = make_transaction("key-1")
    second = replace(make_transaction("key-2"), description="Coffee")
    third = replace(make_transaction("key-3"), description="Rent")

    repository.add_export(make_export("a" * 64), ROWS, (first, second))
    repository.add_export(make_export("b" * 64), ROWS, (third,))

    assert repository.list_all() == (first, second, third)


def test_lists_exports_in_the_order_of_first_ingestion(
    repository: TransactionRepository,
) -> None:
    """The register has one export for each add, in the order they were added."""
    first = make_export("b" * 64)
    second = replace(
        make_export("a" * 64),
        name="older-name.csv",
        ingested_at=datetime(2026, 12, 18, 9, 30, tzinfo=UTC),
    )

    repository.add_export(first, (), ())
    repository.add_export(second, (), ())

    assert repository.list_exports() == (first, second)


def test_the_same_export_twice_is_registered_once(
    repository: TransactionRepository,
) -> None:
    """A second export with the same sha256 keeps the first export in the register.

    The rows of the first add stay, and the rows of the second add are not
    stored again. The transaction of the second add is the same transaction,
    so the repository skips it.
    """
    t = make_transaction()
    rows = (make_row(2), make_row(3, "Coffee"))
    first = make_export()
    again = replace(
        first,
        name="renamed.csv",
        ingested_at=datetime(2026, 12, 18, 9, 30, tzinfo=UTC),
    )

    repository.add_export(first, rows, (t,))
    counts = repository.add_export(again, rows, (t,))

    assert repository.list_exports() == (first,)
    assert repository.list_rows(first.sha256) == rows
    assert repository.list_all() == (t,)
    assert counts == StoredCounts(inserted=0, updated=0, skipped=1)


def test_an_export_without_transactions_is_registered(
    repository: TransactionRepository,
) -> None:
    """An export with only a header gives an empty tuple. The export is still stored.

    The stored transactions stay the same.
    """
    t = make_transaction()
    repository.add_export(make_export("a" * 64), ROWS, (t,))
    empty = make_export("b" * 64)

    counts = repository.add_export(empty, (), ())

    assert counts == StoredCounts(inserted=0, updated=0, skipped=0)
    assert repository.list_all() == (t,)
    assert repository.list_exports() == (make_export("a" * 64), empty)


# Identity: the same account and the same identity key


def test_inserts_new_transactions_and_counts_them(
    repository: TransactionRepository,
) -> None:
    """Transactions with different keys are all inserted."""
    first = make_transaction("key-1")
    second = make_transaction("key-2")

    counts = repository.add_export(make_export(), ROWS, (first, second))

    assert counts == StoredCounts(inserted=2, updated=0, skipped=0)
    assert repository.list_all() == (first, second)


def test_skips_a_stored_transaction_with_the_same_values(
    repository: TransactionRepository,
) -> None:
    """A transaction that is stored with the same values is not stored again."""
    t = make_transaction()
    repository.add_export(make_export("a" * 64), ROWS, (t,))

    counts = repository.add_export(make_export("b" * 64), ROWS, (t,))

    assert counts == StoredCounts(inserted=0, updated=0, skipped=1)
    assert repository.list_all() == (t,)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("description", "Transit SL", id="description"),
        pytest.param("amount", Decimal("-39.00"), id="amount"),
        pytest.param("started_on", date(2026, 10, 2), id="started-on"),
    ],
)
def test_updates_a_changed_transaction_in_its_place(
    repository: TransactionRepository, field: str, value: object
) -> None:
    """A stored transaction with a different value gets the new value.

    It keeps its position in the list. It is not added a second time.
    """
    first = make_transaction("key-1")
    second = make_transaction("key-2")
    repository.add_export(make_export("a" * 64), ROWS, (first, second))
    changed = replace(first, **{field: value})

    counts = repository.add_export(make_export("b" * 64), ROWS, (changed,))

    assert counts == StoredCounts(inserted=0, updated=1, skipped=0)
    assert repository.list_all() == (changed, second)


def test_the_same_key_on_a_different_account_is_a_different_transaction(
    repository: TransactionRepository,
) -> None:
    """The identity is the account and the key together."""
    first = make_transaction()
    other_account = replace(first, account="account-b")

    counts = repository.add_export(make_export(), ROWS, (first, other_account))

    assert counts == StoredCounts(inserted=2, updated=0, skipped=0)
    assert repository.list_all() == (first, other_account)


def test_inside_one_call_the_last_transaction_with_a_key_wins(
    repository: TransactionRepository,
) -> None:
    """Each transaction of a call counts as if it came in a later call.

    The first is inserted, the changed one updates it, and the equal one
    after it is skipped.
    """
    first = make_transaction()
    changed = replace(first, description="Transit SL")

    counts = repository.add_export(make_export(), ROWS, (first, changed, changed))

    assert counts == StoredCounts(inserted=1, updated=1, skipped=1)
    assert repository.list_all() == (changed,)


def test_keeps_the_exact_amount_at_the_limits(
    repository: TransactionRepository,
) -> None:
    """The amounts at both limits and the smallest step come back unchanged."""
    most_out = replace(
        make_transaction("key-1"), amount=Decimal("-9999999999999999.99")
    )
    most_in = replace(make_transaction("key-2"), amount=Decimal("9999999999999999.99"))
    smallest = replace(make_transaction("key-3"), amount=Decimal("0.01"))

    repository.add_export(make_export(), ROWS, (most_out, most_in, smallest))

    assert repository.list_all() == (most_out, most_in, smallest)


def test_keeps_the_description_exactly(repository: TransactionRepository) -> None:
    """Quotes, a semicolon and letters that are not ASCII come back unchanged."""
    t = replace(make_transaction(), description="Café 'Ö'; DROP TABLE x")

    repository.add_export(make_export(), ROWS, (t,))

    assert repository.list_all() == (t,)


def test_keeps_the_export_name_exactly(repository: TransactionRepository) -> None:
    """Quotes, a semicolon and letters that are not ASCII come back unchanged."""
    export = replace(make_export(), name="Kontoutdrag 'Ö'; DROP TABLE x.csv")

    repository.add_export(export, (), ())

    assert repository.list_exports() == (export,)


def test_keeps_the_source_of_each_export(repository: TransactionRepository) -> None:
    """Each export comes back with its own source."""
    revolut = make_export("a" * 64)
    seb_debit = replace(make_export("b" * 64), source="SEB debit CSV")

    repository.add_export(revolut, (), ())
    repository.add_export(seb_debit, (), ())

    assert [export.source for export in repository.list_exports()] == [
        "Revolut CSV",
        "SEB debit CSV",
    ]


def test_lists_the_rows_of_each_export_in_line_order(
    repository: TransactionRepository,
) -> None:
    """Each export gives back only its own rows, ordered by line."""
    first_rows = (make_row(3, "Coffee"), make_row(2))
    second_rows = (make_row(2, "Rent"),)

    repository.add_export(make_export("a" * 64), first_rows, ())
    repository.add_export(make_export("b" * 64), second_rows, ())

    assert repository.list_rows("a" * 64) == (make_row(2), make_row(3, "Coffee"))
    assert repository.list_rows("b" * 64) == second_rows
    assert repository.list_rows("c" * 64) == ()


def test_keeps_the_cells_exactly(repository: TransactionRepository) -> None:
    """Cell text and column order come back unchanged.

    The text has quotes, a semicolon, letters that are not ASCII and an
    empty cell.
    """
    row = ExportRow(
        line=2,
        cells={
            "Ö-kolumn": "Café 'Ö'; DROP TABLE x",
            "Amount": '"-38.00"',
            "Balance": "",
        },
    )

    repository.add_export(make_export(), (row,), ())

    (stored,) = repository.list_rows(make_export().sha256)
    assert stored == row
    assert list(stored.cells.items()) == list(row.cells.items())


def test_replace_transactions_removes_the_old_and_keeps_the_new_in_order(
    repository: TransactionRepository,
) -> None:
    """After a replace, the repository gives only the new transactions, in order.

    A new transaction with the key of a removed one counts as inserted.
    """
    old = make_transaction("key-1")
    first = replace(make_transaction("key-1"), description="Coffee")
    second = replace(make_transaction("key-2"), description="Rent")
    repository.add_export(make_export(), ROWS, (old,))

    counts = repository.replace_transactions((first, second))

    assert counts == StoredCounts(inserted=2, updated=0, skipped=0)
    assert repository.list_all() == (first, second)


def test_replace_transactions_stores_each_transaction_one_time(
    repository: TransactionRepository,
) -> None:
    """Two overlapping exports give the same transaction two times.

    The replace stores it one time. inserted is the number of stored
    transactions. A later transaction with the same key wins.
    """
    shared = make_transaction("key-1")
    changed = replace(shared, description="Transit SL")
    only_new = make_transaction("key-2")
    repository.add_export(make_export(), ROWS, ())

    counts = repository.replace_transactions((shared, shared, changed, only_new))

    assert counts == StoredCounts(inserted=2, updated=1, skipped=1)
    assert repository.list_all() == (changed, only_new)


def test_replace_transactions_keeps_the_exports_and_their_rows(
    repository: TransactionRepository,
) -> None:
    """A replace with no transactions empties only the transactions."""
    export = make_export()
    repository.add_export(export, (make_row(2),), (make_transaction(),))

    repository.replace_transactions(())

    assert repository.list_all() == ()
    assert repository.list_exports() == (export,)
    assert repository.list_rows(export.sha256) == (make_row(2),)


# Source: the row that gave the stored values of a transaction


def source(sha256: str, line: int) -> SourceRow:
    """Build a source row. Tests give the export and the line."""
    return SourceRow(sha256=sha256, line=line)


def test_lists_each_transaction_with_its_source(
    repository: TransactionRepository,
) -> None:
    """Each transaction comes back with the row that gave it."""
    first = replace(make_transaction("key-1"), source_row=source("a" * 64, 2))
    second = replace(make_transaction("key-2"), source_row=source("a" * 64, 4))

    repository.add_export(make_export(), ROWS, (first, second))

    assert [t.source_row for t in repository.list_all()] == [
        source("a" * 64, 2),
        source("a" * 64, 4),
    ]


def test_an_update_moves_the_source_to_the_new_row(
    repository: TransactionRepository,
) -> None:
    """The stored values come from the new row, so the source is that row."""
    first = replace(make_transaction(), source_row=source("a" * 64, 2))
    changed = replace(first, description="Transit SL", source_row=source("b" * 64, 3))
    repository.add_export(make_export("a" * 64), ROWS, (first,))

    repository.add_export(make_export("b" * 64), ROWS, (changed,))

    (stored,) = repository.list_all()
    assert stored.source_row == source("b" * 64, 3)


def test_a_skip_keeps_the_first_source(repository: TransactionRepository) -> None:
    """A skip changes nothing, so the source stays the first row."""
    first = replace(make_transaction(), source_row=source("a" * 64, 2))
    same = replace(first, source_row=source("b" * 64, 3))
    repository.add_export(make_export("a" * 64), ROWS, (first,))

    counts = repository.add_export(make_export("b" * 64), ROWS, (same,))

    assert counts == StoredCounts(inserted=0, updated=0, skipped=1)
    (stored,) = repository.list_all()
    assert stored.source_row == source("a" * 64, 2)


def test_replace_transactions_keeps_the_source_of_the_stored_values(
    repository: TransactionRepository,
) -> None:
    """Two overlapping exports give two transactions two times each.

    The first transaction has the same values in both exports, so it keeps
    the row of the first export. The second has a new description in the
    second export, so its source is the row of the second export.
    """
    repository.add_export(make_export("a" * 64), ROWS, ())
    repository.add_export(make_export("b" * 64), ROWS, ())
    shared = replace(make_transaction("key-1"), source_row=source("a" * 64, 2))
    renamed = replace(make_transaction("key-2"), source_row=source("a" * 64, 3))

    repository.replace_transactions(
        (
            shared,
            renamed,
            replace(shared, source_row=source("b" * 64, 3)),
            replace(renamed, description="Transit SL", source_row=source("b" * 64, 2)),
        )
    )

    assert [t.source_row for t in repository.list_all()] == [
        source("a" * 64, 2),
        source("b" * 64, 2),
    ]


# A source that is not a stored row is a bug in the caller. The in-memory
# adapter raises ValueError, and the SQLite adapter raises the IntegrityError
# of its NOT NULL constraint. Neither one is a StorageError.
BAD_SOURCE_ERRORS = (ValueError, sqlite3.IntegrityError)


@pytest.mark.parametrize(
    "bad_source",
    [
        pytest.param(source("a" * 64, 5), id="line-without-a-row"),
        pytest.param(source("b" * 64, 2), id="export-not-stored"),
    ],
)
def test_add_export_with_a_source_that_is_not_a_stored_row_stores_nothing(
    repository: TransactionRepository, bad_source: SourceRow
) -> None:
    """The add raises, and the export, its rows and its transactions are not stored."""
    good = make_transaction("key-1")
    bad = replace(make_transaction("key-2"), source_row=bad_source)

    with pytest.raises(BAD_SOURCE_ERRORS):
        repository.add_export(make_export(), ROWS, (good, bad))

    assert repository.list_all() == ()
    assert repository.list_exports() == ()
    assert repository.list_rows("a" * 64) == ()


def test_a_bad_source_is_rejected_also_when_the_values_are_the_same(
    repository: TransactionRepository,
) -> None:
    """A transaction that would be skipped still needs a stored row as its source."""
    stored = make_transaction()
    repository.add_export(make_export(), ROWS, (stored,))

    with pytest.raises(BAD_SOURCE_ERRORS):
        repository.add_export(
            make_export("b" * 64),
            (),
            (replace(stored, source_row=source("b" * 64, 2)),),
        )

    assert repository.list_exports() == (make_export(),)
    assert repository.list_all() == (stored,)


def test_replace_transactions_with_a_source_that_is_not_a_stored_row_changes_nothing(
    repository: TransactionRepository,
) -> None:
    """The replace raises, and the transactions from before stay."""
    stored = make_transaction("key-1")
    repository.add_export(make_export(), ROWS, (stored,))
    bad = replace(make_transaction("key-2"), source_row=source("a" * 64, 5))

    with pytest.raises(BAD_SOURCE_ERRORS):
        repository.replace_transactions((make_transaction("key-3"), bad))

    (kept,) = repository.list_all()
    assert kept == stored
    assert kept.source_row == stored.source_row


# Transfer links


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


def store_pairs(repository: TransactionRepository, *pairs: TransferPair) -> None:
    """Store the transactions of the pairs, but no links."""
    repository.add_export(
        make_export(),
        ROWS,
        tuple(t for pair in pairs for t in (pair.outgoing, pair.incoming)),
    )


def test_a_new_repository_has_no_transfers(repository: TransactionRepository) -> None:
    """Without links, the repository gives no pairs."""
    store_pairs(repository, make_pair("top-up"))

    assert repository.list_transfers() == ()


def test_lists_the_stored_transfers(repository: TransactionRepository) -> None:
    """The repository gives back each pair that it stored."""
    pair = make_pair("top-up")
    store_pairs(repository, pair)

    repository.replace_transfers((pair,))

    assert repository.list_transfers() == (pair,)


def test_replace_transfers_removes_the_old_links(
    repository: TransactionRepository,
) -> None:
    """After a replace, only the new pairs are stored."""
    old = make_pair("old")
    new = make_pair("new")
    store_pairs(repository, old, new)
    repository.replace_transfers((old,))

    repository.replace_transfers((new,))

    assert repository.list_transfers() == (new,)


def test_replace_transfers_with_no_pairs_removes_all_links(
    repository: TransactionRepository,
) -> None:
    """An empty replace removes the links and keeps the transactions."""
    pair = make_pair("top-up")
    store_pairs(repository, pair)
    repository.replace_transfers((pair,))

    repository.replace_transfers(())

    assert repository.list_transfers() == ()
    assert repository.list_all() == (pair.outgoing, pair.incoming)


def test_lists_the_transfers_by_date_then_by_the_outgoing_transaction(
    repository: TransactionRepository,
) -> None:
    """The order is the date, then the account and key of the outgoing side.

    The order of the replace does not change the order of the list.
    """
    later = make_pair("a", started_on=date(2026, 10, 8))
    from_b = make_pair("b", payer="account-b", payee="account-c")
    from_a = make_pair("c")
    store_pairs(repository, later, from_b, from_a)

    repository.replace_transfers((later, from_b, from_a))

    assert repository.list_transfers() == (from_a, from_b, later)


def test_lists_each_transfer_with_the_stored_values(
    repository: TransactionRepository,
) -> None:
    """An update of a linked transaction keeps the link.

    The pair has the new values and the new source row of the transaction.
    """
    pair = make_pair("top-up")
    store_pairs(repository, pair)
    repository.replace_transfers((pair,))
    renamed = replace(
        pair.incoming, description="Top-up by *1111 SEB", source_row=source("b" * 64, 3)
    )

    repository.add_export(make_export("b" * 64), ROWS, (renamed,))

    (stored,) = repository.list_transfers()
    assert stored == replace(pair, incoming=renamed)
    assert stored.incoming.source_row == source("b" * 64, 3)


def test_replace_transactions_removes_the_transfers(
    repository: TransactionRepository,
) -> None:
    """A link names a removed transaction, so the replace removes the link.

    This is true also when the replace stores the same transactions again.
    """
    pair = make_pair("top-up")
    store_pairs(repository, pair)
    repository.replace_transfers((pair,))

    repository.replace_transactions((pair.outgoing, pair.incoming))

    assert repository.list_transfers() == ()
    assert repository.list_all() == (pair.outgoing, pair.incoming)


# A pair that the matching cannot make is a bug in the caller. The in-memory
# adapter raises ValueError, and the SQLite adapter raises the IntegrityError
# of a constraint. Neither one is a StorageError.
BAD_PAIR_ERRORS = (ValueError, sqlite3.IntegrityError)

STORED = make_pair("stored")
"""A pair whose transactions each test stores, and whose link it stores."""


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
def test_replace_transfers_with_a_bad_pair_changes_nothing(
    repository: TransactionRepository, bad_pairs: tuple[TransferPair, ...]
) -> None:
    """The replace raises, and the links from before stay."""
    second = make_pair("second")
    store_pairs(repository, STORED, second)
    repository.replace_transfers((STORED,))

    with pytest.raises(BAD_PAIR_ERRORS):
        repository.replace_transfers(bad_pairs)

    assert repository.list_transfers() == (STORED,)
