"""Tests for the ingest service.

The tests use a stub for the ExportReader port and the SQLite adapter on a
database in memory for the TransactionRepository port. They read no files.
"""

import io
import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import BinaryIO

import pytest

from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    ExportRow,
    IngestedExport,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ports import (
    InvalidExportError,
    StorageError,
    StoredCounts,
    TransactionRepository,
)
from penniless.services.ingest_service import IngestService, UnknownAccountError

ACCOUNT = "revolut-a"
NAME = "revolut-export.csv"
NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
SHA256_OF_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
ROW = ExportRow(line=2, cells={"Description": "Pizza Place", "Amount": "-237.00"})


def make_transaction(identity_key: str = "key-1") -> Transaction:
    """Build one valid transaction. Tests give a key and change single fields.

    The source is ROW of an export with the sha256 "a" * 64.
    """
    return Transaction(
        account=ACCOUNT,
        started_on=date(2026, 10, 1),
        description="Pizza Place",
        amount=Decimal("-237.00"),
        identity_key=identity_key,
        source_row=SourceRow(sha256="a" * 64, line=ROW.line),
    )


class StubExportReader:
    """Give fixed rows and transactions or raise a fixed error, and record each call.

    This class implements the `ExportReader` port. A test sets `given_rows`,
    `given_transactions` or an error before it calls the service. The stub
    recognizes an export that starts with its prefix. It records the bytes of
    the export, but does not parse them. As the port tells, the source row of
    each transaction it gives has the sha256 of the export that it gets. The
    line of the source stays as the test set it.
    """

    def __init__(self, source: str = "Stub CSV", prefix: bytes = b"") -> None:
        """Make a stub that gives ROW and no transactions.

        Args:
            source: The name of the source.
            prefix: The first bytes of each export that the stub recognizes.
                The default recognizes each export.
        """
        self.source = source
        self.prefix = prefix
        self.given_rows: tuple[ExportRow, ...] = (ROW,)
        self.given_transactions: tuple[Transaction, ...] = ()
        self.rows_error: InvalidExportError | None = None
        self.transactions_error: InvalidExportError | None = None
        self.received_exports: list[bytes] = []
        self.received_rows: list[tuple[tuple[ExportRow, ...], IngestedExport]] = []

    def recognizes(self, export: BinaryIO) -> bool:
        """Tell if the export starts with the prefix of the stub.

        Args:
            export: The export. The stub reads only the length of its prefix.

        Returns:
            True if the export starts with the prefix.
        """
        return export.read(len(self.prefix)) == self.prefix

    def rows(self, export: BinaryIO) -> tuple[ExportRow, ...]:
        """Record the bytes. Then raise the rows error, if set, or give the rows.

        Args:
            export: The export. The stub reads it and records its bytes.

        Returns:
            The rows that the test set.

        Raises:
            InvalidExportError: If the test set a rows error.
        """
        self.received_exports.append(export.read())
        if self.rows_error is not None:
            raise self.rows_error
        return self.given_rows

    def transactions(
        self, rows: tuple[ExportRow, ...], export: IngestedExport
    ) -> tuple[Transaction, ...]:
        """Record the call. Then raise the error, if set, or give the transactions.

        Args:
            rows: The rows. The stub only records them.
            export: The export of the rows. The stub only records it.

        Returns:
            The transactions that the test set, each with a source in the
            export.

        Raises:
            InvalidExportError: If the test set a transactions error.
        """
        self.received_rows.append((rows, export))
        if self.transactions_error is not None:
            raise self.transactions_error
        return tuple(
            replace(t, source_row=replace(t.source_row, sha256=export.sha256))
            for t in self.given_transactions
        )


@pytest.fixture
def reader() -> StubExportReader:
    """Build a stub export reader that gives no transactions."""
    return StubExportReader()


@pytest.fixture
def repository(connection: sqlite3.Connection) -> TransactionRepository:
    """Build a SQLite repository that has only the registered accounts.

    The accounts are ACCOUNT and "seb-credit".
    """
    repository = SQLiteTransactionRepository(connection)
    repository.add_account(ACCOUNT)
    repository.add_account("seb-credit")
    return repository


@pytest.fixture
def service(
    reader: StubExportReader, repository: TransactionRepository
) -> IngestService:
    """Build the service with the stub reader, the repository and a clock.

    The clock always gives NOW.
    """
    return IngestService((reader,), repository, lambda: NOW)


def test_stores_the_transactions_and_reports_how_many(
    service: IngestService,
    reader: StubExportReader,
    repository: TransactionRepository,
) -> None:
    """The service stores the transactions in order and counts them."""
    first = make_transaction("key-1")
    second = replace(make_transaction("key-2"), description="Coffee")
    reader.given_transactions = (first, second)

    report = service.ingest(io.BytesIO(), NAME, ACCOUNT)

    assert repository.list_all() == (first, second)
    assert (report.inserted, report.updated, report.skipped) == (2, 0, 0)


def test_gives_the_bytes_then_the_rows_and_the_export_to_the_reader(
    service: IngestService, reader: StubExportReader
) -> None:
    """The export reader splits all bytes of the export into rows, once.

    Then it converts those rows, with the export that the service registers,
    once. The export has the hash of the bytes and the account.
    """
    reader.given_rows = (ROW,)

    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert reader.received_exports == [b"abc"]
    assert reader.received_rows == [
        (
            (ROW,),
            IngestedExport(
                sha256=SHA256_OF_ABC,
                name=NAME,
                ingested_at=NOW,
                account=ACCOUNT,
                source="Stub CSV",
            ),
        )
    ]


def test_registers_the_export_with_its_hash_name_time_and_account(
    service: IngestService, repository: TransactionRepository
) -> None:
    """The register gets the hash of the bytes, the name, the time and the account."""
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert repository.list_exports() == (
        IngestedExport(
            sha256=SHA256_OF_ABC,
            name=NAME,
            ingested_at=NOW,
            account=ACCOUNT,
            source="Stub CSV",
        ),
    )


def test_stores_the_rows_of_the_export(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The repository gets all rows that the export reader gives, with the export."""
    other = ExportRow(line=3, cells={"Description": "Coffee", "Amount": "-35.00"})
    reader.given_rows = (ROW, other)

    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert repository.list_rows(SHA256_OF_ABC) == (ROW, other)


def test_stores_each_transaction_with_its_source_row(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The source of each stored transaction is a row of the ingested export.

    The export is identified by the SHA-256 hash of its bytes.
    """
    reader.given_transactions = (make_transaction(),)

    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    (stored,) = repository.list_all()
    assert stored.source_row == SourceRow(sha256=SHA256_OF_ABC, line=ROW.line)


def test_registers_an_export_without_transactions(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """An export with no transactions, for example only a header, is registered."""
    reader.given_transactions = ()

    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert [export.sha256 for export in repository.list_exports()] == [SHA256_OF_ABC]


def test_the_same_export_again_inserts_nothing(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """A second ingest of the same export skips each transaction."""
    reader.given_transactions = (make_transaction("key-1"), make_transaction("key-2"))
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    report = service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert (report.inserted, report.updated, report.skipped) == (0, 0, 2)
    assert len(repository.list_all()) == 2


def test_an_overlapping_export_inserts_only_its_new_transactions(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The transactions of the overlap are skipped. Only the others are new."""
    reader.given_transactions = (make_transaction("key-1"), make_transaction("key-2"))
    service.ingest(io.BytesIO(b"first"), NAME, ACCOUNT)
    reader.given_transactions = (make_transaction("key-2"), make_transaction("key-3"))

    report = service.ingest(io.BytesIO(b"overlapping"), NAME, ACCOUNT)

    assert (report.inserted, report.updated, report.skipped) == (1, 0, 1)
    assert len(repository.list_all()) == 3


def test_a_changed_description_updates_the_stored_transaction(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """A later export with a new description changes the stored transaction."""
    reader.given_transactions = (make_transaction(),)
    service.ingest(io.BytesIO(b"first"), NAME, ACCOUNT)
    renamed = replace(make_transaction(), description="Pizza Place AB")
    reader.given_transactions = (renamed,)

    report = service.ingest(io.BytesIO(b"later"), NAME, ACCOUNT)

    assert (report.inserted, report.updated, report.skipped) == (0, 1, 0)
    assert repository.list_all() == (renamed,)


def test_reports_the_total_of_the_export(
    service: IngestService, reader: StubExportReader
) -> None:
    """The total is the exact sum of the amounts of all transactions in the export."""
    payment = make_transaction("key-1")
    top_up = replace(
        make_transaction("key-2"), description="Top-up", amount=Decimal("5000.00")
    )
    reader.given_transactions = (payment, top_up)

    report = service.ingest(io.BytesIO(), NAME, ACCOUNT)

    assert report.total == Decimal("4763.00")


def test_total_of_an_empty_export_is_a_decimal_zero(
    service: IngestService, reader: StubExportReader
) -> None:
    """An export without transactions gives a total of Decimal zero, not the int 0.

    Decimal(0) == 0 is True, so only the type check finds an int total.
    """
    reader.given_transactions = ()

    report = service.ingest(io.BytesIO(), NAME, ACCOUNT)

    assert report.total == Decimal(0)
    assert type(report.total) is Decimal


def test_ingest_of_an_account_that_is_not_registered_reads_and_stores_nothing(
    service: IngestService,
    reader: StubExportReader,
    repository: TransactionRepository,
) -> None:
    """A misspelled account does not make a second account for the same money.

    The error names the account and gives the registered accounts.
    """
    reader.given_transactions = (make_transaction(),)

    with pytest.raises(UnknownAccountError) as excinfo:
        service.ingest(io.BytesIO(b"abc"), NAME, "revolut-b")

    assert str(excinfo.value) == (
        "account must be a registered account, got 'revolut-b'"
    )
    assert excinfo.value.account == "revolut-b"
    assert excinfo.value.registered == (ACCOUNT, "seb-credit")
    assert reader.received_exports == []
    assert repository.list_exports() == ()
    assert repository.list_all() == ()


def test_add_account_registers_the_account_one_time(
    service: IngestService, repository: TransactionRepository
) -> None:
    """The service tells if the account is new. A second add changes nothing."""
    added = [service.add_account("seb-debit") for _ in range(2)]

    assert added == [True, False]
    assert repository.list_accounts() == (ACCOUNT, "seb-credit", "seb-debit")


@pytest.mark.parametrize("account", ["", "  "])
def test_add_account_rejects_a_blank_account(
    service: IngestService, repository: TransactionRepository, account: str
) -> None:
    """A blank name is not an account. The service registers nothing."""
    with pytest.raises(ValueError, match=r"account must not be blank, got"):
        service.add_account(account)

    assert repository.list_accounts() == (ACCOUNT, "seb-credit")


BAD_EXPORT_STEPS = pytest.mark.parametrize(
    "step", ["rows_error", "transactions_error"], ids=["rows", "transactions"]
)


@BAD_EXPORT_STEPS
def test_bad_export_error_reaches_the_caller_unchanged(
    service: IngestService, reader: StubExportReader, step: str
) -> None:
    """The service does not catch, replace or wrap the error of the export reader."""
    error = InvalidExportError("Revolut CSV", "Amount must not be empty", line=3)
    setattr(reader, step, error)

    with pytest.raises(InvalidExportError) as excinfo:
        service.ingest(io.BytesIO(), NAME, ACCOUNT)

    assert excinfo.value is error


@BAD_EXPORT_STEPS
def test_bad_export_stores_nothing(
    service: IngestService,
    reader: StubExportReader,
    repository: TransactionRepository,
    step: str,
) -> None:
    """A bad export stores no transactions and does not go in the register."""
    reader.given_rows = (ROW,)
    error = InvalidExportError("Revolut CSV", "Amount must not be empty", line=3)
    setattr(reader, step, error)

    with pytest.raises(InvalidExportError):
        service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert repository.list_all() == ()
    assert repository.list_exports() == ()


REVOLUT = "Revolut CSV"
SEB_DEBIT = "SEB debit CSV"


def two_readers() -> tuple[StubExportReader, StubExportReader]:
    """Build a stub for each of two sources. Each one recognizes its own prefix."""
    return (
        StubExportReader(REVOLUT, prefix=b"Type,"),
        StubExportReader(SEB_DEBIT, prefix=b"Booking date;"),
    )


def test_ingest_uses_the_export_reader_that_recognizes_the_export(
    repository: TransactionRepository,
) -> None:
    """Only the export reader that recognizes the export reads it.

    The register keeps the source of that export reader.
    """
    revolut, seb_debit = two_readers()
    service = IngestService((revolut, seb_debit), repository, lambda: NOW)

    service.ingest(io.BytesIO(b"Booking date;Amount"), NAME, ACCOUNT)

    assert revolut.received_exports == []
    assert seb_debit.received_exports == [b"Booking date;Amount"]
    assert [export.source for export in repository.list_exports()] == [SEB_DEBIT]


def test_ingest_of_an_export_that_no_reader_recognizes_names_the_sources(
    repository: TransactionRepository,
) -> None:
    """The error tells that the source is unknown, and names the known sources.

    The export does not go in the register.
    """
    service = IngestService(two_readers(), repository, lambda: NOW)

    with pytest.raises(InvalidExportError) as excinfo:
        service.ingest(io.BytesIO(b"PK\x03\x04"), NAME, ACCOUNT)

    assert excinfo.value.source == "Unknown source"
    assert excinfo.value.line is None
    assert excinfo.value.problem == (
        "export must be from one of the sources Revolut CSV, SEB debit CSV,"
        " got none of them"
    )
    assert repository.list_exports() == ()


def test_ingest_of_an_export_that_two_readers_recognize_is_a_bug(
    repository: TransactionRepository,
) -> None:
    """Two export readers that recognize the same export is a bug, not a bad export."""
    readers = (StubExportReader(REVOLUT), StubExportReader(SEB_DEBIT))
    service = IngestService(readers, repository, lambda: NOW)

    with pytest.raises(RuntimeError, match="Revolut CSV, SEB debit CSV"):
        service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert repository.list_exports() == ()


def test_two_readers_with_the_same_source_are_rejected(
    repository: TransactionRepository,
) -> None:
    """Each source has one export reader. The error names the repeated source."""
    readers = (StubExportReader(REVOLUT), StubExportReader(REVOLUT))

    with pytest.raises(ValueError, match="Revolut CSV"):
        IngestService(readers, repository, lambda: NOW)


def make_export(sha256: str, account: str, source: str = "Stub CSV") -> IngestedExport:
    """Build one ingested export with the given sha256, account and source."""
    return IngestedExport(
        sha256=sha256,
        name=NAME,
        ingested_at=NOW,
        account=account,
        source=source,
    )


def test_rebuild_converts_the_stored_rows_of_each_export_with_that_export(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """Each export gives its own stored rows and itself to the export reader.

    The exports come in the order of the register.
    """
    other = ExportRow(line=2, cells={"Description": "Coffee", "Amount": "-35.00"})
    first = make_export("a" * 64, "revolut-a")
    second = make_export("b" * 64, "revolut-b")
    repository.add_export(first, (ROW,), ())
    repository.add_export(second, (other,), ())

    service.rebuild()

    assert reader.received_rows == [((ROW,), first), ((other,), second)]


def test_rebuild_replaces_the_stored_transactions_and_reports_counts(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The converted transactions replace the stored ones. Exports stay.

    Both exports give the same transaction, so the repository stores it one
    time, and the report counts it one time.
    """
    stale = replace(make_transaction("key-1"), description="Stale")
    fresh = make_transaction("key-2")
    repository.add_export(make_export("a" * 64, ACCOUNT), (ROW,), (stale,))
    repository.add_export(make_export("b" * 64, ACCOUNT), (ROW,), ())
    reader.given_transactions = (fresh,)

    report = service.rebuild()

    assert repository.list_all() == (fresh,)
    assert (report.exports, report.transactions) == (2, 1)
    assert len(repository.list_exports()) == 2


def test_rebuild_removes_a_transaction_that_no_row_gives_again(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """A stored transaction that the export reader no longer gives is removed."""
    repository.add_export(make_export("a" * 64, ACCOUNT), (ROW,), (make_transaction(),))
    reader.given_transactions = ()

    report = service.rebuild()

    assert repository.list_all() == ()
    assert (report.exports, report.transactions) == (1, 0)


def test_rebuild_stores_each_transaction_with_its_source_row(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The source of a rebuilt transaction is a stored row of its export."""
    repository.add_export(make_export("b" * 64, ACCOUNT), (ROW,), ())
    reader.given_transactions = (make_transaction(),)

    service.rebuild()

    (rebuilt,) = repository.list_all()
    assert rebuilt.source_row == SourceRow(sha256="b" * 64, line=ROW.line)


def test_rebuild_with_a_bad_row_raises_and_changes_nothing(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The error of the export reader reaches the caller unchanged.

    The stored transactions stay as they were.
    """
    stored = make_transaction()
    repository.add_export(make_export("a" * 64, ACCOUNT), (ROW,), (stored,))
    error = InvalidExportError("Revolut CSV", "Amount must not be empty", line=2)
    reader.transactions_error = error

    with pytest.raises(InvalidExportError) as excinfo:
        service.rebuild()

    assert excinfo.value is error
    assert repository.list_all() == (stored,)


def test_rebuild_converts_each_export_with_the_reader_of_its_source(
    repository: TransactionRepository,
) -> None:
    """The stored source of each export, not its content, chooses the export reader."""
    revolut, seb_debit = two_readers()
    service = IngestService((revolut, seb_debit), repository, lambda: NOW)
    revolut_export = make_export("a" * 64, "revolut-a", REVOLUT)
    seb_debit_export = make_export("b" * 64, "seb-debit-a", SEB_DEBIT)
    repository.add_export(revolut_export, (ROW,), ())
    repository.add_export(seb_debit_export, (ROW,), ())

    service.rebuild()

    assert revolut.received_rows == [((ROW,), revolut_export)]
    assert seb_debit.received_rows == [((ROW,), seb_debit_export)]


def test_rebuild_of_an_export_with_an_unknown_source_raises_and_changes_nothing(
    service: IngestService, repository: TransactionRepository
) -> None:
    """No export reader can convert the rows of a source that the app does not know.

    The error names that source and the export. The stored transactions stay
    as they were.
    """
    stored = make_transaction()
    repository.add_export(make_export("a" * 64, ACCOUNT, "Old CSV"), (ROW,), (stored,))

    with pytest.raises(InvalidExportError) as excinfo:
        service.rebuild()

    assert excinfo.value.source == "Old CSV"
    assert excinfo.value.problem == (
        f"source of the export {NAME!r} must be one of the sources Stub CSV,"
        " got 'Old CSV'"
    )
    assert repository.list_all() == (stored,)


class ReplaceFailsRepository(SQLiteTransactionRepository):
    """Raise a StorageError when it replaces the transactions."""

    def replace_transactions(
        self, transactions: tuple[Transaction, ...]
    ) -> StoredCounts:
        """Raise a StorageError.

        Args:
            transactions: The transactions. The stub does not store them.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot replace the transactions: database is locked")


def test_rebuild_storage_error_reaches_the_caller_unchanged(
    reader: StubExportReader, connection: sqlite3.Connection
) -> None:
    """The service does not catch, replace or wrap the error of the repository."""
    service = IngestService((reader,), ReplaceFailsRepository(connection), lambda: NOW)

    with pytest.raises(StorageError, match="database is locked"):
        service.rebuild()


def make_top_up() -> TransferPair:
    """Build a top-up of 5000.00 from a card account to ACCOUNT on one day."""
    incoming = replace(
        make_transaction("top-up"),
        description="Top-up by *1111",
        amount=Decimal("5000.00"),
    )
    outgoing = replace(
        incoming,
        account="seb-credit",
        description="REVOLUT**1111*",
        amount=Decimal("-5000.00"),
    )
    return TransferPair(outgoing=outgoing, incoming=incoming)


def test_ingest_pairs_a_new_transaction_with_a_stored_one(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The second export gives the other side of the top-up.

    The ingest stores the pair, and its report counts the stored pairs.
    """
    top_up = make_top_up()
    reader.given_transactions = (top_up.incoming,)
    first = service.ingest(io.BytesIO(b"revolut"), NAME, ACCOUNT)
    reader.given_transactions = (top_up.outgoing,)

    second = service.ingest(io.BytesIO(b"seb credit"), NAME, "seb-credit")

    assert (first.transfers, second.transfers) == (0, 1)
    assert repository.list_transfers() == (top_up,)


def test_the_same_export_again_keeps_the_same_transfers(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """A second ingest of an export changes no link."""
    top_up = make_top_up()
    reader.given_transactions = (top_up.outgoing, top_up.incoming)
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    report = service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert report.transfers == 1
    assert repository.list_transfers() == (top_up,)


def test_rebuild_stores_the_transfers_again(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The rebuild removes the links with the transactions, then makes them again.

    The rebuilt transactions give the same pair as the ingest.
    """
    top_up = make_top_up()
    reader.given_transactions = (top_up.outgoing, top_up.incoming)
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    report = service.rebuild()

    assert report.transfers == 1
    assert repository.list_transfers() == (top_up,)


class ReplaceTransfersFailsOnceRepository(SQLiteTransactionRepository):
    """Raise a StorageError the first time it replaces the transfer links."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Bind the repository to the connection. It has not failed yet.

        Args:
            connection: A connection on the current schema.
        """
        super().__init__(connection)
        self._failed = False

    def replace_transfers(self, pairs: tuple[TransferPair, ...]) -> None:
        """Raise a StorageError the first time, then replace the links.

        Args:
            pairs: The transfer pairs to store.

        Raises:
            StorageError: On the first call.
        """
        if not self._failed:
            self._failed = True
            raise StorageError("cannot replace the transfers: database is locked")
        super().replace_transfers(pairs)


def test_after_a_failed_store_of_the_links_the_next_ingest_stores_them(
    reader: StubExportReader, connection: sqlite3.Connection
) -> None:
    """The error reaches the caller, and the export and its transactions stay.

    An ingest of the same export again finds the pair and stores the link.
    """
    repository = ReplaceTransfersFailsOnceRepository(connection)
    repository.add_account(ACCOUNT)
    service = IngestService((reader,), repository, lambda: NOW)
    top_up = make_top_up()
    reader.given_transactions = (top_up.outgoing, top_up.incoming)

    with pytest.raises(StorageError, match="database is locked"):
        service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)
    stored_after_the_error = (repository.list_all(), repository.list_transfers())
    report = service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert stored_after_the_error == ((top_up.outgoing, top_up.incoming), ())
    assert report.transfers == 1
    assert repository.list_transfers() == (top_up,)
