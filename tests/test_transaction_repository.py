"""Contract tests for the TransactionRepository port.

Each test runs once for each adapter. To add an adapter, write a fixture that
builds a new, empty repository, and add the name of the fixture to the
`repository` fixture params.
"""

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
from penniless.domain import IngestedExport, Transaction
from penniless.ports import TransactionRepository


def make_transaction() -> Transaction:
    """Build one valid transaction. Tests change single fields."""
    return Transaction(
        account="account-a",
        started_on=date(2026, 10, 1),
        description="Transit",
        amount=Decimal("-38.00"),
    )


def make_export(sha256: str = "a" * 64) -> IngestedExport:
    """Build one valid ingested export. Tests give a different sha256."""
    return IngestedExport(
        sha256=sha256,
        name="revolut-export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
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
    """A new repository has no transactions and no exports."""
    assert repository.list_all() == ()
    assert repository.list_exports() == ()


def test_lists_added_transactions_in_order(repository: TransactionRepository) -> None:
    """The repository gives the transactions in the order they were added."""
    first = make_transaction()
    second = replace(make_transaction(), description="Coffee")
    third = replace(make_transaction(), description="Rent")

    repository.add_export(make_export("a" * 64), (first, second))
    repository.add_export(make_export("b" * 64), (third,))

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

    repository.add_export(first, ())
    repository.add_export(second, ())

    assert repository.list_exports() == (first, second)


def test_the_same_export_twice_is_registered_once(
    repository: TransactionRepository,
) -> None:
    """A second export with the same sha256 keeps the first export in the register.

    The repository stores the transactions of both adds. It does not find
    transactions that it has already.
    """
    t = make_transaction()
    first = make_export()
    again = replace(
        first,
        name="renamed.csv",
        ingested_at=datetime(2026, 12, 18, 9, 30, tzinfo=UTC),
    )

    repository.add_export(first, (t,))
    repository.add_export(again, (t,))

    assert repository.list_exports() == (first,)
    assert repository.list_all() == (t, t)


def test_an_export_without_transactions_is_registered(
    repository: TransactionRepository,
) -> None:
    """An export with only a header gives an empty tuple. The export is still stored.

    The stored transactions stay the same.
    """
    t = make_transaction()
    repository.add_export(make_export("a" * 64), (t,))
    empty = make_export("b" * 64)

    repository.add_export(empty, ())

    assert repository.list_all() == (t,)
    assert repository.list_exports() == (make_export("a" * 64), empty)


def test_keeps_equal_transactions(repository: TransactionRepository) -> None:
    """Two equal transactions are both kept. The repository does not deduplicate."""
    t = make_transaction()

    repository.add_export(make_export(), (t, t))

    assert repository.list_all() == (t, t)


def test_keeps_the_exact_amount_at_the_limits(
    repository: TransactionRepository,
) -> None:
    """The amounts at both limits and the smallest step come back unchanged."""
    most_out = replace(make_transaction(), amount=Decimal("-9999999999999999.99"))
    most_in = replace(make_transaction(), amount=Decimal("9999999999999999.99"))
    smallest = replace(make_transaction(), amount=Decimal("0.01"))

    repository.add_export(make_export(), (most_out, most_in, smallest))

    assert repository.list_all() == (most_out, most_in, smallest)


def test_keeps_the_description_exactly(repository: TransactionRepository) -> None:
    """Quotes, a semicolon and letters that are not ASCII come back unchanged."""
    t = replace(make_transaction(), description="Café 'Ö'; DROP TABLE x")

    repository.add_export(make_export(), (t,))

    assert repository.list_all() == (t,)


def test_keeps_the_export_name_exactly(repository: TransactionRepository) -> None:
    """Quotes, a semicolon and letters that are not ASCII come back unchanged."""
    export = replace(make_export(), name="Kontoutdrag 'Ö'; DROP TABLE x.csv")

    repository.add_export(export, ())

    assert repository.list_exports() == (export,)
