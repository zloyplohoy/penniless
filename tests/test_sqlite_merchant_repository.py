"""Checks for the SQLite merchant repository.

Each test opens a new database file, so it starts with no merchants.
"""

import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import open_database
from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
from penniless.domain import (
    Merchant,
    MerchantList,
)
from penniless.ports import StorageError, UnknownCategoryError, UnknownMerchantError


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a connection to a new database on the current schema."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        yield connection


@pytest.fixture
def repository(connection: sqlite3.Connection) -> SQLiteMerchantRepository:
    """Build a repository on the new database."""
    return SQLiteMerchantRepository(connection)


def test_add_alias_again_to_the_same_merchant_moves_nothing(
    repository: SQLiteMerchantRepository,
) -> None:
    """The merchant keeps the alias, and no different merchant had it."""
    repository.add_merchant("Grocer")
    repository.add_alias("grocer", "Grocer")

    assert repository.add_alias("grocer", "Grocer") is None
    assert repository.merchant_list().merchants == (
        Merchant("Grocer", frozenset({"grocer"})),
    )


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
    assert repository.merchant_list().merchants == (
        Merchant("Grocer", frozenset({"grocer"})),
    )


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

    assert repository.merchant_list().merchants == (
        Merchant("Bakery"),
        Merchant("Shop"),
    )


MERCHANT_LIST = MerchantList(
    frozenset({"Eating out", "Food", "Unused"}),
    (
        Merchant("Bakery"),
        Merchant("Grocer", frozenset({"grocer", "grocer northside"}), "Food"),
        Merchant("Åre Café", frozenset({"are cafe"}), "Eating out"),
    ),
)


def test_set_category_with_an_unknown_name_changes_nothing(
    repository: SQLiteMerchantRepository,
) -> None:
    """The error names the unknown merchant or category. Each merchant stays as it was.

    An unknown category does not take the old category from the merchant.
    """
    repository.replace_merchant_list(MERCHANT_LIST)

    with pytest.raises(UnknownMerchantError) as unknown_merchant:
        repository.set_category("Grocery", "Food")
    with pytest.raises(UnknownCategoryError) as unknown_category:
        repository.set_category("Grocer", "Fod")

    assert unknown_merchant.value.name == "Grocery"
    assert unknown_category.value.name == "Fod"
    assert repository.merchant_list() == MERCHANT_LIST


def test_delete_category_keeps_its_merchants_and_their_aliases(
    repository: SQLiteMerchantRepository,
) -> None:
    """The merchants stay without a category. A second delete finds nothing."""
    repository.replace_merchant_list(MERCHANT_LIST)

    assert repository.delete_category("Food") is True
    assert repository.delete_category("Food") is False

    assert repository.merchant_list() == MerchantList(
        frozenset({"Eating out", "Unused"}),
        (
            Merchant("Bakery"),
            Merchant("Grocer", frozenset({"grocer", "grocer northside"})),
            Merchant("Åre Café", frozenset({"are cafe"}), "Eating out"),
        ),
    )


def test_replace_merchant_list_that_fails_in_the_middle_changes_nothing(
    connection: sqlite3.Connection, repository: SQLiteMerchantRepository
) -> None:
    """The old list stays, and nothing of the new list is kept.

    A trigger rejects the first alias, after the new category and the new
    merchant are stored.
    """
    repository.replace_merchant_list(MERCHANT_LIST)

    connection.execute(
        """
        CREATE TEMP TRIGGER reject_aliases BEFORE INSERT ON merchant_aliases
        BEGIN
            SELECT raise(ABORT, 'rejected');
        END
        """
    )

    with pytest.raises(sqlite3.IntegrityError, match="rejected"):
        repository.replace_merchant_list(
            MerchantList(
                frozenset({"New"}), (Merchant("Shop", frozenset({"shop"}), "New"),)
            )
        )

    assert repository.merchant_list() == MERCHANT_LIST


CALLS: dict[str, Callable[[SQLiteMerchantRepository], object]] = {
    "read the merchant list": lambda r: r.merchant_list(),
    "add the merchant": lambda r: r.add_merchant("Grocer"),
    "delete the merchant": lambda r: r.delete_merchant("Grocer"),
    "add the alias": lambda r: r.add_alias("grocer", "Grocer"),
    "remove the alias": lambda r: r.remove_alias("grocer"),
    "add the category": lambda r: r.add_category("Food"),
    "delete the category": lambda r: r.delete_category("Food"),
    "set the category": lambda r: r.set_category("Grocer", "Food"),
    "replace the merchant list": lambda r: r.replace_merchant_list(MERCHANT_LIST),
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
