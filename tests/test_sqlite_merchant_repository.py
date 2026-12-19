"""Checks for the SQLite merchant repository.

Each test opens a new database file, so it starts with no merchants.
"""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import migrate, open_database
from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
from penniless.adapters.driven.sqlite_storage.migrations import MIGRATIONS
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    ExportRow,
    IngestedExport,
    Merchant,
    MerchantList,
    SourceRow,
    Transaction,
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


def test_a_new_database_has_an_empty_merchant_list(
    repository: SQLiteMerchantRepository,
) -> None:
    """A new database has no categories and no merchants."""
    assert repository.merchant_list() == MerchantList()


def test_add_merchant_adds_a_name_one_time(
    repository: SQLiteMerchantRepository,
) -> None:
    """The first add stores the merchant without aliases. The second changes nothing."""
    assert repository.add_merchant("Grocer") is True
    repository.add_alias("grocer", "Grocer")

    assert repository.add_merchant("Grocer") is False
    assert repository.merchant_list().merchants == (
        Merchant("Grocer", frozenset({"grocer"})),
    )


def test_merchant_list_gives_each_merchant_once_with_its_aliases(
    repository: SQLiteMerchantRepository,
) -> None:
    """Each merchant comes once, with all its aliases."""
    for name in ("Grocer", "Bakery", "Cafe"):
        repository.add_merchant(name)
    repository.add_alias("grocer", "Grocer")
    repository.add_alias("grocer northside", "Grocer")
    repository.add_alias("bakery", "Bakery")

    assert repository.merchant_list().merchants == (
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
    assert repository.merchant_list().merchants == (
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


def test_remove_alias_takes_the_key_from_its_merchant(
    repository: SQLiteMerchantRepository,
) -> None:
    """The merchant stays without the alias. A second remove finds nothing."""
    repository.add_merchant("Grocer")
    repository.add_alias("grocer", "Grocer")

    assert repository.remove_alias("grocer") is True
    assert repository.remove_alias("grocer") is False
    assert repository.merchant_list().merchants == (Merchant("Grocer"),)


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


def test_add_category_adds_a_name_one_time(
    repository: SQLiteMerchantRepository,
) -> None:
    """The first add stores the category. The second does not change its merchants."""
    repository.add_merchant("Grocer")
    assert repository.add_category("Food") is True
    repository.set_category("Grocer", "Food")

    assert repository.add_category("Food") is False
    assert repository.merchant_list() == MerchantList(
        frozenset({"Food"}), (Merchant("Grocer", category="Food"),)
    )


def test_set_category_replaces_the_category_or_takes_it_away(
    repository: SQLiteMerchantRepository,
) -> None:
    """A merchant has at most one category. The other merchants keep theirs."""
    repository.replace_merchant_list(MERCHANT_LIST)

    repository.set_category("Grocer", "Unused")
    repository.set_category("Åre Café", None)
    repository.set_category("Bakery", "Food")

    assert repository.merchant_list() == MerchantList(
        MERCHANT_LIST.categories,
        (
            Merchant("Bakery", category="Food"),
            Merchant("Grocer", frozenset({"grocer", "grocer northside"}), "Unused"),
            Merchant("Åre Café", frozenset({"are cafe"})),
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


def test_replace_merchant_list_stores_exactly_the_new_list(
    repository: SQLiteMerchantRepository,
) -> None:
    """The old categories, merchants and aliases go."""
    repository.add_category("Old")
    repository.add_merchant("Shop")
    repository.add_merchant("Old Grocer")
    repository.add_alias("grocer", "Old Grocer")

    repository.replace_merchant_list(MERCHANT_LIST)

    assert repository.merchant_list() == MERCHANT_LIST


def test_replace_merchant_list_with_an_empty_list_deletes_all(
    repository: SQLiteMerchantRepository,
) -> None:
    """An empty list leaves no categories and no merchants."""
    repository.replace_merchant_list(MERCHANT_LIST)

    repository.replace_merchant_list(MerchantList())

    assert repository.merchant_list() == MerchantList()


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


def test_a_rebuild_of_the_transactions_keeps_the_merchant_list(
    connection: sqlite3.Connection, repository: SQLiteMerchantRepository
) -> None:
    """The list is owner data. Replacing all transactions does not touch it."""
    repository.replace_merchant_list(MERCHANT_LIST)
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

    assert repository.merchant_list() == MERCHANT_LIST


def test_a_database_from_before_the_categories_keeps_its_merchants(
    tmp_path: Path,
) -> None:
    """The merchants keep their aliases, and have no category."""
    path = tmp_path / "penniless.sqlite"
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        connection.create_function("merchant_key", 1, merchant_key)
        migrate(connection, MIGRATIONS[:12])
        connection.execute("INSERT INTO merchants (name) VALUES ('Bakery'), ('Grocer')")
        connection.execute(
            """
            INSERT INTO merchant_aliases (merchant_key, merchant_id)
            VALUES ('grocer', 2), ('grocer northside', 2)
            """
        )

    with open_database(path) as connection:
        assert SQLiteMerchantRepository(connection).merchant_list() == MerchantList(
            merchants=(
                Merchant("Bakery"),
                Merchant("Grocer", frozenset({"grocer", "grocer northside"})),
            )
        )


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
