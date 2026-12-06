"""Contract tests for the TransactionRepository port.

Each test runs once for each adapter. To add an adapter, write a fixture that
builds a new, empty repository, and add the name of the fixture to the
`repository` fixture params.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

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


@pytest.fixture(params=["memory_repository"])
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

    repository.add(first)
    repository.add(second)

    assert repository.list_all() == (first, second)


def test_keeps_equal_transactions(repository: TransactionRepository) -> None:
    """Two equal transactions are both kept. The repository does not deduplicate."""
    t = make_transaction()

    repository.add(t)
    repository.add(t)

    assert repository.list_all() == (t, t)
