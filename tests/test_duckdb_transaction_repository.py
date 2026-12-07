"""Tests for the DuckDB repository that the port contract does not cover."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from penniless.adapters.driven.duckdb_storage.database import open_database
from penniless.adapters.driven.duckdb_storage.transaction_repository import (
    DuckDBTransactionRepository,
)
from penniless.domain import Transaction


def test_transactions_survive_reopening_the_database(tmp_path: Path) -> None:
    """A new connection to the same file gives the stored transactions."""
    path = tmp_path / "penniless.duckdb"
    stored = (
        Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00")),
        Transaction("account-a", date(2026, 10, 2), "Salary", Decimal("25000.00")),
    )
    with open_database(path) as connection:
        DuckDBTransactionRepository(connection).add_all(stored)

    with open_database(path) as connection:
        assert DuckDBTransactionRepository(connection).list_all() == stored


@pytest.fixture
def strict_repository(tmp_path: Path) -> Iterator[DuckDBTransactionRepository]:
    """Build a repository that rejects a second transaction with the same description.

    The schema has no such rule. The unique index only lets a test make an
    insert fail on purpose.
    """
    with open_database(tmp_path / "penniless.duckdb") as connection:
        connection.execute(
            "CREATE UNIQUE INDEX one_description ON transactions (description)"
        )
        yield DuckDBTransactionRepository(connection)


def test_a_failed_insert_stores_none_of_the_transactions(
    strict_repository: DuckDBTransactionRepository,
) -> None:
    """If the second insert fails, the first insert is rolled back."""
    first = Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"))
    duplicate = replace(first, amount=Decimal("-5.00"))

    with pytest.raises(duckdb.ConstraintException):
        strict_repository.add_all((first, duplicate))

    assert strict_repository.list_all() == ()


def test_the_connection_works_after_a_failed_add(
    strict_repository: DuckDBTransactionRepository,
) -> None:
    """After a failed add_all, the connection can store transactions again."""
    transit = Transaction("account-a", date(2026, 10, 1), "Transit", Decimal("-38.00"))
    salary = replace(transit, description="Salary", amount=Decimal("25000.00"))
    with pytest.raises(duckdb.ConstraintException):
        strict_repository.add_all((transit, transit))

    strict_repository.add_all((salary,))

    assert strict_repository.list_all() == (salary,)
