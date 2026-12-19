"""Tests for the merchant service.

The service runs on the SQLite merchant repository and report queries of a new
database file, because only the storage gives the merchant of a transaction.
A stub stands in for the file format: it keeps the merchant list that it
writes, and gives a fixed list or error when it reads.
"""

import io
import re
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
from penniless.adapters.driven.sqlite_storage.report_queries import (
    SQLiteReportQueries,
)
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    Account,
    AccountType,
    IngestedExport,
    Merchant,
    MerchantList,
    SourceRow,
    Transaction,
)
from penniless.ports import (
    CategoryCount,
    InvalidMerchantListError,
    MerchantCount,
    MerchantKeyCount,
    UnknownMerchantError,
)
from penniless.services.merchant_service import (
    AddedAlias,
    MerchantService,
    RemovedAlias,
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
def service(
    connection: sqlite3.Connection, list_format: StubMerchantListFormat
) -> MerchantService:
    """Build the service on the new database and the stub file format."""
    return MerchantService(
        SQLiteMerchantRepository(connection),
        SQLiteReportQueries(connection),
        list_format,
    )


def store(connection: sqlite3.Connection, *descriptions: str) -> None:
    """Store one expense for each description."""
    sha256 = "a" * 64
    lines = range(2, 2 + len(descriptions))
    repository = SQLiteTransactionRepository(connection)
    repository.add_account(Account("account-a", AccountType.REVOLUT))
    repository.add_export(
        IngestedExport(
            sha256=sha256,
            name="export.csv",
            ingested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
            account="account-a",
        ),
        b"export",
        tuple(
            Transaction(
                account="account-a",
                started_on=date(2026, 10, 1),
                description=description,
                amount=Decimal("-10.00"),
                identity_key=f"key-{line}",
                source_row=SourceRow(sha256=sha256, line=line),
            )
            for line, description in zip(lines, descriptions, strict=True)
        ),
        (),
    )


def test_two_keys_aliased_to_one_merchant_count_as_one_merchant(
    connection: sqlite3.Connection, service: MerchantService
) -> None:
    """The merchant has the sum of the counts of its keys.

    The service makes each key from the text, so the owner can give a
    description as the source spells it.
    """
    store(connection, "GROCER 12", "Grocer", "Grocer Northside", "Cafe")
    service.add_merchant("Grocer")

    assert service.add_alias("Grocer", "GROCER 99") == AddedAlias("grocer", None)
    assert service.add_alias("Grocer", "grocer northside") == AddedAlias(
        "grocer northside", None
    )

    assert service.list_merchants() == (MerchantCount("Grocer", None, 2, 3),)
    assert service.list_merchant_keys() == (
        MerchantKeyCount("grocer", "Grocer", 2),
        MerchantKeyCount("cafe", None, 1),
        MerchantKeyCount("grocer northside", "Grocer", 1),
    )


def test_add_merchant_adds_a_name_one_time(service: MerchantService) -> None:
    """The second add of a name changes nothing."""
    assert service.add_merchant("Grocer") is True
    assert service.add_merchant("Grocer") is False
    assert service.list_merchants() == (MerchantCount("Grocer", None, 0, 0),)


def test_add_merchant_rejects_a_name_with_white_space_at_the_end(
    service: MerchantService,
) -> None:
    """The name is checked as for a Merchant, and nothing is stored."""
    with pytest.raises(ValueError, match=r"^name must not start or end with"):
        service.add_merchant("Grocer ")

    assert service.list_merchants() == ()


def test_delete_merchant_deletes_it_one_time(service: MerchantService) -> None:
    """The first delete removes the merchant. The second finds nothing."""
    service.add_merchant("Grocer")

    assert service.delete_merchant("Grocer") is True
    assert service.delete_merchant("Grocer") is False
    assert service.list_merchants() == ()


def test_add_alias_tells_the_merchant_that_the_key_moved_from(
    service: MerchantService,
) -> None:
    """A key has at most one merchant, so it moves."""
    service.add_merchant("Grocer")
    service.add_merchant("Shop")
    service.add_alias("Shop", "grocer")

    assert service.add_alias("Grocer", "Grocer") == AddedAlias("grocer", "Shop")
    assert service.list_merchants() == (
        MerchantCount("Grocer", None, 1, 0),
        MerchantCount("Shop", None, 0, 0),
    )


@pytest.mark.parametrize("text", ["", "***", "ø"])
def test_an_alias_without_a_merchant_key_is_rejected(
    service: MerchantService, text: str
) -> None:
    """A text that gives an empty merchant key cannot be an alias."""
    service.add_merchant("Grocer")

    with pytest.raises(
        ValueError,
        match=re.escape(
            f"alias must have a merchant key that is not empty, got {text!r}"
        ),
    ):
        service.add_alias("Grocer", text)
    with pytest.raises(ValueError, match=r"^alias must have a merchant key"):
        service.remove_alias(text)


def test_add_alias_to_an_unknown_merchant_raises(service: MerchantService) -> None:
    """The error of the repository reaches the caller unchanged."""
    with pytest.raises(UnknownMerchantError):
        service.add_alias("Grocer", "grocer")


def test_remove_alias_makes_the_key_from_the_text(service: MerchantService) -> None:
    """Only the merchant key of the text is removed. The other alias stays."""
    service.add_merchant("Grocer")
    service.add_alias("Grocer", "grocer")
    service.add_alias("Grocer", "grocer northside")

    assert service.remove_alias("GROCER 12") == RemovedAlias("grocer", True)
    assert service.remove_alias("GROCER 12") == RemovedAlias("grocer", False)
    assert service.list_merchants() == (MerchantCount("Grocer", None, 1, 0),)


MERCHANT_LIST = MerchantList(
    frozenset({"Food", "Unused"}),
    (
        Merchant("Bakery"),
        Merchant("Grocer", frozenset({"grocer", "grocer northside"}), "Food"),
    ),
)


def test_export_writes_the_stored_merchant_list(
    service: MerchantService, list_format: StubMerchantListFormat
) -> None:
    """The format gets the stored categories and merchants."""
    service.add_category("Food")
    service.add_category("Unused")
    service.add_merchant("Grocer")
    service.add_merchant("Bakery")
    service.add_alias("Grocer", "grocer")
    service.add_alias("Grocer", "grocer northside")
    service.set_category("Grocer", "Food")
    stream = io.BytesIO()

    assert service.export_merchants(stream) == MERCHANT_LIST
    assert list_format.written == [MERCHANT_LIST]
    assert stream.getvalue() == b"x"


def test_import_replaces_the_stored_list_with_the_list_of_the_file(
    service: MerchantService, list_format: StubMerchantListFormat
) -> None:
    """Categories and merchants that the file does not have are deleted."""
    service.add_category("Old")
    service.add_merchant("Shop")
    list_format.to_read = MERCHANT_LIST

    assert service.import_merchants(io.BytesIO(b"x")) == MERCHANT_LIST
    assert service.list_categories() == (
        CategoryCount("Food", merchants=1, transactions=0),
        CategoryCount("Unused", merchants=0, transactions=0),
    )
    assert service.list_merchants() == (
        MerchantCount("Bakery", None, 0, 0),
        MerchantCount("Grocer", "Food", 2, 0),
    )


def test_a_bad_file_changes_nothing(
    service: MerchantService, list_format: StubMerchantListFormat
) -> None:
    """The error of the format reaches the caller, and the merchants stay."""
    service.add_merchant("Shop")
    error = InvalidMerchantListError("version must be 1 or 2, got 3")
    list_format.to_read = error

    with pytest.raises(InvalidMerchantListError) as excinfo:
        service.import_merchants(io.BytesIO(b"x"))

    assert excinfo.value is error
    assert service.list_merchants() == (MerchantCount("Shop", None, 0, 0),)
