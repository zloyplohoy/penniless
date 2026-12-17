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
from penniless.domain import ExportRow, IngestedExport, Transaction
from penniless.ports import TransactionRepository


def make_transaction() -> Transaction:
    """Build one valid transaction. Tests change single fields."""
    return Transaction(
        account="account-a",
        started_on=date(2026, 10, 1),
        description="Transit",
        amount=Decimal("-38.00"),
    )


def make_row(line: int, description: str = "Transit") -> ExportRow:
    """Build one row of an export. Tests give the line and a description."""
    return ExportRow(line=line, cells={"Description": description, "Amount": "-38.00"})


def make_export(sha256: str = "a" * 64) -> IngestedExport:
    """Build one valid ingested export. Tests give a different sha256."""
    return IngestedExport(
        sha256=sha256,
        name="revolut-export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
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
    """A new repository has no transactions, no exports and no rows."""
    assert repository.list_all() == ()
    assert repository.list_exports() == ()
    assert repository.list_rows("a" * 64) == ()


def test_lists_added_transactions_in_order(repository: TransactionRepository) -> None:
    """The repository gives the transactions in the order they were added."""
    first = make_transaction()
    second = replace(make_transaction(), description="Coffee")
    third = replace(make_transaction(), description="Rent")

    repository.add_export(make_export("a" * 64), (), (first, second))
    repository.add_export(make_export("b" * 64), (), (third,))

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
    stored again. The repository stores the transactions of both adds. It
    does not find transactions that it has already.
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
    repository.add_export(again, rows, (t,))

    assert repository.list_exports() == (first,)
    assert repository.list_rows(first.sha256) == rows
    assert repository.list_all() == (t, t)


def test_an_export_without_transactions_is_registered(
    repository: TransactionRepository,
) -> None:
    """An export with only a header gives an empty tuple. The export is still stored.

    The stored transactions stay the same.
    """
    t = make_transaction()
    repository.add_export(make_export("a" * 64), (), (t,))
    empty = make_export("b" * 64)

    repository.add_export(empty, (), ())

    assert repository.list_all() == (t,)
    assert repository.list_exports() == (make_export("a" * 64), empty)


def test_keeps_equal_transactions(repository: TransactionRepository) -> None:
    """Two equal transactions are both kept. The repository does not deduplicate."""
    t = make_transaction()

    repository.add_export(make_export(), (), (t, t))

    assert repository.list_all() == (t, t)


def test_keeps_the_exact_amount_at_the_limits(
    repository: TransactionRepository,
) -> None:
    """The amounts at both limits and the smallest step come back unchanged."""
    most_out = replace(make_transaction(), amount=Decimal("-9999999999999999.99"))
    most_in = replace(make_transaction(), amount=Decimal("9999999999999999.99"))
    smallest = replace(make_transaction(), amount=Decimal("0.01"))

    repository.add_export(make_export(), (), (most_out, most_in, smallest))

    assert repository.list_all() == (most_out, most_in, smallest)


def test_keeps_the_description_exactly(repository: TransactionRepository) -> None:
    """Quotes, a semicolon and letters that are not ASCII come back unchanged."""
    t = replace(make_transaction(), description="Café 'Ö'; DROP TABLE x")

    repository.add_export(make_export(), (), (t,))

    assert repository.list_all() == (t,)


def test_keeps_the_export_name_exactly(repository: TransactionRepository) -> None:
    """Quotes, a semicolon and letters that are not ASCII come back unchanged."""
    export = replace(make_export(), name="Kontoutdrag 'Ö'; DROP TABLE x.csv")

    repository.add_export(export, (), ())

    assert repository.list_exports() == (export,)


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
    """After a replace, the repository gives only the new transactions, in order."""
    old = make_transaction()
    first = replace(make_transaction(), description="Coffee")
    second = replace(make_transaction(), description="Rent")
    repository.add_export(make_export(), (), (old, old))

    repository.replace_transactions((first, second))

    assert repository.list_all() == (first, second)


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
