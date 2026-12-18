"""Tests for the list service.

The tests use the SQLite adapter on a database in memory for the
TransactionRepository port.
"""

import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal

from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    ExportRow,
    IngestedExport,
    SourceRow,
    Transaction,
)
from penniless.services.list_service import ListService


def test_list_transactions_gives_the_stored_transactions_in_order(
    connection: sqlite3.Connection,
) -> None:
    """The service gives each stored transaction, in the order they were stored."""
    repository = SQLiteTransactionRepository(connection)
    first = Transaction(
        account="revolut-main",
        started_on=date(2026, 10, 2),
        description="Transit",
        amount=Decimal("-38.00"),
        identity_key="key-1",
        source_row=SourceRow(sha256="a" * 64, line=2),
    )
    second = Transaction(
        account="revolut-main",
        started_on=date(2026, 10, 1),
        description="Salary",
        amount=Decimal("25000.00"),
        identity_key="key-2",
        source_row=SourceRow(sha256="a" * 64, line=3),
    )
    export = IngestedExport(
        sha256="a" * 64,
        name="export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
        source="Revolut CSV",
    )
    rows = (ExportRow(line=2, cells={}), ExportRow(line=3, cells={}))
    repository.add_export(export, rows, (first, second))

    assert ListService(repository).list_transactions() == (first, second)


def test_list_transactions_of_an_empty_repository_is_empty(
    connection: sqlite3.Connection,
) -> None:
    """With nothing stored, the service gives an empty tuple."""
    assert (
        ListService(SQLiteTransactionRepository(connection)).list_transactions() == ()
    )


def test_list_exports_gives_the_register_in_order(
    connection: sqlite3.Connection,
) -> None:
    """The service gives each export once, in the order of first ingestion."""
    repository = SQLiteTransactionRepository(connection)
    first = IngestedExport(
        sha256="b" * 64,
        name="october.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
        source="Revolut CSV",
    )
    second = IngestedExport(
        sha256="a" * 64,
        name="november.csv",
        ingested_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
        account="account-a",
        source="Revolut CSV",
    )
    repository.add_export(first, (), ())
    repository.add_export(second, (), ())
    repository.add_export(first, (), ())

    assert ListService(repository).list_exports() == (first, second)


def test_list_exports_of_an_empty_repository_is_empty(
    connection: sqlite3.Connection,
) -> None:
    """With nothing ingested, the service gives an empty tuple."""
    assert ListService(SQLiteTransactionRepository(connection)).list_exports() == ()


def test_list_rows_gives_the_rows_of_one_export(connection: sqlite3.Connection) -> None:
    """The service gives the stored rows of the export with this hash."""
    repository = SQLiteTransactionRepository(connection)
    export = IngestedExport(
        sha256="a" * 64,
        name="october.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
        source="Revolut CSV",
    )
    rows = (
        ExportRow(line=2, cells={"Description": "Transit"}),
        ExportRow(line=3, cells={"Description": "Salary"}),
    )
    repository.add_export(export, rows, ())

    service = ListService(repository)

    assert service.list_rows("a" * 64) == rows
    assert service.list_rows("b" * 64) == ()
