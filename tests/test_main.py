"""Tests for the composition root.

The CLI tests cover the commands. These tests only show that main connects
the real adapters to the CLI, that the stored transactions and exports stay
in the database file between runs, that rebuild makes them again from the
stored rows, that the report and the merchant commands read them, that the
merchants stay through a rebuild and a backup file, that main chooses the
export reader for each export, and that main reads the arguments of the
process when the caller gives none.
"""

import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest
from seb_credit_workbook import (
    CARD_1,
    CARDHOLDER_1,
    FIXTURE_ROWS,
    data,
    export_rows,
    xlsx,
)

from penniless.main import main

FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"
OVERLAP_FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export-overlap.csv"
SEB_DEBIT_FIXTURE = Path(__file__).parent / "fixtures" / "seb-debit-export.csv"


def add_accounts(database_path: Path, *accounts: str) -> None:
    """Register the accounts, so that the test can ingest exports of them."""
    for account in accounts:
        assert main(["add-account", account], database_path=database_path) == 0


def test_main_ingests_an_export(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Main reads the fixture through the real adapters and returns 0."""
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "revolut-main")

    exit_code = main(
        ["ingest", str(FIXTURE), "--account", "revolut-main"],
        database_path=database_path,
    )

    assert exit_code == 0
    assert "4532.26" in capsys.readouterr().out


def test_transactions_stay_stored_between_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A second run of main lists the transactions that the first run ingested."""
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "revolut-main")
    main(
        ["ingest", str(FIXTURE), "--account", "revolut-main"],
        database_path=database_path,
    )
    capsys.readouterr()

    exit_code = main(["list"], database_path=database_path)

    output = capsys.readouterr().out
    assert exit_code == 0
    assert output.endswith("listed 5 transactions\n")
    assert output.count("\trevolut-main\t") == 5


def test_exports_lists_a_file_that_was_ingested_twice_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two runs that ingest the same file give one export in the register.

    Its row count is the line count of the file without the header, one time.
    """
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "revolut-main")
    for _ in range(2):
        main(
            ["ingest", str(FIXTURE), "--account", "revolut-main"],
            database_path=database_path,
        )
    capsys.readouterr()

    exit_code = main(["exports"], database_path=database_path)

    lines = capsys.readouterr().out.splitlines()
    assert exit_code == 0
    line_count = len(FIXTURE.read_bytes().splitlines())
    assert len(lines) == 2
    assert lines[1].split()[-2:] == ["revolut-export.csv", str(line_count - 1)]


def test_rebuild_after_the_transactions_are_wiped_gives_the_same_transactions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rebuild makes the deleted transactions again from the stored rows."""
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "revolut-main")
    main(
        ["ingest", str(FIXTURE), "--account", "revolut-main"],
        database_path=database_path,
    )
    capsys.readouterr()
    main(["list"], database_path=database_path)
    listed_after_ingest = capsys.readouterr().out
    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute("DELETE FROM transactions")

    exit_code = main(["rebuild"], database_path=database_path)
    main(["list"], database_path=database_path)

    assert exit_code == 0
    rebuild_output, *listed_after_rebuild = capsys.readouterr().out.splitlines(True)
    assert rebuild_output == "rebuilt 5 transactions from 1 exports, transfers 0\n"
    assert "".join(listed_after_rebuild) == listed_after_ingest


def test_rebuild_after_overlapping_exports_gives_the_ingested_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two overlapping exports give 5 and then 2 new transactions.

    A third ingest of the first export adds none. The rebuild converts the
    rows of both exports and stores 7 transactions, the same as the ingests.
    """
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "revolut-main")
    for export in (FIXTURE, OVERLAP_FIXTURE, FIXTURE):
        main(
            ["ingest", str(export), "--account", "revolut-main"],
            database_path=database_path,
        )
    main(["list"], database_path=database_path)
    *_, listed_after_ingest = capsys.readouterr().out.splitlines()

    exit_code = main(["rebuild"], database_path=database_path)
    main(["list"], database_path=database_path)

    rebuild_output, *_, listed_after_rebuild = capsys.readouterr().out.splitlines()
    assert exit_code == 0
    assert listed_after_ingest == "listed 7 transactions"
    assert rebuild_output == "rebuilt 7 transactions from 2 exports, transfers 0"
    assert listed_after_rebuild == listed_after_ingest


def test_report_monthly_reads_the_stored_transactions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """After an ingest, the monthly report has a row for the ingested account."""
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "revolut-main")
    main(
        ["ingest", str(FIXTURE), "--account", "revolut-main"],
        database_path=database_path,
    )
    capsys.readouterr()

    exit_code = main(["report", "monthly"], database_path=database_path)

    lines = capsys.readouterr().out.splitlines()
    assert exit_code == 0
    assert lines[0].split() == ["month", "account", "income", "expense", "transfer"]
    assert len(lines) > 1
    assert all(line.split()[1] == "revolut-main" for line in lines[1:])


def test_merchant_keys_reads_the_stored_transactions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """After an ingest, the merchant-keys command counts the stored transactions."""
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "revolut-main")
    main(
        ["ingest", str(FIXTURE), "--account", "revolut-main"],
        database_path=database_path,
    )
    capsys.readouterr()

    exit_code = main(["merchant-keys"], database_path=database_path)

    lines = capsys.readouterr().out.splitlines()
    assert exit_code == 0
    assert lines[0].split() == ["merchant", "key", "merchant", "transactions"]
    assert lines[1].split() == ["transit", "2"]
    assert sum(int(line.split()[-1]) for line in lines[1:]) == 5


@pytest.fixture
def run_commands(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> Callable[..., str]:
    """Give a function that runs one successful command and returns its stdout.

    The database has the registered account revolut-main and the fixture
    export, ingested before any merchant exists.
    """
    database_path = tmp_path / "penniless.sqlite"

    def run_command(*argv: str) -> str:
        capsys.readouterr()
        assert main(list(argv), database_path=database_path) == 0
        return capsys.readouterr().out

    run_command("add-account", "revolut-main")
    run_command("ingest", str(FIXTURE), "--account", "revolut-main")
    return run_command


def test_two_keys_aliased_to_one_merchant_and_a_backup_round_trip(
    tmp_path: Path, run_commands: Callable[..., str]
) -> None:
    """The check of the roadmap step, through the real adapters.

    Two keys aliased to one merchant show as one merchant with the sum of
    their counts. The aliases apply to the transactions that were ingested
    before them. Export, delete all merchants, import gives the same list and
    the same file.
    """
    run_commands("add-merchant", "Errands")
    run_commands("add-merchant", "Unused")
    assert run_commands("alias", "Errands", "TRANSIT 42") == (
        "gave the merchant key 'transit' to 'Errands'\n"
    )
    run_commands("alias", "Errands", "Pizza Place")
    merchants = run_commands("merchants")
    assert merchants == (
        "merchant  aliases  transactions\n"
        "Errands         2             3\n"
        "Unused          0             0\n"
    )

    backup = tmp_path / "merchants.json"
    assert run_commands("export-merchants", str(backup)) == (
        f"exported 2 merchants with 2 aliases to {backup}\n"
    )
    run_commands("delete-merchant", "Errands")
    run_commands("delete-merchant", "Unused")
    assert run_commands("merchants") == "merchant  aliases  transactions\n"

    assert run_commands("import-merchants", str(backup)) == (
        f"imported {backup}: now 2 merchants with 2 aliases\n"
    )
    assert run_commands("merchants") == merchants
    second_backup = tmp_path / "merchants-again.json"
    run_commands("export-merchants", str(second_backup))
    assert second_backup.read_bytes() == backup.read_bytes()


def test_a_rebuild_keeps_the_merchants_and_their_aliases(
    run_commands: Callable[..., str],
) -> None:
    """The merchants are owner data. A rebuild replaces only the transactions."""
    run_commands("add-merchant", "Errands")
    run_commands("alias", "Errands", "Transit")
    merchants = run_commands("merchants")
    merchant_keys = run_commands("merchant-keys")

    run_commands("rebuild")

    assert run_commands("merchants") == merchants
    assert run_commands("merchant-keys") == merchant_keys
    assert merchant_keys.splitlines()[1].split() == ["transit", "Errands", "2"]


def test_report_monthly_shows_the_account_of_each_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A Revolut, an SEB debit and an SEB credit export give three accounts.

    The ingest command does not name the source. Main chooses the export
    reader for each export. A rebuild converts each export again with the
    export reader of its source, and the report stays the same. The SEB
    credit export has a payment, a refund and purchases in October 2026. The
    SEB debit account pays the card bill on the same day, so the payment is a
    transfer and not income.
    """
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "revolut", "seb-debit", "seb-credit")
    seb_credit_export = tmp_path / "transactions.xlsx"
    seb_credit_export.write_bytes(xlsx(FIXTURE_ROWS))
    ingest_exit_codes = [
        main(
            ["ingest", str(export), "--account", account],
            database_path=database_path,
        )
        for export, account in (
            (FIXTURE, "revolut"),
            (SEB_DEBIT_FIXTURE, "seb-debit"),
            (seb_credit_export, "seb-credit"),
        )
    ]
    capsys.readouterr()

    exit_code = main(["report", "monthly"], database_path=database_path)
    report = capsys.readouterr().out
    main(["rebuild"], database_path=database_path)
    capsys.readouterr()
    main(["report", "monthly"], database_path=database_path)

    assert ingest_exit_codes == [0, 0, 0]
    assert exit_code == 0
    lines = [line.split() for line in report.splitlines()[1:]]
    assert {line[1] for line in lines} == {"revolut", "seb-debit", "seb-credit"}
    assert [line for line in lines if line[1] != "revolut"] == [
        ["2026-10", "seb-credit", "24.80", "-6567.64", "12000.00"],
        ["2026-10", "seb-debit", "53722.00", "-1729.00", "-12000.00"],
    ]
    assert capsys.readouterr().out == report


def test_a_top_up_from_the_card_account_to_revolut_is_a_transfer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The SEB credit card pays 5000.00 to Revolut on the day of the top-up.

    Before the card export is ingested, the top-up is Revolut income. The
    ingest of the card export pairs the two sides. Then the report gives the
    top-up in the transfer column, and the Revolut income and the card expense
    do not include it. A rebuild gives the same pair and the same report.
    """
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "revolut", "seb-credit")
    seb_credit_export = tmp_path / "top-up.xlsx"
    seb_credit_export.write_bytes(
        xlsx(
            export_rows(
                cards=[
                    (
                        CARD_1,
                        CARDHOLDER_1,
                        [data("2026-10-07", "2026-10-08", "REVOLUT**1111*", 5000)],
                    )
                ]
            )
        )
    )

    def run(*argv: str) -> str:
        main(list(argv), database_path=database_path)
        return capsys.readouterr().out

    revolut_ingest = run("ingest", str(FIXTURE), "--account", "revolut")
    report_before = run("report", "monthly")
    card_ingest = run("ingest", str(seb_credit_export), "--account", "seb-credit")
    report_after = run("report", "monthly")
    rebuild = run("rebuild")
    report_after_rebuild = run("report", "monthly")

    assert revolut_ingest.endswith(", transfers 0\n")
    assert report_before == (
        "month    account   income  expense  transfer\n"
        "2026-10  revolut  5000.00  -467.74      0.00\n"
    )
    assert card_ingest == (
        "ingested: inserted 1 / updated 0 / skipped 0, total -5000.00, transfers 1\n"
    )
    assert report_after == (
        "month    account     income  expense  transfer\n"
        "2026-10  revolut       0.00  -467.74   5000.00\n"
        "2026-10  seb-credit    0.00     0.00  -5000.00\n"
    )
    assert rebuild == "rebuilt 6 transactions from 2 exports, transfers 1\n"
    assert report_after_rebuild == report_after


def test_ingest_of_an_export_from_an_unknown_source_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No export reader recognizes the export. Main returns 1 and stores nothing."""
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "seb-credit")
    export_path = tmp_path / "statement.xlsx"
    export_path.write_bytes(b"PK\x03\x04\x14\x00\x06\x00\x08\x00\xee\x9d")

    exit_code = main(
        ["ingest", str(export_path), "--account", "seb-credit"],
        database_path=database_path,
    )
    error = capsys.readouterr().err
    main(["exports"], database_path=database_path)

    assert exit_code == 1
    assert error == (
        f"penniless: failed to load {export_path}: Unknown source: export must be"
        " from one of the sources Revolut CSV, SEB debit CSV, SEB credit XLSX, got"
        " none of them\n"
    )
    assert capsys.readouterr().out == "ingested at  sha256  source  name  rows\n"


def test_an_account_stays_registered_between_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An account that one run registers lets a later run ingest its export."""
    database_path = tmp_path / "penniless.sqlite"
    misspelled = main(
        ["ingest", str(FIXTURE), "--account", "revolut-main"],
        database_path=database_path,
    )
    add_accounts(database_path, "revolut-main")
    ingested = main(
        ["ingest", str(FIXTURE), "--account", "revolut-main"],
        database_path=database_path,
    )
    capsys.readouterr()

    main(["accounts"], database_path=database_path)

    assert (misspelled, ingested) == (1, 0)
    assert capsys.readouterr().out == "revolut-main\nlisted 1 accounts\n"


def test_main_makes_the_database_in_the_data_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a database path, main uses data/penniless.sqlite in this folder."""
    monkeypatch.chdir(tmp_path)

    exit_code = main(["list"])

    assert exit_code == 0
    assert (tmp_path / "data" / "penniless.sqlite").is_file()


def test_main_without_argv_reads_the_arguments_of_the_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The entry point calls main() without arguments, so main uses sys.argv[1:].

    The export does not exist. The CLI names it in its error, which shows that
    the arguments from sys.argv reached the CLI.
    """
    monkeypatch.setattr(
        sys, "argv", ["penniless", "ingest", "no-such-export.csv", "--account", "x"]
    )

    exit_code = main(database_path=tmp_path / "penniless.sqlite")

    assert exit_code == 2
    assert "no-such-export.csv" in capsys.readouterr().err
