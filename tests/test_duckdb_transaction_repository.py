"""Tests for the DuckDB repository that the port contract does not cover."""

from datetime import date
from decimal import Decimal
from pathlib import Path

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
        repository = DuckDBTransactionRepository(connection)
        for transaction in stored:
            repository.add(transaction)

    with open_database(path) as connection:
        assert DuckDBTransactionRepository(connection).list_all() == stored
