"""Checks for the SQLite merchant repository.

Each test opens a new database file, so it starts with no merchants.
"""

import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import open_database
from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    ExportRow,
    IngestedExport,
    Merchant,
    SourceRow,
    Transaction,
)
from penniless.ports import StorageError, UnknownMerchantError


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a connection to a new database on the current schema."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        yield connection


@pytest.fixture
def repository(connection: sqlite3.Connection) -> SQLiteMerchantRepository:
    """Build a repository on the new database."""
    return SQLiteMerchantRepository(connection)


def test_a_new_database_has_no_merchants(
    repository: SQLiteMerchantRepository,
) -> None:
    """Without merchants, the list is empty."""
    assert repository.list_merchants() == ()


def test_add_merchant_adds_a_name_one_time(
    repository: SQLiteMerchantRepository,
) -> None:
    """The first add stores the merchant without aliases. The second changes nothing."""
    assert repository.add_merchant("Grocer") is True
    repository.add_alias("grocer", "Grocer")

    assert repository.add_merchant("Grocer") is False
    assert repository.list_merchants() == (Merchant("Grocer", frozenset({"grocer"})),)


def test_list_merchants_sorts_by_name_and_gives_the_aliases(
    repository: SQLiteMerchantRepository,
) -> None:
    """Each merchant comes once, with all its aliases, sorted by name."""
    for name in ("Grocer", "Bakery", "Cafe"):
        repository.add_merchant(name)
    repository.add_alias("grocer", "Grocer")
    repository.add_alias("grocer northside", "Grocer")
    repository.add_alias("bakery", "Bakery")

    assert repository.list_merchants() == (
        Merchant("Bakery", frozenset({"bakery"})),
        Merchant("Cafe"),
        Merchant("Grocer", frozenset({"grocer", "grocer northside"})),
    )


def test_add_alias_moves_the_key_from_a_different_merchant(
    repository: SQLiteMerchantRepository,
) -> None:
    """A merchant key has at most one merchant. The result names the old merchant."""
    repository.add_merchant("Grocer")
    repository.add_merchant("Shop")
    assert repository.add_alias("grocer", "Shop") is None

    assert repository.add_alias("grocer", "Grocer") == "Shop"
    assert repository.list_merchants() == (
        Merchant("Grocer", frozenset({"grocer"})),
        Merchant("Shop"),
    )


def test_add_alias_again_to_the_same_merchant_moves_nothing(
    repository: SQLiteMerchantRepository,
) -> None:
    """The merchant keeps the alias, and no different merchant had it."""
    repository.add_merchant("Grocer")
    repository.add_alias("grocer", "Grocer")

    assert repository.add_alias("grocer", "Grocer") is None
    assert repository.list_merchants() == (Merchant("Grocer", frozenset({"grocer"})),)


def test_add_alias_to_an_unknown_merchant_changes_nothing(
    repository: SQLiteMerchantRepository,
) -> None:
    """The error names the unknown merchant, and the key stays where it was."""
    repository.add_merchant("Grocer")
    repository.add_alias("grocer", "Grocer")

    with pytest.raises(UnknownMerchantError) as excinfo:
        repository.add_alias("grocer", "Grocery")

    assert excinfo.value.name == "Grocery"
    assert str(excinfo.value) == "name must be the name of a merchant, got 'Grocery'"
    assert repository.list_merchants() == (Merchant("Grocer", frozenset({"grocer"})),)


def test_remove_alias_takes_the_key_from_its_merchant(
    repository: SQLiteMerchantRepository,
) -> None:
    """The merchant stays without the alias. A second remove finds nothing."""
    repository.add_merchant("Grocer")
    repository.add_alias("grocer", "Grocer")

    assert repository.remove_alias("grocer") is True
    assert repository.remove_alias("grocer") is False
    assert repository.list_merchants() == (Merchant("Grocer"),)


def test_delete_merchant_deletes_its_aliases(
    repository: SQLiteMerchantRepository,
) -> None:
    """A merchant added after the delete does not get the aliases of the deleted one."""
    repository.add_merchant("Shop")
    repository.add_merchant("Grocer")
    repository.add_alias("grocer", "Grocer")

    assert repository.delete_merchant("Grocer") is True
    assert repository.delete_merchant("Grocer") is False
    repository.add_merchant("Bakery")

    assert repository.list_merchants() == (Merchant("Bakery"), Merchant("Shop"))


MERCHANTS = (
    Merchant("Bakery"),
    Merchant("Grocer", frozenset({"grocer", "grocer northside"})),
    Merchant("Åre Café", frozenset({"are cafe"})),
)


def test_replace_merchants_stores_exactly_the_new_list(
    repository: SQLiteMerchantRepository,
) -> None:
    """The old merchants and aliases go. The new list comes back sorted by name."""
    repository.add_merchant("Shop")
    repository.add_merchant("Old Grocer")
    repository.add_alias("grocer", "Old Grocer")

    repository.replace_merchants(tuple(reversed(MERCHANTS)))

    assert repository.list_merchants() == MERCHANTS


def test_replace_merchants_with_an_empty_list_deletes_all(
    repository: SQLiteMerchantRepository,
) -> None:
    """An empty list leaves no merchants."""
    repository.replace_merchants(MERCHANTS)

    repository.replace_merchants(())

    assert repository.list_merchants() == ()


def test_replace_merchants_with_an_alias_of_two_merchants_changes_nothing(
    repository: SQLiteMerchantRepository,
) -> None:
    """A list that fails the domain check is a bug, not a storage failure.

    The first merchants of the list are not kept either.
    """
    repository.replace_merchants(MERCHANTS)

    with pytest.raises(sqlite3.IntegrityError):
        repository.replace_merchants(
            (
                Merchant("Grocer", frozenset({"grocer"})),
                Merchant("Shop", frozenset({"grocer"})),
            )
        )

    assert repository.list_merchants() == MERCHANTS


def test_a_rebuild_of_the_transactions_keeps_the_merchants(
    connection: sqlite3.Connection, repository: SQLiteMerchantRepository
) -> None:
    """The merchants are owner data. Replacing all transactions does not touch them."""
    repository.replace_merchants(MERCHANTS)
    export = IngestedExport(
        sha256="a" * 64,
        name="export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
        source="Revolut CSV",
    )
    transaction = Transaction(
        account="account-a",
        started_on=date(2026, 10, 1),
        description="GROCER 12",
        amount=Decimal("-38.00"),
        identity_key="key-2",
        source_row=SourceRow(sha256="a" * 64, line=2),
    )
    transactions = SQLiteTransactionRepository(connection)
    transactions.add_export(export, (ExportRow(line=2, cells={}),), (transaction,))

    transactions.replace_transactions((transaction,))
    transactions.replace_transactions(())

    assert repository.list_merchants() == MERCHANTS


CALLS: dict[str, Callable[[SQLiteMerchantRepository], object]] = {
    "read the merchants": lambda r: r.list_merchants(),
    "add the merchant": lambda r: r.add_merchant("Grocer"),
    "delete the merchant": lambda r: r.delete_merchant("Grocer"),
    "add the alias": lambda r: r.add_alias("grocer", "Grocer"),
    "remove the alias": lambda r: r.remove_alias("grocer"),
    "replace the merchants": lambda r: r.replace_merchants(MERCHANTS),
}


@pytest.mark.parametrize(("action", "call"), CALLS.items(), ids=list(CALLS))
def test_a_closed_database_raises_storage_error(
    tmp_path: Path, action: str, call: Callable[[SQLiteMerchantRepository], object]
) -> None:
    """Each method on a closed connection raises StorageError from the sqlite3 error."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        repository = SQLiteMerchantRepository(connection)

    with pytest.raises(StorageError, match=f"^cannot {action}: ") as excinfo:
        call(repository)

    assert isinstance(excinfo.value.__cause__, sqlite3.ProgrammingError)


@pytest.mark.parametrize("call", CALLS.values(), ids=list(CALLS))
def test_a_missing_table_is_not_a_storage_error(
    call: Callable[[SQLiteMerchantRepository], object],
) -> None:
    """Each method without the tables raises sqlite3.OperationalError, a bug."""
    connection = sqlite3.connect(":memory:", isolation_level=None)
    try:
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            call(SQLiteMerchantRepository(connection))
    finally:
        connection.close()
