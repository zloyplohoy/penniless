"""Checks for the SQLite merchant repository.

Each test opens a new database file, so it starts with no merchants.
"""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import migrate, open_database
from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
from penniless.adapters.driven.sqlite_storage.migrations import MIGRATIONS
from penniless.domain import (
    Category,
    Kind,
    Merchant,
    MerchantList,
    merchant_key,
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


FOOD = Category("Food", Kind.EXPENSE)

MERCHANT_LIST = MerchantList(
    (
        Category("Eating out", Kind.EXPENSE),
        Category("Food", Kind.EXPENSE),
        Category("Unused", Kind.EXPENSE),
    ),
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


def test_set_category_kind_changes_only_the_kind_of_that_category(
    repository: SQLiteMerchantRepository,
) -> None:
    """The merchants keep the category. An unknown name changes nothing.

    A second add of the category does not change its kind.
    """
    repository.replace_merchant_list(MERCHANT_LIST)

    repository.set_category_kind("Food", Kind.TRANSFER)
    with pytest.raises(UnknownCategoryError):
        repository.set_category_kind("Fod", Kind.INCOME)
    assert repository.add_category(FOOD) is False

    assert repository.merchant_list() == MerchantList(
        (
            Category("Eating out", Kind.EXPENSE),
            Category("Food", Kind.TRANSFER),
            Category("Unused", Kind.EXPENSE),
        ),
        MERCHANT_LIST.merchants,
    )


def test_a_database_with_categories_from_before_the_kinds_is_rejected(
    tmp_path: Path,
) -> None:
    """Nobody stored the kind of such a category, and the migration does not guess."""
    path = tmp_path / "old.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        connection.create_function("merchant_key", 1, merchant_key, deterministic=True)
        migrate(connection, MIGRATIONS[:18])
        connection.execute("INSERT INTO categories (name) VALUES ('Food')")

    with pytest.raises(sqlite3.OperationalError, match="NOT NULL"), open_database(path):
        pass

    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT name FROM categories").fetchall() == [
            ("Food",)
        ]


def test_delete_category_keeps_its_merchants_and_their_aliases(
    repository: SQLiteMerchantRepository,
) -> None:
    """The merchants stay without a category. A second delete finds nothing."""
    repository.replace_merchant_list(MERCHANT_LIST)

    assert repository.delete_category("Food") is True
    assert repository.delete_category("Food") is False

    assert repository.merchant_list() == MerchantList(
        (
            Category("Eating out", Kind.EXPENSE),
            Category("Unused", Kind.EXPENSE),
        ),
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
                (Category("New", Kind.EXPENSE),),
                (Merchant("Shop", frozenset({"shop"}), "New"),),
            )
        )

    assert repository.merchant_list() == MERCHANT_LIST


CALLS: dict[str, Callable[[SQLiteMerchantRepository], object]] = {
    "read the merchant list": lambda r: r.merchant_list(),
    "add the merchant": lambda r: r.add_merchant("Grocer"),
    "delete the merchant": lambda r: r.delete_merchant("Grocer"),
    "add the alias": lambda r: r.add_alias("grocer", "Grocer"),
    "remove the alias": lambda r: r.remove_alias("grocer"),
    "add the category": lambda r: r.add_category(FOOD),
    "set the kind of the category": lambda r: r.set_category_kind("Food", Kind.INCOME),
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
