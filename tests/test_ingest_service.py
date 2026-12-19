"""Tests for the ingest service.

The tests use a stub for the ExportReader port and the SQLite adapter on a
database in memory for the TransactionRepository port. They read no files.
"""

import io
import sqlite3
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    Account,
    AccountType,
    IngestedExport,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ports import (
    ExportReader,
    InvalidExportError,
    StorageError,
    StoredCounts,
    TransactionRepository,
)
from penniless.services.ingest_service import (
    AccountTypeError,
    ExportAccountError,
    IngestService,
    UnknownAccountError,
)

ACCOUNT = "revolut-a"
CARD = Account("seb-credit", AccountType.SEB_CREDIT)
NAME = "revolut-export.csv"
NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
SHA256_OF_ABC = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def make_transaction(identity_key: str = "key-1") -> Transaction:
    """Build one valid transaction. Tests give a key and change single fields.

    The source is line 2 of an export with the sha256 "a" * 64.
    """
    return Transaction(
        account=ACCOUNT,
        started_on=date(2026, 10, 1),
        description="Pizza Place",
        amount=Decimal("-237.00"),
        identity_key=identity_key,
        source_row=SourceRow(sha256="a" * 64, line=2),
    )


class StubExportReader:
    """Give fixed transactions or raise a fixed error, and record each call.

    This class implements the `ExportReader` port. A test sets
    `given_transactions` or `error` before it calls the service. The stub
    records the bytes of the export, but does not parse them. As the port
    tells, the source row of each transaction it gives has the sha256 of the
    export that it gets. The line of the source stays as the test set it.
    """

    def __init__(self, account_type: AccountType = AccountType.REVOLUT) -> None:
        """Make a stub that gives no transactions.

        Args:
            account_type: The type of the accounts of the stub.
        """
        self.account_type = account_type
        self.given_transactions: tuple[Transaction, ...] = ()
        self.error: InvalidExportError | None = None
        self.received: list[tuple[bytes, IngestedExport]] = []

    def read(self, content: bytes, export: IngestedExport) -> tuple[Transaction, ...]:
        """Record the call. Then raise the error, if set, or give the transactions.

        Args:
            content: The bytes. The stub only records them.
            export: The export of the bytes.

        Returns:
            The transactions that the test set, each with a source in the
            export.

        Raises:
            InvalidExportError: If the test set an error.
        """
        self.received.append((content, export))
        if self.error is not None:
            raise self.error
        return tuple(
            replace(t, source_row=replace(t.source_row, sha256=export.sha256))
            for t in self.given_transactions
        )


def stub_readers() -> dict[AccountType, StubExportReader]:
    """Build one stub for each account type."""
    return {
        account_type: StubExportReader(account_type) for account_type in AccountType
    }


def make_service(
    reader: ExportReader, repository: TransactionRepository
) -> IngestService:
    """Build the service with this export reader for the Revolut accounts.

    The other account types get a stub. The clock always gives NOW.
    """
    readers = {**stub_readers(), reader.account_type: reader}
    return IngestService(tuple(readers.values()), repository, lambda: NOW)


@pytest.fixture
def reader() -> StubExportReader:
    """Build a stub export reader for Revolut that gives no transactions."""
    return StubExportReader()


@pytest.fixture
def repository(connection: sqlite3.Connection) -> TransactionRepository:
    """Build a SQLite repository that has only the registered accounts.

    The accounts are ACCOUNT and "seb-credit".
    """
    repository = SQLiteTransactionRepository(connection)
    repository.add_account(Account(ACCOUNT, AccountType.REVOLUT))
    repository.add_account(CARD)
    return repository


@pytest.fixture
def service(
    reader: StubExportReader, repository: TransactionRepository
) -> IngestService:
    """Build the service with the stub reader, the repository and a clock.

    The clock always gives NOW.
    """
    return make_service(reader, repository)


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
        ),
    )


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
    assert reader.received == []
    assert repository.list_exports() == ()
    assert repository.list_all() == ()


def test_add_account_registers_the_account_one_time(
    service: IngestService, repository: TransactionRepository
) -> None:
    """The service tells if the account is new. A second add changes nothing."""
    seb_debit = Account("seb-debit", AccountType.SEB_DEBIT)

    added = [service.add_account(seb_debit.name, seb_debit.type) for _ in range(2)]

    assert added == [True, False]
    assert seb_debit in repository.list_accounts()
    assert len(repository.list_accounts()) == 3


def test_add_account_rejects_a_different_type_for_a_registered_account(
    service: IngestService, repository: TransactionRepository
) -> None:
    """The account keeps its type, because its stored exports are of that type."""
    with pytest.raises(AccountTypeError):
        service.add_account(CARD.name, AccountType.SEB_DEBIT)

    assert CARD in repository.list_accounts()


@pytest.mark.parametrize("account", ["", "  "])
def test_add_account_rejects_a_blank_account(
    service: IngestService, repository: TransactionRepository, account: str
) -> None:
    """A blank name is not an account. The service registers nothing."""
    with pytest.raises(ValueError, match=r"account must not be blank, got"):
        service.add_account(account, AccountType.REVOLUT)

    assert len(repository.list_accounts()) == 2


def test_bad_export_stores_nothing(
    service: IngestService,
    reader: StubExportReader,
    repository: TransactionRepository,
) -> None:
    """A bad export stores no transactions and does not go in the register.

    The caller gets the error of the export reader, with the same message.
    """
    error = InvalidExportError(AccountType.REVOLUT, "Amount must not be empty", line=3)
    reader.error = error

    with pytest.raises(InvalidExportError) as excinfo:
        service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert str(excinfo.value) == str(error)
    assert repository.list_all() == ()
    assert repository.list_exports() == ()


def test_ingest_gives_the_export_to_the_reader_of_the_account_type(
    repository: TransactionRepository,
) -> None:
    """Only the export reader of the type of the account reads the export."""
    readers = stub_readers()
    service = IngestService(tuple(readers.values()), repository, lambda: NOW)

    service.ingest(io.BytesIO(b"abc"), NAME, "seb-credit")

    assert {
        account_type: [content for content, _ in reader.received]
        for account_type, reader in readers.items()
    } == {
        AccountType.REVOLUT: [],
        AccountType.SEB_DEBIT: [],
        AccountType.SEB_CREDIT: [b"abc"],
    }


def test_the_same_export_for_another_account_changes_nothing(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """An export belongs to one account, so its money does not count two times.

    The error names the account that has the export.
    """
    reader.given_transactions = (make_transaction(),)
    service.add_account("revolut-b", AccountType.REVOLUT)
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)
    stored = (repository.list_exports(), repository.list_all())

    with pytest.raises(ExportAccountError, match=f"must be '{ACCOUNT}'"):
        service.ingest(io.BytesIO(b"abc"), "renamed.csv", "revolut-b")

    assert (repository.list_exports(), repository.list_all()) == stored


@pytest.mark.parametrize(
    "account_types",
    [
        pytest.param([AccountType.REVOLUT, AccountType.SEB_DEBIT], id="one-missing"),
        pytest.param([*AccountType, AccountType.REVOLUT], id="one-repeated"),
    ],
)
def test_each_account_type_must_have_one_export_reader(
    repository: TransactionRepository, account_types: list[AccountType]
) -> None:
    """Otherwise an ingest for a registered account could have no export reader."""
    readers = tuple(StubExportReader(account_type) for account_type in account_types)

    with pytest.raises(ValueError, match="one export reader for each account type"):
        IngestService(readers, repository, lambda: NOW)


def make_export(sha256: str, account: str) -> IngestedExport:
    """Build one ingested export with the given sha256 and account."""
    return IngestedExport(sha256=sha256, name=NAME, ingested_at=NOW, account=account)


def test_rebuild_replaces_the_stored_transactions_and_reports_counts(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The converted transactions replace the stored ones. Exports stay.

    Both exports give the same transaction, so the repository stores it one
    time, and the report counts it one time.
    """
    stale = replace(make_transaction("key-1"), description="Stale")
    fresh = make_transaction("key-2")
    repository.add_export(make_export("a" * 64, ACCOUNT), b"first", (stale,))
    repository.add_export(make_export("b" * 64, ACCOUNT), b"second", ())
    reader.given_transactions = (fresh,)

    report = service.rebuild()

    assert repository.list_all() == (fresh,)
    assert (report.exports, report.transactions) == (2, 1)
    assert len(repository.list_exports()) == 2


def test_rebuild_with_a_bad_export_raises_and_changes_nothing(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The error of the export reader reaches the caller unchanged.

    The stored transactions stay as they were.
    """
    stored = make_transaction()
    repository.add_export(make_export("a" * 64, ACCOUNT), b"abc", (stored,))
    error = InvalidExportError(AccountType.REVOLUT, "Amount must not be empty", line=2)
    reader.error = error

    with pytest.raises(InvalidExportError) as excinfo:
        service.rebuild()

    assert excinfo.value is error
    assert repository.list_all() == (stored,)


def test_rebuild_reads_each_stored_export_with_the_reader_of_its_account_type(
    repository: TransactionRepository,
) -> None:
    """Each export gives its own stored bytes and itself to one export reader.

    The exports come in the order of the register, so a later export gives
    the stored values of a transaction that two exports give.
    """
    readers = stub_readers()
    service = IngestService(tuple(readers.values()), repository, lambda: NOW)
    first = make_export("a" * 64, ACCOUNT)
    card = make_export("b" * 64, "seb-credit")
    later = make_export("c" * 64, ACCOUNT)
    repository.add_export(first, b"pizza", ())
    repository.add_export(card, b"coffee", ())
    repository.add_export(later, b"tea", ())

    service.rebuild()

    assert readers[AccountType.REVOLUT].received == [(b"pizza", first), (b"tea", later)]
    assert readers[AccountType.SEB_CREDIT].received == [(b"coffee", card)]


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
    service = make_service(reader, ReplaceFailsRepository(connection))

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
    repository: TransactionRepository,
) -> None:
    """The second export gives the other side of the top-up.

    The ingest stores the pair, and its report counts the stored pairs.
    """
    top_up = make_top_up()
    readers = stub_readers()
    readers[AccountType.REVOLUT].given_transactions = (top_up.incoming,)
    readers[AccountType.SEB_CREDIT].given_transactions = (top_up.outgoing,)
    service = IngestService(tuple(readers.values()), repository, lambda: NOW)
    first = service.ingest(io.BytesIO(b"revolut"), NAME, ACCOUNT)

    second = service.ingest(io.BytesIO(b"seb credit"), NAME, "seb-credit")

    assert (first.transfers, second.transfers) == (0, 1)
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
    repository.add_account(Account(ACCOUNT, AccountType.REVOLUT))
    repository.add_account(CARD)
    service = make_service(reader, repository)
    top_up = make_top_up()
    reader.given_transactions = (top_up.outgoing, top_up.incoming)

    with pytest.raises(StorageError, match="database is locked"):
        service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)
    stored_after_the_error = (repository.list_all(), repository.list_transfers())
    report = service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert stored_after_the_error == ((top_up.outgoing, top_up.incoming), ())
    assert report.transfers == 1
    assert repository.list_transfers() == (top_up,)


class DecodingReader:
    """Give one transaction whose description is the whole export as text.

    This class implements the `ExportReader` port. Two readers with different
    encodings are one export reader before and after a fix in its decoding.
    """

    account_type = AccountType.REVOLUT

    def __init__(self, encoding: str) -> None:
        """Make a reader that decodes each export with the encoding."""
        self._encoding = encoding

    def read(self, content: bytes, export: IngestedExport) -> tuple[Transaction, ...]:
        """Give one transaction with the decoded export as its description."""
        return (
            replace(
                make_transaction(),
                description=content.decode(self._encoding),
                source_row=SourceRow(sha256=export.sha256, line=2),
            ),
        )


def test_a_rebuild_applies_a_fix_in_the_decoding_to_a_stored_export(
    repository: TransactionRepository,
) -> None:
    """The rebuild reads the bytes of the export again, so no step of a reader is lost.

    The first reader decodes the export with the wrong encoding.
    """
    before = make_service(DecodingReader("latin-1"), repository)
    before.ingest(io.BytesIO("Café".encode()), NAME, ACCOUNT)
    after = make_service(DecodingReader("utf-8"), repository)

    after.rebuild()

    assert [t.description for t in repository.list_all()] == ["Café"]
