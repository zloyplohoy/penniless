"""Checks for the SQLite merchant repository.

Each test opens a new database file, so it starts with no merchants.
"""

import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import open_database
from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
from penniless.domain import (
    Category,
    Kind,
    Merchant,
    MerchantList,
)
from penniless.ports import RemovedAlias, StorageError, UnknownCategoryError


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a connection to a new database on the current schema."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        yield connection


@pytest.fixture
def repository(connection: sqlite3.Connection) -> SQLiteMerchantRepository:
    """Build a repository on the new database."""
    return SQLiteMerchantRepository(connection)


def test_add_alias_again_to_the_same_merchant_changes_nothing(
    repository: SQLiteMerchantRepository,
) -> None:
    """A different case of the name and the alias is the same name and alias.

    Case and spaces are ignored in all letters, not only in a to z.
    """
    assert repository.add_alias("ÅRE CAFÉ 12", "Åre") is None

    assert repository.add_alias("åre  café 12", "åre") is None
    assert repository.merchant_list().merchants == (
        Merchant("Åre", frozenset({"ÅRE CAFÉ 12"})),
    )


def test_an_alias_moves_and_its_old_merchant_goes_with_the_last_one(
    repository: SQLiteMerchantRepository,
) -> None:
    """The merchant stays while it has a different alias."""
    repository.add_alias("Kiosk A", "Shop")
    repository.add_alias("Kiosk B", "Shop")

    assert repository.add_alias("KIOSK A", "Kiosk") == RemovedAlias("Shop", False)
    assert repository.add_alias("KIOSK B", "Kiosk") == RemovedAlias("Shop", True)
    assert repository.merchant_list().merchants == (
        Merchant("Kiosk", frozenset({"KIOSK A", "KIOSK B"})),
    )


def test_remove_alias_deletes_a_merchant_with_its_last_alias(
    repository: SQLiteMerchantRepository,
) -> None:
    """A second removal of an alias finds nothing."""
    repository.add_alias("Grocer 1", "Grocer")
    repository.add_alias("Grocer 2", "Grocer")

    assert repository.remove_alias("GROCER 1") == RemovedAlias("Grocer", False)
    assert repository.remove_alias("GROCER 1") is None
    assert repository.remove_alias("GROCER 2") == RemovedAlias("Grocer", True)
    assert repository.merchant_list() == MerchantList()


def test_delete_merchant_deletes_its_aliases(
    repository: SQLiteMerchantRepository,
) -> None:
    """A merchant added after the delete does not get the aliases of the deleted one."""
    repository.add_alias("shop", "Shop")
    repository.add_alias("grocer", "Grocer")

    assert repository.delete_merchant("GROCER") is True
    assert repository.delete_merchant("Grocer") is False
    repository.add_alias("bakery", "Bakery")

    assert repository.merchant_list().merchants == (
        Merchant("Bakery", frozenset({"bakery"})),
        Merchant("Shop", frozenset({"shop"})),
    )


FOOD = Category("Food", Kind.EXPENSE)

MERCHANT_LIST = MerchantList(
    (
        Category("Eating out", Kind.EXPENSE),
        Category("Food", Kind.EXPENSE),
        Category("Unused", Kind.EXPENSE),
    ),
    (
        Merchant("Bakery", frozenset({"bakery"})),
        Merchant("Grocer", frozenset({"grocer", "GROCER Northside 12"}), "Food"),
        Merchant("Åre Café", frozenset({"ÅRE CAFÉ"}), "Eating out"),
    ),
)


def test_set_category_with_an_unknown_category_changes_nothing(
    repository: SQLiteMerchantRepository,
) -> None:
    """The stored merchant keeps its category, and no new merchant is stored."""
    repository.replace_merchant_list(MERCHANT_LIST)

    for merchant in ("Grocer", "Kiosk"):
        with pytest.raises(UnknownCategoryError) as excinfo:
            repository.set_category(merchant, "Fod")
        assert excinfo.value.name == "Fod"

    assert repository.merchant_list() == MERCHANT_LIST


def test_set_category_stores_a_merchant_that_is_not_stored(
    repository: SQLiteMerchantRepository,
) -> None:
    """The name is its alias. Without a category, there is nothing to store."""
    repository.add_category(FOOD)

    repository.set_category("Kiosk", None)
    assert repository.merchant_list().merchants == ()
    repository.set_category("Kiosk", "Food")
    repository.set_category("KIOSK", "Food")

    assert repository.merchant_list().merchants == (
        Merchant("Kiosk", frozenset({"Kiosk"}), "Food"),
    )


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
            Merchant("Bakery", frozenset({"bakery"})),
            Merchant("Grocer", frozenset({"grocer", "GROCER Northside 12"})),
            Merchant("Åre Café", frozenset({"ÅRE CAFÉ"}), "Eating out"),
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
    "delete the merchant": lambda r: r.delete_merchant("Grocer"),
    "add the alias": lambda r: r.add_alias("grocer", "Grocer"),
    "rename the merchant": lambda r: r.rename_merchant("Grocer", "Shop", None),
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


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda r: r.add_alias("kiosk", "Kiosk"), id="add-alias"),
        pytest.param(lambda r: r.set_category("Grocer", None), id="set-category"),
        pytest.param(
            lambda r: r.rename_merchant("Grocer", "Shop", None), id="rename-merchant"
        ),
    ],
)
def test_a_change_waits_for_a_change_on_a_different_connection(
    tmp_path: Path, change: Callable[[SQLiteMerchantRepository], object]
) -> None:
    """These changes read before they write.

    SQLite does not wait if a database transaction that has read asks for the
    write lock. It then fails at once.
    """
    path = tmp_path / "penniless.sqlite"
    with open_database(path) as connection:
        repository = SQLiteMerchantRepository(connection)
        repository.replace_merchant_list(MERCHANT_LIST)
        with closing(
            sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        ) as other:
            other.execute("BEGIN IMMEDIATE")
            other.execute(
                "INSERT INTO categories (name, kind) VALUES ('New', 'income')"
            )
            commit = threading.Timer(0.1, other.execute, ["COMMIT"])
            commit.start()
            try:
                change(repository)
            finally:
                commit.join()

        assert Category("New", Kind.INCOME) in repository.merchant_list().categories


def test_the_merchant_list_can_be_read_during_a_change(tmp_path: Path) -> None:
    """The read does not take the write lock. It gives the list before the change."""
    path = tmp_path / "penniless.sqlite"
    with open_database(path) as connection, open_database(path) as other:
        connection.execute("PRAGMA busy_timeout = 0")
        repository = SQLiteMerchantRepository(connection)
        repository.replace_merchant_list(MERCHANT_LIST)
        other.execute("BEGIN IMMEDIATE")
        other.execute("DELETE FROM merchants")

        assert repository.merchant_list() == MERCHANT_LIST
