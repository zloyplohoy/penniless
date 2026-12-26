"""Tests for the merchant service.

The service runs on the SQLite merchant repository of a new database file.
A stub stands in for the file format: it keeps the merchant list that it
writes, and gives a fixed list or error when it reads.
"""

import io
import sqlite3
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import BinaryIO

import pytest

from penniless.adapters.driven.sqlite_storage.database import open_database
from penniless.adapters.driven.sqlite_storage.merchant_repository import (
    SQLiteMerchantRepository,
)
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    Account,
    AccountType,
    Category,
    IngestedExport,
    Kind,
    Merchant,
    MerchantList,
    SourceRow,
    Transaction,
)
from penniless.ports import (
    InvalidMerchantListError,
    MerchantExistsError,
    RemovedAlias,
    TooManyCategoriesError,
)
from penniless.services.invalid_input import InvalidInputError
from penniless.services.merchant_service import (
    CategoryKindError,
    MerchantService,
    UnknownMerchantError,
)


class StubMerchantListFormat:
    """Keep the written merchant lists, and give a fixed result when read."""

    def __init__(self) -> None:
        """Start with nothing written and an empty list to read."""
        self.written: list[MerchantList] = []
        self.to_read: MerchantList | InvalidMerchantListError = MerchantList()

    def write(self, merchant_list: MerchantList, stream: BinaryIO) -> None:
        """Keep the merchant list, and write one marker byte to the stream."""
        self.written.append(merchant_list)
        stream.write(b"x")

    def read(self, stream: BinaryIO) -> MerchantList:
        """Read the stream to the end, then give the list or raise the error.

        Raises:
            InvalidMerchantListError: If the test gave an error to read.
        """
        stream.read()
        if isinstance(self.to_read, InvalidMerchantListError):
            raise self.to_read
        return self.to_read


@pytest.fixture
def connection(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a connection to a new database on the current schema."""
    with open_database(tmp_path / "penniless.sqlite") as connection:
        yield connection


@pytest.fixture
def list_format() -> StubMerchantListFormat:
    """Build the stub file format."""
    return StubMerchantListFormat()


@pytest.fixture
def repository(connection: sqlite3.Connection) -> SQLiteMerchantRepository:
    """Build the repository that the service uses."""
    return SQLiteMerchantRepository(connection)


@pytest.fixture
def service(
    connection: sqlite3.Connection,
    repository: SQLiteMerchantRepository,
    list_format: StubMerchantListFormat,
) -> MerchantService:
    """Build the service on the new database and the stub file format."""
    return MerchantService(
        repository, list_format, SQLiteTransactionRepository(connection)
    )


def merchants(repository: SQLiteMerchantRepository) -> tuple[Merchant, ...]:
    """Give the stored merchants."""
    return repository.merchant_list().merchants


def test_add_alias_stores_the_text_as_it_is(
    service: MerchantService, repository: SQLiteMerchantRepository
) -> None:
    """The first alias adds the merchant. A text of a different merchant moves."""
    assert service.add_alias("Grocer", "GROCER 99") is None
    assert service.add_alias("Grocer", "Grocer  Northside") is None
    assert service.add_alias("Shop", "grocer 99") == RemovedAlias("Grocer", False)

    assert merchants(repository) == (
        Merchant("Grocer", frozenset({"Grocer  Northside"})),
        Merchant("Shop", frozenset({"grocer 99"})),
    )


@pytest.mark.parametrize(
    ("name", "alias", "message"),
    [
        ("Grocer ", "grocer", "^name must not start or end with"),
        ("Grocer", " ", "^alias must not be blank, got ' '$"),
    ],
)
def test_add_alias_rejects_a_bad_name_or_alias(
    service: MerchantService,
    repository: SQLiteMerchantRepository,
    name: str,
    alias: str,
    message: str,
) -> None:
    """Both are checked as for a Merchant, and nothing is stored."""
    with pytest.raises(InvalidInputError, match=message):
        service.add_alias(name, alias)

    assert merchants(repository) == ()


def test_remove_alias_and_delete_merchant_find_a_merchant_one_time(
    service: MerchantService, repository: SQLiteMerchantRepository
) -> None:
    """The second call finds nothing."""
    service.add_alias("Grocer", "grocer")
    service.add_alias("Shop", "shop")

    assert service.remove_alias("GROCER") == RemovedAlias("Grocer", True)
    assert service.remove_alias("GROCER") is None
    assert service.delete_merchant("Shop") is True
    assert service.delete_merchant("Shop") is False
    assert merchants(repository) == ()


def store_transactions(connection: sqlite3.Connection, *descriptions: str) -> None:
    """Store one transaction with each description."""
    export = IngestedExport(
        sha256="a" * 64,
        name="export.csv",
        ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        account="account-a",
        period=None,
    )
    transactions = SQLiteTransactionRepository(connection)
    transactions.add_account(Account("account-a", AccountType.REVOLUT))
    with transactions.exclusive_change() as change:
        change.add_export(
            export,
            b"export",
            tuple(
                Transaction(
                    account="account-a",
                    started_on=date(2026, 10, 1),
                    description=description,
                    amount=Decimal("-10.00"),
                    identity_key=f"key-{line}",
                    source_row=SourceRow(export.sha256, line),
                )
                for line, description in enumerate(descriptions, start=2)
            ),
            (),
        )


def test_set_category_stores_an_automatic_merchant(
    connection: sqlite3.Connection,
    service: MerchantService,
    repository: SQLiteMerchantRepository,
) -> None:
    """The merchant gets the name that the app shows, whatever case is given.

    To take the category from an automatic merchant stores nothing.
    """
    store_transactions(connection, "Spotify", "Kiosk")
    service.add_category("Music", Kind.EXPENSE)

    service.set_category("Kiosk", None)
    service.set_category("SPOTIFY", "Music")

    assert merchants(repository) == (
        Merchant("Spotify", frozenset({"Spotify"}), "Music"),
    )


def test_set_category_rejects_a_name_that_no_merchant_has(
    connection: sqlite3.Connection,
    service: MerchantService,
    repository: SQLiteMerchantRepository,
) -> None:
    """A spelling mistake adds no merchant.

    "Kiosk" is no merchant either, because the description has an alias.
    """
    store_transactions(connection, "Kiosk")
    service.add_category("Food", Kind.EXPENSE)
    service.add_alias("Corner Shop", "Kiosk")
    before = merchants(repository)

    for name in ("Corner Shp", "Kiosk"):
        with pytest.raises(UnknownMerchantError) as excinfo:
            service.set_category(name, "Food")
        assert excinfo.value.name == name

    assert merchants(repository) == before


def test_merchant_gives_the_merchant_that_has_the_name(
    connection: sqlite3.Connection, service: MerchantService
) -> None:
    """Case and extra spaces do not matter, and automatic merchants count.

    "Corner Shop" is also an alias of a different merchant, but the name wins.
    """
    store_transactions(connection, "Spotify  AB", "Kiosk")
    service.add_category("Food", Kind.EXPENSE)
    service.add_alias("Corner Shop", "Kiosk")
    service.set_category("corner shop", "Food")
    service.add_alias("Kiosk Group", "corner  SHOP")

    assert service.merchant(" spotify ab") == Merchant("Spotify AB")
    assert service.merchant("CORNER  shop") == Merchant(
        "Corner Shop", frozenset({"Kiosk"}), "Food"
    )
    assert service.merchant("kiosk group") == Merchant(
        "Kiosk Group", frozenset({"corner  SHOP"})
    )


def test_merchant_rejects_a_name_that_no_merchant_has(
    connection: sqlite3.Connection, service: MerchantService
) -> None:
    """A description with an alias names no merchant."""
    store_transactions(connection, "Kiosk")
    service.add_alias("Corner Shop", "Kiosk")

    for name in ("Corner Shp", "Kiosk"):
        with pytest.raises(UnknownMerchantError) as excinfo:
            service.merchant(name)
        assert excinfo.value.name == name


def test_rename_merchant_keeps_its_aliases_category_and_transactions(
    connection: sqlite3.Connection,
    service: MerchantService,
    repository: SQLiteMerchantRepository,
) -> None:
    """A transaction that the merchant has only by its old name stays with it.

    The old name then becomes an alias. A name that no transaction has as its
    description leaves nothing behind.
    """
    store_transactions(connection, "COOP", "Coop Northside")
    service.add_category("Food", Kind.EXPENSE)
    service.add_alias("Coop", "Coop Northside")
    service.set_category("Coop", "Food")

    service.rename_merchant("coop", "Grocr")
    service.rename_merchant("Grocr", "Grocer")

    grocer = Merchant("Grocer", frozenset({"Coop", "Coop Northside"}), "Food")
    assert merchants(repository) == (grocer,)
    assert repository.merchant_list().merchants_of(["COOP", "Coop Northside"]) == (
        grocer,
        grocer,
    )


def test_rename_merchant_does_not_take_an_alias_of_a_different_merchant(
    connection: sqlite3.Connection,
    service: MerchantService,
    repository: SQLiteMerchantRepository,
) -> None:
    """The transactions named Coop belong to Corner Shop before and after."""
    store_transactions(connection, "Coop")
    service.add_alias("Coop", "Coop Northside")
    service.add_alias("Corner Shop", "Coop")

    service.rename_merchant("Coop", "Grocer")

    assert merchants(repository) == (
        Merchant("Corner Shop", frozenset({"Coop"})),
        Merchant("Grocer", frozenset({"Coop Northside"})),
    )


def test_rename_merchant_stores_an_automatic_merchant(
    connection: sqlite3.Connection,
    service: MerchantService,
    repository: SQLiteMerchantRepository,
) -> None:
    """Its description becomes the alias of the new merchant."""
    store_transactions(connection, "SPOTIFY 123")

    service.rename_merchant("spotify 123", "Spotify")

    assert merchants(repository) == (Merchant("Spotify", frozenset({"SPOTIFY 123"})),)


def test_rename_merchant_can_change_only_the_case(
    service: MerchantService, repository: SQLiteMerchantRepository
) -> None:
    """The merchant itself does not block its new name."""
    service.add_alias("grocer", "Northside")

    service.rename_merchant("grocer", "Grocer")

    assert merchants(repository) == (Merchant("Grocer", frozenset({"Northside"})),)


def test_rename_merchant_rejects_a_bad_or_unknown_or_used_name(
    connection: sqlite3.Connection,
    service: MerchantService,
    repository: SQLiteMerchantRepository,
) -> None:
    """Nothing changes, also for an automatic merchant."""
    store_transactions(connection, "Kiosk")
    service.add_alias("Grocer", "grocer 12")
    service.add_alias("Shop", "shop 12")
    before = merchants(repository)

    with pytest.raises(InvalidInputError, match="must not be blank"):
        service.rename_merchant("Shop", " ")
    with pytest.raises(UnknownMerchantError) as unknown:
        service.rename_merchant("Shp", "Store")
    assert unknown.value.name == "Shp"
    for name in ("Shop", "Kiosk"):
        with pytest.raises(MerchantExistsError) as used:
            service.rename_merchant(name, "GROCER")
        assert used.value.name == "GROCER"

    assert merchants(repository) == before


def test_add_category_does_not_change_the_kind_of_a_stored_category(
    service: MerchantService, repository: SQLiteMerchantRepository
) -> None:
    """The same kind again changes nothing. A different kind is an error."""
    assert service.add_category("Salary", Kind.INCOME) is True
    assert service.add_category("Salary", Kind.INCOME) is False
    with pytest.raises(CategoryKindError) as excinfo:
        service.add_category("Salary", Kind.EXPENSE)

    assert excinfo.value.stored == Category("Salary", Kind.INCOME)
    assert excinfo.value.kind is Kind.EXPENSE
    assert repository.merchant_list().categories == (Category("Salary", Kind.INCOME),)


MERCHANT_LIST = MerchantList(
    (
        Category("Food", Kind.EXPENSE),
        Category("Unused", Kind.EXPENSE),
    ),
    (
        Merchant("Bakery", frozenset({"bakery"})),
        Merchant("Grocer", frozenset({"grocer", "grocer northside"}), "Food"),
    ),
)


def test_export_writes_the_stored_merchant_list(
    service: MerchantService, list_format: StubMerchantListFormat
) -> None:
    """The format gets the stored categories and merchants."""
    service.add_category("Food", Kind.EXPENSE)
    service.add_category("Unused", Kind.EXPENSE)
    service.add_alias("Bakery", "bakery")
    service.add_alias("Grocer", "grocer")
    service.add_alias("Grocer", "grocer northside")
    service.set_category("Grocer", "Food")
    stream = io.BytesIO()

    assert service.export_merchants(stream) == MERCHANT_LIST
    assert list_format.written == [MERCHANT_LIST]
    assert stream.getvalue() == b"x"


def test_import_replaces_the_stored_list_with_the_list_of_the_file(
    service: MerchantService,
    list_format: StubMerchantListFormat,
    repository: SQLiteMerchantRepository,
) -> None:
    """Categories and merchants that the file does not have are deleted."""
    service.add_category("Old", Kind.EXPENSE)
    service.add_alias("Shop", "shop")
    list_format.to_read = MERCHANT_LIST

    assert service.import_merchants(io.BytesIO(b"x")) == MERCHANT_LIST
    assert repository.merchant_list() == MERCHANT_LIST


def test_a_bad_file_changes_nothing(
    service: MerchantService,
    list_format: StubMerchantListFormat,
    repository: SQLiteMerchantRepository,
) -> None:
    """The error of the format reaches the caller, and the merchants stay."""
    service.add_alias("Shop", "shop")
    error = InvalidMerchantListError("version must be 1 or 2, got 3")
    list_format.to_read = error

    with pytest.raises(InvalidMerchantListError) as excinfo:
        service.import_merchants(io.BytesIO(b"x"))

    assert excinfo.value is error
    assert merchants(repository) == (Merchant("Shop", frozenset({"shop"})),)


def test_import_accepts_a_list_only_if_there_is_space_for_its_categories(
    service: MerchantService,
    repository: SQLiteMerchantRepository,
    list_format: StubMerchantListFormat,
) -> None:
    """A list with 15 categories replaces the stored one. One with 16 does not."""
    full, too_long = (
        MerchantList(
            tuple(Category(f"Category {n:02}", Kind.EXPENSE) for n in range(count))
        )
        for count in (15, 16)
    )
    list_format.to_read = full
    service.import_merchants(io.BytesIO(b"x"))

    list_format.to_read = too_long
    with pytest.raises(InvalidMerchantListError) as excinfo:
        service.import_merchants(io.BytesIO(b"x"))

    assert str(excinfo.value) == (
        "merchant list must have 15 categories or fewer, got 16"
    )
    assert repository.merchant_list() == full


def test_a_stored_list_with_too_many_categories_can_still_be_read_and_made_smaller(
    service: MerchantService, repository: SQLiteMerchantRepository
) -> None:
    """The owner can have such a list from before the limit."""
    repository.replace_merchant_list(
        MerchantList(tuple(Category(f"Category {n}", Kind.EXPENSE) for n in range(17)))
    )

    assert len(repository.merchant_list().categories) == 17
    assert service.delete_category("Category 0") is True
    with pytest.raises(TooManyCategoriesError):
        service.add_category("Food", Kind.EXPENSE)
