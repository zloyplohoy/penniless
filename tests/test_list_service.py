"""Tests for the list service.

The tests use the in-memory adapter as a fake for the TransactionRepository
port.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from penniless.adapters.driven.in_memory_transaction_repository import (
    InMemoryTransactionRepository,
)
from penniless.domain import IngestedExport, Transaction
from penniless.services.list_service import ListService


def test_list_transactions_gives_the_stored_transactions_in_order() -> None:
    """The service gives each stored transaction, in the order they were stored."""
    repository = InMemoryTransactionRepository()
    first = Transaction(
        account="revolut-main",
        started_on=date(2026, 10, 2),
        description="Transit",
        amount=Decimal("-38.00"),
    )
    second = Transaction(
        account="revolut-main",
        started_on=date(2026, 10, 1),
        description="Salary",
        amount=Decimal("25000.00"),
    )
    export = IngestedExport(
        sha256="a" * 64,
        name="export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
    )
    repository.add_export(export, (), (first, second))

    assert ListService(repository).list_transactions() == (first, second)


def test_list_transactions_of_an_empty_repository_is_empty() -> None:
    """With nothing stored, the service gives an empty tuple."""
    assert ListService(InMemoryTransactionRepository()).list_transactions() == ()


def test_list_exports_gives_the_register_in_order() -> None:
    """The service gives each export once, in the order of first ingestion."""
    repository = InMemoryTransactionRepository()
    first = IngestedExport(
        sha256="b" * 64,
        name="october.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
    )
    second = IngestedExport(
        sha256="a" * 64,
        name="november.csv",
        ingested_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
    )
    repository.add_export(first, (), ())
    repository.add_export(second, (), ())
    repository.add_export(first, (), ())

    assert ListService(repository).list_exports() == (first, second)


def test_list_exports_of_an_empty_repository_is_empty() -> None:
    """With nothing ingested, the service gives an empty tuple."""
    assert ListService(InMemoryTransactionRepository()).list_exports() == ()
