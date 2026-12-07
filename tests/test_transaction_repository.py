"""Contract tests for the TransactionRepository port.

Each test runs once for each adapter. To add an adapter, write a fixture that
builds a new, empty repository, and add the name of the fixture to the
`repository` fixture params.
"""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.duckdb_storage.database import open_database
from penniless.adapters.driven.duckdb_storage.transaction_repository import (
    DuckDBTransactionRepository,
)
from penniless.adapters.driven.in_memory_transaction_repository import (
    InMemoryTransactionRepository,
)
from penniless.domain import Transaction
from penniless.ports import TransactionRepository


def make_transaction() -> Transaction:
    """Build one valid transaction. Tests change single fields."""
    return Transaction(
        account="account-a",
        started_on=date(2026, 10, 1),
        description="Transit",
        amount=Decimal("-38.00"),
    )


# Adapter fixtures. The return type makes ty check that each adapter fits the port.


@pytest.fixture
def memory_repository() -> TransactionRepository:
    """Build a new, empty in-memory repository."""
    return InMemoryTransactionRepository()


@pytest.fixture
def duckdb_repository(tmp_path: Path) -> Iterator[TransactionRepository]:
    """Build a new, empty DuckDB repository in a temporary database file."""
    with open_database(tmp_path / "penniless.duckdb") as connection:
        yield DuckDBTransactionRepository(connection)


@pytest.fixture(params=["memory_repository", "duckdb_repository"])
def repository(request: pytest.FixtureRequest) -> TransactionRepository:
    """Build a new, empty repository for each adapter in params."""
    return request.getfixturevalue(request.param)


# The contract


def test_new_repository_is_empty(repository: TransactionRepository) -> None:
    """A new repository has no transactions."""
    assert repository.list_all() == ()


def test_lists_added_transactions_in_order(repository: TransactionRepository) -> None:
    """The repository gives the transactions in the order they were added."""
    first = make_transaction()
    second = replace(make_transaction(), description="Coffee")
    third = replace(make_transaction(), description="Rent")

    repository.add_all((first, second))
    repository.add_all((third,))

    assert repository.list_all() == (first, second, third)


def test_accepts_an_empty_tuple(repository: TransactionRepository) -> None:
    """An export with only a header gives an empty tuple. add_all must not fail on it.

    The stored transactions stay the same.
    """
    t = make_transaction()
    repository.add_all((t,))

    repository.add_all(())

    assert repository.list_all() == (t,)


def test_keeps_equal_transactions(repository: TransactionRepository) -> None:
    """Two equal transactions are both kept. The repository does not deduplicate."""
    t = make_transaction()

    repository.add_all((t, t))

    assert repository.list_all() == (t, t)


def test_keeps_the_exact_amount_at_the_limits(
    repository: TransactionRepository,
) -> None:
    """The amounts at both limits and the smallest step come back unchanged."""
    most_out = replace(make_transaction(), amount=Decimal("-9999999999999999.99"))
    most_in = replace(make_transaction(), amount=Decimal("9999999999999999.99"))
    smallest = replace(make_transaction(), amount=Decimal("0.01"))

    repository.add_all((most_out, most_in, smallest))

    assert repository.list_all() == (most_out, most_in, smallest)


def test_keeps_the_description_exactly(repository: TransactionRepository) -> None:
    """Quotes, a semicolon and letters that are not ASCII come back unchanged."""
    t = replace(make_transaction(), description="Café 'Ö'; DROP TABLE x")

    repository.add_all((t,))

    assert repository.list_all() == (t,)
