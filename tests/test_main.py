"""Tests for the composition root.

The CLI tests cover the commands. These tests only show that main connects
the real adapters to the CLI, that the stored data stays in the database file
between runs, that rebuild makes the transactions again from the stored exports,
that the report and the merchant commands read them, that main has an
export reader for each account type, and that main reads the arguments of the
process when the caller gives none.
"""

import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from cli_runner import OCTOBER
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


def add_accounts(database_path: Path, *account_types: str) -> None:
    """Register one account for each type. The type is also its name."""
    for name in account_types:
        command = ["account", "add", name, "--type", name]
        assert main(command, database_path=database_path) == 0


def test_rebuild_after_overlapping_exports_gives_the_ingested_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two overlapping exports give 5 and then 2 new transactions.

    A third ingest of the first export adds none. The rebuild reads
    both exports again and stores 7 transactions, the same as the ingests.
    """
    database_path = tmp_path / "penniless.sqlite"
    add_accounts(database_path, "revolut")
    for export in (FIXTURE, OVERLAP_FIXTURE, FIXTURE):
        main(
            ["export", "add", str(export), "--account", "revolut", *OCTOBER],
            database_path=database_path,
        )
    main(["transaction", "list"], database_path=database_path)
    *_, listed_after_ingest = capsys.readouterr().out.splitlines()

    exit_code = main(["transaction", "rebuild"], database_path=database_path)
    main(["transaction", "list"], database_path=database_path)

    rebuild_output, *_, listed_after_rebuild = capsys.readouterr().out.splitlines()
    assert exit_code == 0
    assert listed_after_ingest == "listed 7 transactions"
    assert rebuild_output == "rebuilt 7 transactions from 2 exports, transfers 0"
    assert listed_after_rebuild == listed_after_ingest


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

    run_command("account", "add", "revolut-main", "--type", "revolut")
    run_command("export", "add", str(FIXTURE), "--account", "revolut-main", *OCTOBER)
    return run_command


def test_merchants_and_categories_and_a_backup_round_trip(
    tmp_path: Path, run_commands: Callable[..., str]
) -> None:
    """The merchant list works through the real adapters.

    Two descriptions of one merchant show as one merchant with the sum of
    their counts, and its category counts the same transactions. The aliases
    and the category apply to the transactions that were ingested before them.
    Export, delete all merchants and categories, import gives the same list
    and the same file, also for a category that no merchant has.
    """
    automatic = run_commands("merchant", "list")
    assert run_commands("merchant", "add-alias", "Errands", "TRANSIT") == (
        "gave the alias 'TRANSIT' to 'Errands'\n"
    )
    run_commands("merchant", "add-alias", "Errands", "Pizza Place")
    run_commands("category", "add", "Daily", "--kind", "expense")
    run_commands("category", "add", "Rent", "--kind", "expense")
    run_commands("merchant", "set-category", "Errands", "Daily")
    merchants = run_commands("merchant", "list")
    assert merchants == (
        "merchant         category  aliases  transactions\n"
        "Errands          Daily           2             3\n"
        "Software Co                      0             1\n"
        "Top-up by *1111                  0             1\n"
    )
    categories = run_commands("category", "list")
    assert categories == (
        "category  kind     merchants  transactions\n"
        "Daily     expense          1             3\n"
        "Rent      expense          0             0\n"
    )

    backup = tmp_path / "merchants.json"
    assert run_commands("merchant", "export", str(backup)) == (
        f"exported 2 categories and 1 merchant with 2 aliases to {backup}\n"
    )
    run_commands("merchant", "remove", "Errands")
    run_commands("category", "remove", "Daily")
    run_commands("category", "remove", "Rent")
    assert run_commands("merchant", "list") == automatic
    assert run_commands("category", "list") == (
        "category  kind  merchants  transactions\n"
    )

    assert run_commands("merchant", "import", str(backup)) == (
        f"imported {backup}: now 2 categories and 1 merchant with 2 aliases\n"
    )
    assert run_commands("merchant", "list") == merchants
    assert run_commands("category", "list") == categories
    second_backup = tmp_path / "merchants-again.json"
    run_commands("merchant", "export", str(second_backup))
    assert second_backup.read_bytes() == backup.read_bytes()


def test_report_by_account_shows_the_account_of_each_type(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A Revolut, an SEB debit and an SEB credit export give three accounts.

    The type of the account chooses the export reader for each export, also
    in a rebuild, so the report stays the same. The SEB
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
            ["export", "add", str(export), "--account", account, *OCTOBER],
            database_path=database_path,
        )
        for export, account in (
            (FIXTURE, "revolut"),
            (SEB_DEBIT_FIXTURE, "seb-debit"),
            (seb_credit_export, "seb-credit"),
        )
    ]
    capsys.readouterr()

    exit_code = main(["report", "by-account"], database_path=database_path)
    report = capsys.readouterr().out
    main(["transaction", "rebuild"], database_path=database_path)
    capsys.readouterr()
    main(["report", "by-account"], database_path=database_path)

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

    revolut_ingest = run(
        "export", "add", str(FIXTURE), "--account", "revolut", *OCTOBER
    )
    report_before = run("report", "by-account")
    card_ingest = run(
        "export", "add", str(seb_credit_export), "--account", "seb-credit", *OCTOBER
    )
    report_after = run("report", "by-account")
    rebuild = run("transaction", "rebuild")
    report_after_rebuild = run("report", "by-account")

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


def test_main_makes_the_database_in_the_data_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a database path, main uses data/penniless.sqlite in this folder."""
    monkeypatch.chdir(tmp_path)

    exit_code = main(["transaction", "list"])

    assert exit_code == 0
    assert (tmp_path / "data" / "penniless.sqlite").is_file()


@pytest.mark.parametrize(
    ("argv", "exit_code"), [(["--help"], "0"), (["no-such-command"], "2")]
)
def test_main_makes_no_database_without_a_command_to_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argv: list[str], exit_code: str
) -> None:
    """The help text and invalid arguments leave the current folder as it is."""
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit, match=exit_code):
        main(argv)

    assert list(tmp_path.iterdir()) == []


def test_main_without_argv_reads_the_arguments_of_the_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The entry point calls main() without arguments, so main uses sys.argv[1:].

    The export does not exist. The CLI names it in its error, which shows that
    the arguments from sys.argv reached the CLI.
    """
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "penniless",
            "export",
            "add",
            "no-such-export.csv",
            "--account",
            "x",
            *OCTOBER,
        ],
    )

    exit_code = main(database_path=tmp_path / "penniless.sqlite")

    assert exit_code == 2
    assert "no-such-export.csv" in capsys.readouterr().err
