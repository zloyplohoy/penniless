"""Tests for the ingest service.

The tests use a stub for the ExportReader port and the SQLite adapter on a
database in memory for the TransactionRepository port. They read no files.
"""

import hashlib
import io
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import product
from pathlib import Path
from typing import Never

import pytest

from penniless.adapters.driven.sqlite_storage.database import open_database
from penniless.adapters.driven.sqlite_storage.transaction_repository import (
    SQLiteTransactionRepository,
)
from penniless.domain import (
    Account,
    AccountType,
    IngestedExport,
    Period,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ports import (
    ExportReader,
    InvalidExportError,
    StorageError,
    TransactionRepository,
)
from penniless.services.ingest_service import (
    AccountTypeError,
    ExportAccountError,
    IngestService,
    StoredExportError,
    SuggestedPeriod,
    UnknownAccountError,
    UnknownExportError,
)
from penniless.services.invalid_input import InvalidInputError

ACCOUNT = "revolut-a"
CARD = Account("seb-credit", AccountType.SEB_CREDIT)
NAME = "revolut-export.csv"
NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
OCTOBER = Period(date(2026, 10, 1), date(2026, 10, 31))
NOVEMBER = Period(date(2026, 11, 1), date(2026, 11, 30))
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


class PeriodlessReader:
    """The part of a stub reader that finds no period in a name."""

    @staticmethod
    def period_from_name(name: str) -> Period | None:
        """Give no period."""
        return None


class StubExportReader:
    """Give fixed transactions or raise a fixed error, and record each call.

    This class implements the `ExportReader` port. A test sets
    `given_transactions` or `error` before it calls the service. The stub
    records the bytes of the export, but does not parse them. It finds a
    period only in the names in `given_periods`. As the port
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
        self.given_periods: dict[str, Period] = {}
        self.error: InvalidExportError | None = None
        self.received: list[tuple[bytes, IngestedExport]] = []

    def period_from_name(self, name: str) -> Period | None:
        """Give the period that the test set for the name, or None."""
        return self.given_periods.get(name)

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


def test_registers_the_export_with_the_hash_of_its_bytes(
    service: IngestService, repository: TransactionRepository
) -> None:
    """The register also gets the name, the time, the account and the period."""
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT, OCTOBER)

    assert repository.list_exports() == (
        IngestedExport(
            sha256=SHA256_OF_ABC,
            name=NAME,
            ingested_at=NOW,
            account=ACCOUNT,
            period=OCTOBER,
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

    report = service.ingest(io.BytesIO(), NAME, ACCOUNT, OCTOBER)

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
        service.ingest(io.BytesIO(b"abc"), NAME, "revolut-b", OCTOBER)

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
    with pytest.raises(AccountTypeError) as excinfo:
        service.add_account(CARD.name, AccountType.SEB_DEBIT)

    assert excinfo.value.registered == CARD
    assert excinfo.value.account_type is AccountType.SEB_DEBIT
    assert CARD in repository.list_accounts()


@pytest.mark.parametrize("account", ["", "  "])
def test_add_account_rejects_a_blank_account(
    service: IngestService, repository: TransactionRepository, account: str
) -> None:
    """A blank name is not an account. The service registers nothing."""
    with pytest.raises(InvalidInputError, match=r"account must not be blank, got"):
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
        service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT, OCTOBER)

    assert str(excinfo.value) == str(error)
    assert repository.list_all() == ()
    assert repository.list_exports() == ()


def test_ingest_gives_the_export_to_the_reader_of_the_account_type(
    repository: TransactionRepository,
) -> None:
    """Only the export reader of the type of the account reads the export."""
    readers = stub_readers()
    service = IngestService(tuple(readers.values()), repository, lambda: NOW)

    service.ingest(io.BytesIO(b"abc"), NAME, "seb-credit", OCTOBER)

    assert {
        account_type: [content for content, _ in reader.received]
        for account_type, reader in readers.items()
    } == {
        AccountType.REVOLUT: [],
        AccountType.SEB_DEBIT: [],
        AccountType.SEB_CREDIT: [b"abc"],
    }


def test_suggest_period_asks_the_reader_of_the_account_type(
    repository: TransactionRepository,
) -> None:
    """The rule for a file name belongs to one source.

    An account that is not registered has no type, so no reader can answer.
    """
    readers = stub_readers()
    readers[AccountType.SEB_CREDIT].given_periods = {NAME: OCTOBER}
    service = IngestService(tuple(readers.values()), repository, lambda: NOW)

    export = io.BytesIO(b"abc")

    assert service.suggest_period(export, NAME, CARD.name) == SuggestedPeriod(
        OCTOBER, is_guess=False
    )
    assert service.suggest_period(export, NAME, ACCOUNT) is None
    with pytest.raises(UnknownAccountError):
        service.suggest_period(export, NAME, "revolut-b")


def test_suggest_period_guesses_from_the_transactions_if_the_name_has_no_period(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The rows can be in any order. A suggestion stores nothing."""
    reader.given_transactions = tuple(
        replace(make_transaction(f"key-{day}"), started_on=date(2026, 10, day))
        for day in (12, 3, 28, 7)
    )

    suggested = service.suggest_period(io.BytesIO(b"abc"), NAME, ACCOUNT)

    assert suggested == SuggestedPeriod(
        Period(date(2026, 10, 3), date(2026, 10, 28)), is_guess=True
    )
    assert repository.list_exports() == ()
    assert repository.list_all() == ()


def test_the_same_export_for_another_account_changes_nothing(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """An export belongs to one account, so its money does not count two times.

    The error gives the stored export, which names its account.
    """
    reader.given_transactions = (make_transaction(),)
    service.add_account("revolut-b", AccountType.REVOLUT)
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT, OCTOBER)
    stored = (repository.list_exports(), repository.list_all())

    with pytest.raises(ExportAccountError) as excinfo:
        service.ingest(io.BytesIO(b"abc"), "renamed.csv", "revolut-b", NOVEMBER)

    assert excinfo.value.export.account == ACCOUNT
    assert excinfo.value.export.name == NAME
    assert excinfo.value.account == "revolut-b"
    assert (repository.list_exports(), repository.list_all()) == stored


@pytest.mark.parametrize("stored_period", [None, OCTOBER], ids=["none", "different"])
def test_an_ingest_of_a_stored_export_only_replaces_its_period(
    service: IngestService,
    reader: StubExportReader,
    repository: TransactionRepository,
    stored_period: Period | None,
) -> None:
    """Thus the owner can correct a period, or give one to an old export.

    The export keeps its first name and its place in the register.
    """
    stored = replace(make_export(SHA256_OF_ABC, ACCOUNT), period=stored_period)
    other = make_export("b" * 64, ACCOUNT)
    transaction = replace(
        make_transaction(), source_row=SourceRow(sha256=other.sha256, line=2)
    )
    with repository.exclusive_change() as change:
        change.add_export(stored, b"abc", (), ())
        change.add_export(other, b"other", (transaction,), ())
    reader.given_transactions = (transaction,)

    report = service.ingest(io.BytesIO(b"abc"), "renamed.csv", ACCOUNT, NOVEMBER)

    assert (report.inserted, report.updated, report.skipped) == (0, 0, 1)
    assert repository.list_exports() == (replace(stored, period=NOVEMBER), other)
    assert repository.list_all() == (transaction,)


def test_a_stored_export_that_cannot_be_read_keeps_its_period(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The ingest fails, so it stores nothing that the owner gave."""
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT, OCTOBER)
    reader.error = InvalidExportError(AccountType.REVOLUT, "Amount must not be empty")

    with pytest.raises(InvalidExportError):
        service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT, NOVEMBER)

    assert [export.period for export in repository.list_exports()] == [OCTOBER]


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
    return IngestedExport(
        sha256=sha256, name=NAME, ingested_at=NOW, account=account, period=OCTOBER
    )


def test_rebuild_replaces_the_stored_transactions_and_reports_counts(
    service: IngestService, reader: StubExportReader, repository: TransactionRepository
) -> None:
    """The converted transactions replace the stored ones. Exports stay.

    Both exports give the same transaction, so the repository stores it one
    time, and the report counts it one time.
    """
    stale = replace(make_transaction("key-1"), description="Stale")
    fresh = make_transaction("key-2")
    exports = (make_export("a" * 64, ACCOUNT), make_export("b" * 64, ACCOUNT))
    with repository.exclusive_change() as change:
        change.add_export(exports[0], b"first", (stale,), ())
        change.add_export(exports[1], b"second", (), ())
    reader.given_transactions = (fresh,)

    report = service.rebuild()

    assert repository.list_all() == (fresh,)
    assert (report.exports, report.transactions) == (2, 1)
    assert repository.list_exports() == exports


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
    with repository.exclusive_change() as change:
        change.add_export(first, b"pizza", (), ())
    with repository.exclusive_change() as change:
        change.add_export(card, b"coffee", (), ())
    with repository.exclusive_change() as change:
        change.add_export(later, b"tea", (), ())

    service.rebuild()

    assert readers[AccountType.REVOLUT].received == [(b"pizza", first), (b"tea", later)]
    assert readers[AccountType.SEB_CREDIT].received == [(b"coffee", card)]


class LockedRepository(SQLiteTransactionRepository):
    """Raise a StorageError when the service opens a change."""

    def exclusive_change(self) -> Never:
        """Raise a StorageError.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot change the exports: database is locked")


def test_rebuild_storage_error_reaches_the_caller_unchanged(
    reader: StubExportReader, connection: sqlite3.Connection
) -> None:
    """The service does not catch, replace or wrap the error of the repository."""
    service = make_service(reader, LockedRepository(connection))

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
    first = service.ingest(io.BytesIO(b"revolut"), NAME, ACCOUNT, OCTOBER)

    second = service.ingest(io.BytesIO(b"seb credit"), NAME, "seb-credit", OCTOBER)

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
    service.ingest(io.BytesIO(b"abc"), NAME, ACCOUNT, OCTOBER)

    report = service.rebuild()

    assert report.transfers == 1
    assert repository.list_transfers() == (top_up,)


class DecodingReader(PeriodlessReader):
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
    before.ingest(io.BytesIO("Café".encode()), NAME, ACCOUNT, OCTOBER)
    after = make_service(DecodingReader("utf-8"), repository)

    after.rebuild()

    assert [t.description for t in repository.list_all()] == ["Café"]


class LineReader(PeriodlessReader):
    """Make one transaction from each line ``key;amount;description``.

    This class implements the `ExportReader` port. A test writes each export
    as text, so it can give exports that overlap and disagree.
    """

    def __init__(self, account_type: AccountType) -> None:
        """Make a reader for the accounts of one type."""
        self.account_type = account_type

    def read(self, content: bytes, export: IngestedExport) -> tuple[Transaction, ...]:
        """Give one transaction for each line, all on one day."""
        return tuple(
            Transaction(
                account=export.account,
                started_on=date(2026, 10, 1),
                description=description,
                amount=Decimal(amount),
                identity_key=key,
                source_row=SourceRow(sha256=export.sha256, line=line),
            )
            for line, text in enumerate(content.decode().splitlines(), start=1)
            for key, amount, description in [text.split(";")]
        )


OLD = b"a;-38.00;Transit\ntop-up;5000.00;Top-up"
NEWER = b"a;-38.00;SL Transit\ntop-up;4000.00;Top-up\nb;-20.00;Coffee"
OVERLAPPING = b"b;-20.00;Coffee\nc;-90.00;Cinema\ntop-up;5000.00;Top-up"


def stored_state(repository: TransactionRepository) -> tuple[object, ...]:
    """Give all that a rebuild makes again. Transaction equality skips source_row."""
    transactions = repository.list_all()
    return (
        transactions,
        [t.source_row for t in transactions],
        repository.list_transfers(),
    )


@pytest.mark.parametrize(
    "exports",
    tuple(product((OLD, NEWER, OVERLAPPING), repeat=3)),
    ids=lambda exports: "-".join(
        {OLD: "old", NEWER: "newer", OVERLAPPING: "overlapping"}[e] for e in exports
    ),
)
def test_a_rebuild_after_any_sequence_of_ingests_changes_nothing(
    repository: TransactionRepository, exports: tuple[bytes, ...]
) -> None:
    """An ingest and a rebuild make the transactions and the pairs in one way.

    The exports disagree on a description, and on the amount of a top-up, so
    the pair with the card account depends on the export that wins.
    """
    service = IngestService(
        tuple(map(LineReader, AccountType)), repository, lambda: NOW
    )
    service.ingest(io.BytesIO(b"card;-5000.00;REVOLUT"), NAME, CARD.name, OCTOBER)
    for export in exports:
        service.ingest(io.BytesIO(export), NAME, ACCOUNT, OCTOBER)
    after_ingests = stored_state(repository)

    service.rebuild()

    assert stored_state(repository) == after_ingests


def test_ingest_counts_each_transaction_of_the_export(
    repository: TransactionRepository,
) -> None:
    """The report compares the export with what was stored before the ingest.

    The newer export changes two transactions and adds one. The overlapping
    one changes the top-up back, adds one and has one that is the same.
    A stored export changes no transaction, also if a later export replaced
    its values.
    """
    service = IngestService(
        tuple(map(LineReader, AccountType)), repository, lambda: NOW
    )

    reports = [
        service.ingest(io.BytesIO(export), NAME, ACCOUNT, OCTOBER)
        for export in (OLD, NEWER, OVERLAPPING, OLD)
    ]

    assert [(r.inserted, r.updated, r.skipped) for r in reports] == [
        (2, 0, 0),
        (1, 2, 0),
        (1, 1, 1),
        (0, 0, 2),
    ]
    assert [t.description for t in repository.list_all()] == [
        "SL Transit",
        "Top-up",
        "Coffee",
        "Cinema",
    ]
    assert len(repository.list_exports()) == 3


def test_a_stored_export_that_cannot_be_read_is_named_and_changes_nothing(
    repository: TransactionRepository,
) -> None:
    """A new export reader can reject an export that an earlier one accepted.

    A rebuild and an ingest of a good export both fail, and the error gives
    the stored export, not the good one, with the error of the export reader.
    """
    before = IngestService(tuple(map(LineReader, AccountType)), repository, lambda: NOW)
    before.ingest(io.BytesIO(OLD), "old.csv", ACCOUNT, OCTOBER)
    state = stored_state(repository)
    error = InvalidExportError(AccountType.REVOLUT, "Amount must not be empty", line=2)
    readers = stub_readers()
    readers[AccountType.REVOLUT].error = error
    after = IngestService(tuple(readers.values()), repository, lambda: NOW)

    with pytest.raises(StoredExportError) as rebuild:
        after.rebuild()
    with pytest.raises(StoredExportError) as ingest:
        after.ingest(io.BytesIO(b"card"), "card.xlsx", CARD.name, OCTOBER)

    for excinfo in (rebuild, ingest):
        assert excinfo.value.export.name == "old.csv"
        assert excinfo.value.error is error
    assert stored_state(repository) == state
    assert len(repository.list_exports()) == 1


def test_an_ingest_that_cannot_store_the_transfers_stores_nothing(
    connection: sqlite3.Connection, repository: TransactionRepository
) -> None:
    """Else the transfers of the new export would count as income or expense."""
    service = IngestService(
        tuple(map(LineReader, AccountType)), repository, lambda: NOW
    )
    service.ingest(io.BytesIO(b"card;-5000.00;REVOLUT"), NAME, CARD.name, OCTOBER)
    before = (repository.list_exports(), stored_state(repository))
    connection.execute(
        """
        CREATE TEMP TRIGGER fail BEFORE INSERT ON main.transfers
        BEGIN SELECT RAISE(ABORT, 'no transfers'); END
        """
    )

    with pytest.raises(sqlite3.IntegrityError, match="no transfers"):
        service.ingest(io.BytesIO(OLD), NAME, ACCOUNT, OCTOBER)

    assert (repository.list_exports(), stored_state(repository)) == before


OTHER = Account("revolut-b", AccountType.REVOLUT)
TOP_UP_OUT = b"card;-5000.00;REVOLUT"


def ingest_all(
    connection: sqlite3.Connection, *exports: tuple[bytes, str]
) -> tuple[IngestService, TransactionRepository]:
    """Ingest each export for its account, and give the service and the repository."""
    repository = SQLiteTransactionRepository(connection)
    for account in (Account(ACCOUNT, AccountType.REVOLUT), OTHER, CARD):
        repository.add_account(account)
    service = IngestService(
        tuple(map(LineReader, AccountType)), repository, lambda: NOW
    )
    for content, account in exports:
        service.ingest(io.BytesIO(content), NAME, account, OCTOBER)
    return service, repository


def sha256_of(content: bytes) -> str:
    """Give the hash that names an export."""
    return hashlib.sha256(content).hexdigest()


@pytest.mark.parametrize("wrong", [OLD, NEWER, OVERLAPPING], ids=["1st", "2nd", "3rd"])
def test_a_moved_export_is_as_if_it_was_ingested_for_that_account(
    connection: sqlite3.Connection, wrong: bytes
) -> None:
    """The exports, the transactions and the pairs are the same.

    The exports overlap, so the move also changes which export gives the
    values of the transactions that stay.
    """
    contents = (OLD, NEWER, OVERLAPPING)
    service, repository = ingest_all(
        connection, (TOP_UP_OUT, CARD.name), *((c, ACCOUNT) for c in contents)
    )

    moved = service.move_export(sha256_of(wrong)[:12], OTHER.name)

    assert moved.account == ACCOUNT
    with open_database(Path(":memory:")) as other_connection:
        _, expected = ingest_all(
            other_connection,
            (TOP_UP_OUT, CARD.name),
            *((c, OTHER.name if c == wrong else ACCOUNT) for c in contents),
        )
        assert repository.list_exports() == expected.list_exports()
        assert stored_state(repository) == stored_state(expected)


@pytest.mark.parametrize(
    "wrong",
    [TOP_UP_OUT, OLD, NEWER, OVERLAPPING],
    ids=["card", "old", "newer", "overlapping"],
)
def test_a_removed_export_is_as_if_it_was_never_ingested(
    connection: sqlite3.Connection, wrong: bytes
) -> None:
    """A transaction that a different export also gives stays, with its values."""
    exports = (
        (TOP_UP_OUT, CARD.name),
        *((c, ACCOUNT) for c in (OLD, NEWER, OVERLAPPING)),
    )
    service, repository = ingest_all(connection, *exports)

    service.remove_export(sha256_of(wrong)[:12])

    with open_database(Path(":memory:")) as other_connection:
        _, expected = ingest_all(
            other_connection, *(e for e in exports if e[0] != wrong)
        )
        assert repository.list_exports() == expected.list_exports()
        assert stored_state(repository) == stored_state(expected)


def test_a_removed_export_can_be_ingested_for_a_different_account(
    connection: sqlite3.Connection,
) -> None:
    """The removal leaves nothing that blocks the next ingest of the file."""
    service, repository = ingest_all(connection, (OLD, ACCOUNT))
    service.remove_export(sha256_of(OLD))

    report = service.ingest(io.BytesIO(OLD), NAME, OTHER.name, OCTOBER)

    assert report.inserted == 2
    assert {t.account for t in repository.list_all()} == {OTHER.name}


def test_remove_export_does_not_read_the_removed_export(
    repository: TransactionRepository,
) -> None:
    """The owner can remove an export that the export reader now rejects."""
    readers = stub_readers()
    service = IngestService(tuple(readers.values()), repository, lambda: NOW)
    service.ingest(io.BytesIO(OLD), NAME, ACCOUNT, OCTOBER)
    readers[AccountType.REVOLUT].error = InvalidExportError(
        AccountType.REVOLUT, "Amount must not be empty", line=2
    )

    service.remove_export(sha256_of(OLD))

    assert repository.list_exports() == ()


def test_the_start_of_a_hash_must_name_one_export(
    connection: sqlite3.Connection,
) -> None:
    """An unknown, an ambiguous and an empty start change nothing.

    The hashes of the two exports start with the same digit.
    """
    first = b"a;-1.00;x"
    digit = sha256_of(first)[0]
    second = next(
        content
        for content in (b"b;-%d.00;x" % amount for amount in range(1, 1000))
        if sha256_of(content)[0] == digit
    )
    service, repository = ingest_all(connection, (first, ACCOUNT), (second, ACCOUNT))
    before = (repository.list_exports(), stored_state(repository))

    for start, matches in ((digit, 2), ("not-a-hash", 0), ("", 0)):
        with pytest.raises(UnknownExportError) as removal:
            service.remove_export(start)
        with pytest.raises(UnknownExportError) as move:
            service.move_export(start, OTHER.name)

        for excinfo in (removal, move):
            assert excinfo.value.sha256_start == start
            assert excinfo.value.matches == matches

    assert (repository.list_exports(), stored_state(repository)) == before


def test_an_export_does_not_move_to_an_account_that_is_not_registered(
    connection: sqlite3.Connection,
) -> None:
    """The move raises and changes nothing."""
    service, repository = ingest_all(connection, (OLD, ACCOUNT))

    with pytest.raises(UnknownAccountError):
        service.move_export(sha256_of(OLD), "unknown")

    assert [e.account for e in repository.list_exports()] == [ACCOUNT]


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(lambda s: s.move_export(sha256_of(OLD), OTHER.name), id="move"),
        pytest.param(lambda s: s.remove_export(sha256_of(b"z;-1.00;x")), id="remove"),
    ],
)
def test_a_move_or_a_removal_that_fails_changes_nothing(
    connection: sqlite3.Connection, call: Callable[[IngestService], object]
) -> None:
    """The export and the derived data are stored in one database transaction."""
    service, repository = ingest_all(
        connection, (TOP_UP_OUT, CARD.name), (OLD, ACCOUNT), (b"z;-1.00;x", ACCOUNT)
    )
    before = (repository.list_exports(), stored_state(repository))
    connection.execute(
        """
        CREATE TEMP TRIGGER fail BEFORE INSERT ON main.transfers
        BEGIN SELECT RAISE(ABORT, 'no transfers'); END
        """
    )

    with pytest.raises(sqlite3.IntegrityError, match="no transfers"):
        call(service)

    assert (repository.list_exports(), stored_state(repository)) == before


class OverlappedRepository(SQLiteTransactionRepository):
    """Run a second change after the service lists the exports and before it writes."""

    overlap: Callable[[], object] | None = None

    def export_content(self, sha256: str) -> bytes:
        """Run the second change one time. Then give the bytes of the export.

        Args:
            sha256: The SHA-256 hash of the export.

        Returns:
            The bytes of the export file.
        """
        overlap, self.overlap = self.overlap, None
        if overlap is not None:
            overlap()
        return super().export_content(sha256)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(
            lambda s: s.ingest(io.BytesIO(OVERLAPPING), NAME, ACCOUNT, OCTOBER),
            id="ingest",
        ),
        pytest.param(lambda s: s.rebuild(), id="rebuild"),
        pytest.param(lambda s: s.move_export(sha256_of(OLD), OTHER.name), id="move"),
        pytest.param(lambda s: s.remove_export(sha256_of(OLD)), id="remove"),
    ],
)
def test_an_ingest_cannot_come_between_the_read_and_the_write_of_a_change(
    tmp_path: Path, change: Callable[[IngestService], object]
) -> None:
    """The second ingest stores nothing while the first change runs.

    Without the lock, the second ingest is stored, and the first change then
    deletes its transactions. The second connection does not wait for the
    lock, so the test needs no second thread.
    """
    late = b"late;-9.00;Late"
    path = tmp_path / "penniless.sqlite"
    with open_database(path) as first, open_database(path) as second:
        second.execute("PRAGMA busy_timeout = 0")
        ingest_all(first, (OLD, ACCOUNT), (NEWER, ACCOUNT))
        repository = OverlappedRepository(first)
        readers = tuple(map(LineReader, AccountType))
        service = IngestService(readers, repository, lambda: NOW)
        second_service = IngestService(
            readers, SQLiteTransactionRepository(second), lambda: NOW
        )
        refused: list[StorageError] = []

        def ingest_late() -> None:
            try:
                second_service.ingest(io.BytesIO(late), NAME, ACCOUNT, OCTOBER)
            except StorageError as err:
                refused.append(err)

        repository.overlap = ingest_late
        change(service)

        after_change = stored_state(repository)
        service.rebuild()
        assert stored_state(repository) == after_change
        assert len(refused) == 1

        second_service.ingest(io.BytesIO(late), NAME, ACCOUNT, OCTOBER)
        assert "late" in {t.identity_key for t in repository.list_all()}
