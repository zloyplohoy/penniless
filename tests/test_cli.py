"""Tests for the command line adapter.

The tests call cli.run with a list of arguments, not a shell. The services
use the real Revolut export reader, the fixture export and the in-memory
repository. The fixture has 5 completed transactions with a total of 4532.26.
The overlap fixture repeats 2 of them, and has 2 new transactions with a
total of -650.24.
"""

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from penniless.adapters.driven.in_memory_transaction_repository import (
    InMemoryTransactionRepository,
)
from penniless.adapters.driven.revolut_export_reader import RevolutExportReader
from penniless.adapters.driven.seb_debit_export_reader import SebDebitExportReader
from penniless.adapters.driving import cli
from penniless.domain import ExportRow, IngestedExport, SourceRow, Transaction
from penniless.ports import (
    MerchantCount,
    MerchantKeyCount,
    MonthlyTotals,
    ReportQueries,
    StorageError,
    StoredCounts,
    TransactionRepository,
)
from penniless.services.ingest_service import IngestService
from penniless.services.list_service import ListService
from penniless.services.report_service import ReportService

ACCOUNT = "revolut-main"
NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"
OVERLAP_FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export-overlap.csv"


def with_account[R: TransactionRepository](repository: R) -> R:
    """Register ACCOUNT in the repository, and return the repository."""
    repository.add_account(ACCOUNT)
    return repository


@pytest.fixture
def repository() -> TransactionRepository:
    """Build an in-memory repository that has only the registered ACCOUNT."""
    return with_account(InMemoryTransactionRepository())


class StubReportQueries:
    """Give the monthly totals that the test supplies."""

    def __init__(self, monthly_totals: tuple[MonthlyTotals, ...] = ()) -> None:
        """Keep the monthly totals to give.

        Args:
            monthly_totals: The items that monthly_totals returns.
        """
        self._monthly_totals = monthly_totals

    def monthly_totals(self) -> tuple[MonthlyTotals, ...]:
        """Return the monthly totals from the constructor.

        Returns:
            The items that the test supplied.
        """
        return self._monthly_totals

    def merchant_key_counts(self) -> tuple[MerchantKeyCount, ...]:
        """Return no merchant keys. The tests of this file do not use them.

        Returns:
            An empty tuple.
        """
        return ()

    def merchant_counts(self) -> tuple[MerchantCount, ...]:
        """Return no merchants. The tests of this file do not use them.

        Returns:
            An empty tuple.
        """
        return ()


def run(
    argv: list[str],
    repository: TransactionRepository,
    report_queries: ReportQueries | None = None,
) -> int:
    """Build the services on the adapters and run the command line once."""
    return cli.run(
        argv,
        ingest_service=IngestService(
            (RevolutExportReader(), SebDebitExportReader()), repository, lambda: NOW
        ),
        list_service=ListService(repository),
        report_service=ReportService(report_queries or StubReportQueries()),
    )


def test_ingest_prints_count_and_total(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ingest command prints the report of the service and returns 0."""
    exit_code = run(["ingest", str(FIXTURE), "--account", ACCOUNT], repository)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "ingested: inserted 5 / updated 0 / skipped 0, total 4532.26, transfers 0\n"
    )


def test_ingest_of_the_same_file_again_skips_each_transaction(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """The second ingest stores nothing new. The total is still the export total."""
    run(["ingest", str(FIXTURE), "--account", ACCOUNT], repository)
    capsys.readouterr()

    exit_code = run(["ingest", str(FIXTURE), "--account", ACCOUNT], repository)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "ingested: inserted 0 / updated 0 / skipped 5, total 4532.26, transfers 0\n"
    )
    assert len(repository.list_all()) == 5


def test_ingest_of_an_overlapping_export_inserts_only_the_new_rows(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """The rows of the overlap are skipped.

    The pending row of the first export is completed in the second, so it
    is new.
    """
    run(["ingest", str(FIXTURE), "--account", ACCOUNT], repository)
    capsys.readouterr()

    run(["ingest", str(OVERLAP_FIXTURE), "--account", ACCOUNT], repository)

    assert capsys.readouterr().out == (
        "ingested: inserted 2 / updated 0 / skipped 2, total -650.24, transfers 0\n"
    )
    assert len(repository.list_all()) == 7


def test_ingest_of_a_changed_description_updates_the_transaction(
    repository: TransactionRepository,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Revolut renamed a merchant in a later export of the same rows.

    The stored transaction gets the new description and is not duplicated.
    """
    renamed = tmp_path / "renamed.csv"
    renamed.write_text(
        FIXTURE.read_text(encoding="utf-8").replace("Pizza Place", "Pizza Place AB"),
        encoding="utf-8",
    )
    run(["ingest", str(FIXTURE), "--account", ACCOUNT], repository)
    capsys.readouterr()

    run(["ingest", str(renamed), "--account", ACCOUNT], repository)

    assert capsys.readouterr().out == (
        "ingested: inserted 0 / updated 1 / skipped 4, total 4532.26, transfers 0\n"
    )
    descriptions = [t.description for t in repository.list_all()]
    assert len(descriptions) == 5
    assert descriptions[0] == "Pizza Place AB"


def test_ingest_gives_the_account_to_the_transactions(
    repository: TransactionRepository,
) -> None:
    """The value of --account becomes the account of each stored transaction."""
    run(["ingest", str(FIXTURE), "--account", ACCOUNT], repository)

    stored = repository.list_all()
    assert stored
    assert {transaction.account for transaction in stored} == {ACCOUNT}


def test_ingest_without_account_is_a_usage_error(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ingest command requires --account. Argparse exits with code 2."""
    with pytest.raises(SystemExit) as excinfo:
        run(["ingest", str(FIXTURE)], repository)

    assert excinfo.value.code == 2
    assert "--account" in capsys.readouterr().err


def test_no_command_is_a_usage_error(repository: TransactionRepository) -> None:
    """A call without a command exits with code 2 and does not succeed silently."""
    with pytest.raises(SystemExit) as excinfo:
        run([], repository)

    assert excinfo.value.code == 2


def test_bad_export_prints_the_error_and_returns_1(
    repository: TransactionRepository,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An InvalidExportError becomes one line on stderr and the exit code 1."""
    export_path = tmp_path / "bad.csv"
    export_path.write_text("Type,Product\nCard Payment\n")

    exit_code = run(["ingest", str(export_path), "--account", ACCOUNT], repository)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        f"penniless: failed to load {export_path}: Unknown source: export must be"
        " from one of the sources Revolut CSV, SEB debit CSV, got none of them\n"
    )


@pytest.mark.parametrize(
    "name", ["missing.csv", "folder"], ids=["missing", "directory"]
)
def test_path_that_cannot_be_opened_prints_cannot_open_and_returns_2(
    repository: TransactionRepository,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    """Each OSError from opening the export, not only a missing file, gives code 2."""
    (tmp_path / "folder").mkdir()
    export_path = tmp_path / name

    exit_code = run(["ingest", str(export_path), "--account", ACCOUNT], repository)

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert captured.err.startswith("penniless: cannot open ")
    assert name in captured.err


class FailingRepository(InMemoryTransactionRepository):
    """Raise an OSError when it stores, as storage on a full disk can do.

    The class gets the other methods of the port from the in-memory
    repository. Thus a new method in the port does not change this class.
    """

    def add_export(
        self,
        export: IngestedExport,
        rows: tuple[ExportRow, ...],
        transactions: tuple[Transaction, ...],
    ) -> StoredCounts:
        """Raise an OSError.

        Args:
            export: The export. The stub does not store it.
            rows: The rows. The stub does not store them.
            transactions: The transactions. The stub does not store them.

        Raises:
            OSError: Always.
        """
        raise OSError("disk full")


def test_oserror_after_the_open_is_not_caught() -> None:
    """An OSError from the repository is a bug, so the CLI does not catch it.

    The port does not define OSError. The CLI must not report it as a file
    that it cannot open.
    """
    with pytest.raises(OSError, match="disk full"):
        run(
            ["ingest", str(FIXTURE), "--account", ACCOUNT],
            with_account(FailingRepository()),
        )


class StorageErrorRepository(InMemoryTransactionRepository):
    """Raise a StorageError when it stores, as a full disk can cause.

    The class gets the other methods of the port from the in-memory
    repository. Thus a new method in the port does not change this class.
    """

    def add_export(
        self,
        export: IngestedExport,
        rows: tuple[ExportRow, ...],
        transactions: tuple[Transaction, ...],
    ) -> StoredCounts:
        """Raise a StorageError.

        Args:
            export: The export. The stub does not store it.
            rows: The rows. The stub does not store them.
            transactions: The transactions. The stub does not store them.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot store the transactions: disk full")


def test_storage_error_prints_the_error_and_returns_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A StorageError becomes one line on stderr and the exit code 1."""
    exit_code = run(
        ["ingest", str(FIXTURE), "--account", ACCOUNT],
        with_account(StorageErrorRepository()),
    )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        f"penniless: failed to ingest {FIXTURE}: "
        "cannot store the transactions: disk full\n"
    )


def test_rebuild_prints_the_counts(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """The rebuild command makes the transactions again from the stored rows."""
    run(["ingest", str(FIXTURE), "--account", ACCOUNT], repository)
    ingested = repository.list_all()
    repository.replace_transactions(())
    capsys.readouterr()

    exit_code = run(["rebuild"], repository)

    assert exit_code == 0
    assert (
        capsys.readouterr().out
        == "rebuilt 5 transactions from 1 exports, transfers 0\n"
    )
    assert repository.list_all() == ingested


def test_rebuild_with_a_bad_stored_row_prints_the_error_and_returns_1(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """An InvalidExportError becomes one line on stderr and the exit code 1."""
    repository.add_export(
        IngestedExport(
            sha256="a" * 64,
            name="export.csv",
            ingested_at=NOW,
            account=ACCOUNT,
            source="Revolut CSV",
        ),
        (ExportRow(line=2, cells={"Amount": "-38.00"}),),
        (),
    )

    exit_code = run(["rebuild"], repository)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "penniless: failed to rebuild the transactions:"
        " Revolut CSV, line 2: Type is missing\n"
    )


def test_list_prints_each_stored_transaction_and_the_count(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """The list command prints one line for each transaction, then the count."""
    repository.add_export(
        IngestedExport(
            sha256="a" * 64,
            name="export.csv",
            ingested_at=NOW,
            account=ACCOUNT,
            source="Revolut CSV",
        ),
        (ExportRow(line=2, cells={}), ExportRow(line=3, cells={})),
        (
            Transaction(
                account=ACCOUNT,
                started_on=date(2026, 10, 1),
                description="Transit",
                amount=Decimal("-38.00"),
                identity_key="key-1",
                source_row=SourceRow(sha256="a" * 64, line=2),
            ),
            Transaction(
                account=ACCOUNT,
                started_on=date(2026, 10, 2),
                description="Salary",
                amount=Decimal("25000.00"),
                identity_key="key-2",
                source_row=SourceRow(sha256="a" * 64, line=3),
            ),
        ),
    )

    exit_code = run(["list"], repository)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        f"2026-10-01\t{ACCOUNT}\t-38.00\tTransit\n"
        f"2026-10-02\t{ACCOUNT}\t25000.00\tSalary\n"
        "listed 2 transactions\n"
    )


def test_list_of_an_empty_repository_prints_zero(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """With nothing stored, the list command prints only the count."""
    exit_code = run(["list"], repository)

    assert exit_code == 0
    assert capsys.readouterr().out == "listed 0 transactions\n"


class UnreadableRepository(InMemoryTransactionRepository):
    """Raise a StorageError for each read, as a locked database can cause.

    The class gets the other methods of the port from the in-memory
    repository. Thus a new method in the port does not change this class.
    """

    def list_all(self) -> tuple[Transaction, ...]:
        """Raise a StorageError.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot read the transactions: database is locked")

    def list_exports(self) -> tuple[IngestedExport, ...]:
        """Raise a StorageError.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot read the exports: database is locked")


def test_list_storage_error_prints_the_error_and_returns_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A StorageError from the list command becomes one line on stderr and code 1."""
    exit_code = run(["list"], UnreadableRepository())

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "penniless: failed to list the transactions: "
        "cannot read the transactions: database is locked\n"
    )


def test_merchants_prints_each_merchant_key_and_its_count(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """Spellings of one merchant give one line. Keys align left, counts right."""
    descriptions = ("Transit 12", "TRANSIT", "Salary", "transit")
    repository.add_export(
        IngestedExport(
            sha256="a" * 64,
            name="export.csv",
            ingested_at=NOW,
            account=ACCOUNT,
            source="Revolut CSV",
        ),
        tuple(ExportRow(line=line, cells={}) for line in range(2, 6)),
        tuple(
            Transaction(
                account=ACCOUNT,
                started_on=date(2026, 10, 1),
                description=description,
                amount=Decimal("-38.00"),
                identity_key=f"key-{line}",
                source_row=SourceRow(sha256="a" * 64, line=line),
            )
            for line, description in enumerate(descriptions, start=2)
        ),
    )

    exit_code = run(["merchants"], repository)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "merchant key  transactions\n"
        "transit                  3\n"
        "salary                   1\n"
    )


def test_merchants_without_transactions_prints_only_the_header(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """With nothing stored, the table has only its header line."""
    exit_code = run(["merchants"], repository)

    assert exit_code == 0
    assert capsys.readouterr().out == "merchant key  transactions\n"


def test_merchants_storage_error_prints_the_error_and_returns_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A StorageError from the merchants command gives one line on stderr, code 1."""
    exit_code = run(["merchants"], UnreadableRepository())

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "penniless: failed to list the merchants: "
        "cannot read the transactions: database is locked\n"
    )


def test_exports_prints_each_ingested_file_once(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two ingests of one file give one line in the table of exports.

    The line has the time, the start of the hash, the source, the file name
    and the row count. The name is the file name without its folder. The
    fixture has 7 rows after its header, and the second ingest does not store
    them again.
    """
    sha256 = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    run(["ingest", str(FIXTURE), "--account", ACCOUNT], repository)
    run(["ingest", str(FIXTURE), "--account", ACCOUNT], repository)
    capsys.readouterr()

    exit_code = run(["exports"], repository)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "ingested at                sha256        source       name"
        "                rows\n"
        f"2026-12-17 10:00:00+00:00  {sha256[:12]}  Revolut CSV  revolut-export.csv"
        "     7\n"
    )


def test_exports_without_ingests_prints_only_the_header(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """With nothing ingested, the table has only its header line."""
    exit_code = run(["exports"], repository)

    assert exit_code == 0
    assert capsys.readouterr().out == "ingested at  sha256  source  name  rows\n"


def test_exports_storage_error_prints_the_error_and_returns_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A StorageError from the exports command becomes one line on stderr and code 1."""
    exit_code = run(["exports"], UnreadableRepository())

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "penniless: failed to list the exports: "
        "cannot read the exports: database is locked\n"
    )


class UnreadableRowsRepository(InMemoryTransactionRepository):
    """Raise a StorageError when it reads rows, as a locked database can cause.

    The class gets the other methods of the port from the in-memory
    repository. Thus a new method in the port does not change this class.
    """

    def list_rows(self, sha256: str) -> tuple[ExportRow, ...]:
        """Raise a StorageError.

        Args:
            sha256: The hash of the export. The stub does not use it.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot read the rows: database is locked")


def test_exports_rows_storage_error_prints_the_error_and_returns_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A StorageError from the rows of an export prints no table, only the error."""
    repository = with_account(UnreadableRowsRepository())
    run(["ingest", str(FIXTURE), "--account", ACCOUNT], repository)
    capsys.readouterr()

    exit_code = run(["exports"], repository)

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "penniless: failed to list the exports: "
        "cannot read the rows: database is locked\n"
    )


def test_report_monthly_prints_an_aligned_table(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """Text columns align left, amount columns align right, under a header."""
    report_queries = StubReportQueries(
        (
            MonthlyTotals(
                "revolut-main",
                date(2026, 9, 1),
                Decimal("25000.00"),
                Decimal("-38.00"),
                Decimal("5000.00"),
            ),
            MonthlyTotals(
                "seb",
                date(2026, 10, 1),
                Decimal("0.00"),
                Decimal("-1.50"),
                Decimal("-5000.00"),
            ),
        )
    )

    exit_code = run(["report", "monthly"], repository, report_queries)

    assert exit_code == 0
    assert capsys.readouterr().out == (
        "month    account         income  expense  transfer\n"
        "2026-09  revolut-main  25000.00   -38.00   5000.00\n"
        "2026-10  seb               0.00    -1.50  -5000.00\n"
    )


def test_report_monthly_without_transactions_prints_only_the_header(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no monthly totals, the table has only its header line."""
    exit_code = run(["report", "monthly"], repository)

    assert exit_code == 0
    assert capsys.readouterr().out == "month  account  income  expense  transfer\n"


def test_report_with_an_unknown_name_is_a_usage_error(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """Argparse rejects a report name that is not known, with code 2."""
    with pytest.raises(SystemExit) as excinfo:
        run(["report", "yearly"], repository)

    assert excinfo.value.code == 2
    assert "monthly" in capsys.readouterr().err


class UnreadableReportQueries(StubReportQueries):
    """Raise a StorageError from the monthly totals, as a locked database can cause."""

    def monthly_totals(self) -> tuple[MonthlyTotals, ...]:
        """Raise a StorageError.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot read the monthly totals: database is locked")


def test_report_storage_error_prints_the_error_and_returns_1(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """A StorageError from the report becomes one line on stderr and code 1."""
    exit_code = run(["report", "monthly"], repository, UnreadableReportQueries())

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "penniless: failed to make the monthly report: "
        "cannot read the monthly totals: database is locked\n"
    )


def test_add_account_registers_the_account_one_time(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """The second add of the same account tells that it is registered already."""
    exit_codes = [run(["add-account", "seb-debit"], repository) for _ in range(2)]

    assert exit_codes == [0, 0]
    assert capsys.readouterr().out == (
        "registered the account 'seb-debit'\n"
        "the account 'seb-debit' is registered already\n"
    )
    assert repository.list_accounts() == (ACCOUNT, "seb-debit")


def test_add_account_with_a_blank_name_is_a_usage_error(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """A blank name prints the rule of the service and returns 2."""
    exit_code = run(["add-account", " "], repository)

    assert exit_code == 2
    assert capsys.readouterr().err == (
        "penniless: account must not be blank, got ' '\n"
    )
    assert repository.list_accounts() == (ACCOUNT,)


def test_accounts_prints_each_registered_account_and_the_count(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """The accounts command prints one name on each line, sorted."""
    run(["add-account", "seb-debit"], repository)
    capsys.readouterr()

    exit_code = run(["accounts"], repository)

    assert exit_code == 0
    assert capsys.readouterr().out == (f"{ACCOUNT}\nseb-debit\nlisted 2 accounts\n")


def test_ingest_of_an_account_that_is_not_registered_prints_the_accounts(
    repository: TransactionRepository, capsys: pytest.CaptureFixture[str]
) -> None:
    """A misspelled account stores nothing, and the error tells how to fix it."""
    exit_code = run(["ingest", str(FIXTURE), "--account", "revolut-mian"], repository)

    assert exit_code == 1
    assert capsys.readouterr().err == (
        f"penniless: failed to ingest {FIXTURE}: account must be a registered"
        f" account, got 'revolut-mian'. Registered accounts: {ACCOUNT}. To add"
        " one, use: penniless add-account NAME\n"
    )
    assert repository.list_exports() == ()


def test_ingest_without_registered_accounts_tells_that_there_are_none(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The first ingest of a new database names no registered accounts."""
    run(["ingest", str(FIXTURE), "--account", ACCOUNT], InMemoryTransactionRepository())

    assert "Registered accounts: none." in capsys.readouterr().err


class AccountStorageErrorRepository(InMemoryTransactionRepository):
    """Raise a StorageError when it registers or reads accounts.

    The class gets the other methods of the port from the in-memory
    repository. Thus a new method in the port does not change this class.
    """

    def add_account(self, account: str) -> bool:
        """Raise a StorageError.

        Args:
            account: The account. The stub does not store it.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot register the account: database is locked")

    def list_accounts(self) -> tuple[str, ...]:
        """Raise a StorageError.

        Raises:
            StorageError: Always.
        """
        raise StorageError("cannot read the accounts: database is locked")


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        pytest.param(
            ["add-account", "seb-debit"],
            "failed to register the account: cannot register the account",
            id="add-account",
        ),
        pytest.param(
            ["accounts"],
            "failed to list the accounts: cannot read the accounts",
            id="accounts",
        ),
    ],
)
def test_account_storage_error_prints_the_error_and_returns_1(
    capsys: pytest.CaptureFixture[str], argv: list[str], message: str
) -> None:
    """A StorageError becomes one line on stderr and the exit code 1."""
    exit_code = run(argv, AccountStorageErrorRepository())

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == f"penniless: {message}: database is locked\n"
