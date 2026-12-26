"""Tests for the merchant and category commands of the command line.

The services run on the SQLite adapters of a database in memory, because only
the storage gives the merchant of a transaction. The fixture export has the
descriptions Transit (2 transactions), Pizza Place, Software Co and Top-up by
*1111 (1 transaction each).
"""

import sqlite3
from pathlib import Path

import pytest
from cli_runner import OCTOBER, run_cli

FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"


def succeed(
    argv: list[str],
    connection: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
) -> str:
    """Run one command that must succeed, and return what it printed."""
    capsys.readouterr()
    assert run_cli(argv, connection) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    return captured.out


def fail(
    argv: list[str],
    connection: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    exit_code: int,
) -> str:
    """Run one command that must fail with the exit code, and return stderr."""
    capsys.readouterr()
    assert run_cli(argv, connection) == exit_code
    captured = capsys.readouterr()
    assert captured.out == ""
    return captured.err


def test_add_category_adds_the_name_one_time(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The second add tells that the name exists, and succeeds."""
    command = ["category", "add", "Food", "--kind", "expense"]
    assert succeed(command, connection, capsys) == "added the category 'Food'\n"
    assert succeed(command, connection, capsys) == (
        "the category 'Food' exists already\n"
    )


def test_add_category_when_there_is_no_space_tells_how_to_delete_one(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """A category that exists already needs no space."""
    for number in range(15):
        command = ["category", "add", f"Category {number}", "--kind", "income"]
        succeed(command, connection, capsys)

    assert succeed(command, connection, capsys) == (
        "the category 'Category 14' exists already\n"
    )
    new = ["category", "add", "Food", "--kind", "expense"]
    assert fail(new, connection, capsys, 1) == (
        "penniless: there can be only 15 categories. To delete one, use:"
        " penniless category remove CATEGORY\n"
    )
    assert "Food" not in succeed(["category", "list"], connection, capsys)


@pytest.mark.parametrize(
    ("command", "field"),
    [
        (["merchant", "add-alias", " ", "Grocer 12"], "name"),
        (["merchant", "add-alias", "Grocer", " "], "alias"),
        (["merchant", "rename", "Grocer", " "], "name"),
        (["category", "add", " ", "--kind", "expense"], "category"),
    ],
)
def test_a_blank_name_or_alias_is_a_usage_error(
    connection: sqlite3.Connection,
    capsys: pytest.CaptureFixture[str],
    command: list[str],
    field: str,
) -> None:
    """A blank text gives the rule on stderr and code 2."""
    assert fail(command, connection, capsys, 2) == (
        f"penniless: {field} must not be blank, got ' '\n"
    )


def test_merchant_remove_removes_a_known_merchant(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """A known merchant is removed. An unknown name fails with code 1."""
    succeed(["merchant", "add-alias", "Grocer", "GROCER 12"], connection, capsys)

    assert succeed(["merchant", "remove", "Grocer"], connection, capsys) == (
        "removed the merchant 'Grocer' and its aliases\n"
    )
    assert fail(["merchant", "remove", "Grocer"], connection, capsys, 1) == (
        "penniless: failed to remove the merchant: no merchant has the name 'Grocer'\n"
    )


def test_merchant_rename_changes_the_name_in_the_list(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown name and a name of a different merchant fail with code 1."""
    succeed(["merchant", "add-alias", "Grocr", "GROCER 12"], connection, capsys)
    succeed(["merchant", "add-alias", "Shop", "SHOP 12"], connection, capsys)

    assert succeed(["merchant", "rename", "Grocr", "Grocer"], connection, capsys) == (
        "renamed the merchant 'Grocr' to 'Grocer'\n"
    )
    assert fail(["merchant", "rename", "Grocr", "Store"], connection, capsys, 1) == (
        "penniless: failed to rename the merchant: name must be the name of a"
        " merchant, got 'Grocr'. To see the merchants, use: penniless merchant list\n"
    )
    assert fail(["merchant", "rename", "Grocer", "shop"], connection, capsys, 1) == (
        "penniless: failed to rename the merchant: a different merchant has the name"
        " 'shop'. To move a description to it, use: penniless merchant add-alias NAME"
        " ALIAS\n"
    )


def test_alias_tells_the_merchant_that_the_description_moved_from(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command adds a new merchant, and tells when it removes the old one."""
    assert succeed(
        ["merchant", "add-alias", "Shop", "GROCER 12"], connection, capsys
    ) == ("gave the alias 'GROCER 12' to 'Shop'\n")
    succeed(["merchant", "add-alias", "Shop", "Grocer 13"], connection, capsys)

    assert succeed(
        ["merchant", "add-alias", "Grocer", "Grocer 12"], connection, capsys
    ) == ("gave the alias 'Grocer 12' to 'Grocer', moved from 'Shop'\n")
    assert succeed(
        ["merchant", "add-alias", "Grocer", "Grocer 13"], connection, capsys
    ) == (
        "gave the alias 'Grocer 13' to 'Grocer', moved from 'Shop'. Removed the"
        " merchant 'Shop', which has no more aliases\n"
    )


def test_remove_alias_removes_the_alias_one_time(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An alias that no merchant has fails with code 1."""
    succeed(["merchant", "add-alias", "Grocer", "Grocer 12"], connection, capsys)
    succeed(["merchant", "add-alias", "Grocer", "Grocer 13"], connection, capsys)

    assert succeed(["merchant", "remove-alias", "GROCER 12"], connection, capsys) == (
        "removed the alias 'GROCER 12' from 'Grocer'\n"
    )
    assert fail(["merchant", "remove-alias", "GROCER 12"], connection, capsys, 1) == (
        "penniless: failed to remove the alias: no merchant has the alias 'GROCER 12'\n"
    )
    assert succeed(["merchant", "remove-alias", "GROCER 13"], connection, capsys) == (
        "removed the alias 'GROCER 13' from 'Grocer'. Removed the merchant"
        " 'Grocer', which has no more aliases\n"
    )


def test_categorize_and_uncategorize_change_the_tables(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tables show the category of the transactions that are stored already.

    A merchant without a category has an empty category cell. Software Co is
    an automatic merchant until it gets a category. The delete of a
    category tells that its merchants stay.
    """
    succeed(["account", "add", "revolut-main", "--type", "revolut"], connection, capsys)
    succeed(
        ["export", "add", str(FIXTURE), "--account", "revolut-main", *OCTOBER],
        connection,
        capsys,
    )
    for name, text in (("Commute", "Transit"), ("Pizza", "Pizza Place")):
        succeed(["merchant", "add-alias", name, text], connection, capsys)
    for name in ("Eating out", "Travel"):
        succeed(["category", "add", name, "--kind", "expense"], connection, capsys)

    assert succeed(
        ["merchant", "set-category", "Commute", "Travel"], connection, capsys
    ) == ("gave the category 'Travel' to 'Commute'\n")
    succeed(["merchant", "set-category", "Pizza", "Eating out"], connection, capsys)
    assert succeed(["merchant", "unset-category", "Pizza"], connection, capsys) == (
        "the merchant 'Pizza' has no category now\n"
    )
    assert succeed(["merchant", "list"], connection, capsys) == (
        "merchant         category  aliases  transactions\n"
        "Commute          Travel          1             2\n"
        "Pizza                            1             1\n"
        "Software Co                      0             1\n"
        "Top-up by *1111                  0             1\n"
    )
    assert succeed(["category", "list"], connection, capsys) == (
        "category    kind     merchants  transactions\n"
        "Travel      expense          1             2\n"
        "Eating out  expense          0             0\n"
    )
    assert succeed(["report", "by-category"], connection, capsys) == (
        "month    category   income  expense    total\n"
        "2026-10  Travel       0.00   -76.00   -76.00\n"
        "2026-10            5000.00  -391.74  4608.26\n"
    )
    assert succeed(["report", "uncategorized-merchants"], connection, capsys) == (
        "merchant         transactions    total\n"
        "Pizza                       1  -237.00\n"
        "Software Co                 1  -154.74\n"
        "Top-up by *1111             1  5000.00\n"
    )
    succeed(
        ["merchant", "set-category", "software co", "Eating out"], connection, capsys
    )
    assert "Software Co      Eating out        1             1\n" in succeed(
        ["merchant", "list"], connection, capsys
    )
    succeed(["merchant", "remove-alias", "Software Co"], connection, capsys)
    assert succeed(["category", "remove", "Travel"], connection, capsys) == (
        "removed the category 'Travel'. Its merchants stay, without a category\n"
    )
    assert succeed(["category", "list"], connection, capsys) == (
        "category    kind     merchants  transactions\n"
        "Eating out  expense          0             0\n"
    )


def test_an_unknown_merchant_or_category_tells_what_to_do(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown name gives code 1 and the command that helps."""
    unknown_merchant = (
        "penniless: failed to set the category: name must be the name of a merchant,"
        " got 'Grocer'. To see the merchants, use: penniless merchant list\n"
    )
    succeed(["category", "add", "Food", "--kind", "expense"], connection, capsys)
    assert fail(
        ["merchant", "set-category", "Grocer", "Food"], connection, capsys, 1
    ) == (unknown_merchant)
    assert (
        fail(["merchant", "unset-category", "Grocer"], connection, capsys, 1)
        == unknown_merchant
    )

    succeed(["merchant", "add-alias", "Grocer", "grocer"], connection, capsys)
    assert fail(
        ["merchant", "set-category", "Grocer", "Fod"], connection, capsys, 1
    ) == (
        "penniless: failed to set the category: category must be the name of a"
        " category, got 'Fod'. To add the category, use: penniless category add"
        " NAME --kind KIND\n"
    )


def test_add_category_without_a_kind_names_the_kinds(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The app does not guess a kind. A bad kind gives the three choices."""
    with pytest.raises(SystemExit, match="2"):
        run_cli(["category", "add", "Salary"], connection)
    assert "required: --kind" in capsys.readouterr().err

    with pytest.raises(SystemExit, match="2"):
        run_cli(["category", "add", "Salary", "--kind", "spend"], connection)
    error = capsys.readouterr().err
    assert all(kind in error for kind in ("income", "expense", "transfer"))


def test_set_kind_corrects_the_reports_of_stored_transactions(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """The top-up has no other side, so first it counts as an expense by mistake.

    A second add with the right kind tells which command corrects it.
    """
    succeed(["account", "add", "revolut-main", "--type", "revolut"], connection, capsys)
    succeed(
        ["export", "add", str(FIXTURE), "--account", "revolut-main", *OCTOBER],
        connection,
        capsys,
    )
    succeed(["merchant", "add-alias", "Bank", "Top-up by *1111"], connection, capsys)
    succeed(["category", "add", "Own", "--kind", "expense"], connection, capsys)
    succeed(["merchant", "set-category", "Bank", "Own"], connection, capsys)
    header = "month    account       income  expense  transfer\n"
    assert succeed(["report", "by-account"], connection, capsys) == (
        f"{header}2026-10  revolut-main    0.00  4532.26      0.00\n"
    )

    add_again = ["category", "add", "Own", "--kind", "transfer"]
    assert fail(add_again, connection, capsys, 1) == (
        "penniless: the category 'Own' exists already with the kind 'expense', got"
        " 'transfer'. To change it, use: penniless category set-kind CATEGORY KIND\n"
    )
    assert succeed(["category", "set-kind", "Own", "transfer"], connection, capsys) == (
        "gave the kind 'transfer' to the category 'Own'\n"
    )

    assert succeed(["report", "by-account"], connection, capsys) == (
        f"{header}2026-10  revolut-main    0.00  -467.74   5000.00\n"
    )


def test_set_kind_of_an_unknown_category_tells_how_to_add_it(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown name gives code 1 and the command that adds it."""
    assert fail(["category", "set-kind", "Food", "expense"], connection, capsys, 1) == (
        "penniless: failed to set the kind: category must be the name of a category,"
        " got 'Food'. To add the category, use: penniless category add NAME --kind"
        " KIND\n"
    )


def test_remove_of_an_unknown_category_fails(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown name fails with code 1."""
    assert fail(["category", "remove", "Food"], connection, capsys, 1) == (
        "penniless: failed to remove the category: no category has the name 'Food'\n"
    )


def test_the_lists_of_an_empty_database_print_only_the_header(
    connection: sqlite3.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without stored data, each table has only its header."""
    assert succeed(["merchant", "list"], connection, capsys) == (
        "merchant  category  aliases  transactions\n"
    )
    assert succeed(["category", "list"], connection, capsys) == (
        "category  kind  merchants  transactions\n"
    )


def test_export_replaces_a_longer_file(
    connection: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An export to an existing file leaves nothing of the older content."""
    backup = tmp_path / "merchants.json"
    backup.write_text("an older backup that is longer than the new one" * 10)
    new_file = tmp_path / "new.json"
    succeed(["merchant", "add-alias", "Grocer", "grocer"], connection, capsys)
    succeed(["merchant", "add-alias", "Grocer", "grocer northside"], connection, capsys)

    assert succeed(["merchant", "export", str(backup)], connection, capsys) == (
        f"exported 0 categories and 1 merchant with 2 aliases to {backup}\n"
    )
    succeed(["merchant", "export", str(new_file)], connection, capsys)
    assert backup.read_bytes() == new_file.read_bytes()


def test_a_count_of_one_takes_the_singular_noun(
    connection: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One of each reads "1 category and 1 merchant with 1 alias"."""
    backup = tmp_path / "merchants.json"
    succeed(["category", "add", "Food", "--kind", "expense"], connection, capsys)
    succeed(["merchant", "add-alias", "Grocer", "grocer"], connection, capsys)

    assert succeed(["merchant", "export", str(backup)], connection, capsys) == (
        f"exported 1 category and 1 merchant with 1 alias to {backup}\n"
    )


def test_import_of_a_bad_file_prints_the_problem_and_returns_1(
    connection: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A bad file gives the problem on stderr and code 1."""
    bad = tmp_path / "merchants.json"
    bad.write_text(
        '{"format": "penniless merchant list", "version": 3, "categories": [],'
        ' "merchants": ['
        '{"name": "Grocer", "aliases": ["grocer"], "category": null},'
        ' {"name": "Shop", "aliases": ["grocer"], "category": null}]}'
    )

    assert fail(["merchant", "import", str(bad)], connection, capsys, 1) == (
        f"penniless: failed to import {bad}: merchant list: alias must belong to"
        " one merchant, got 'grocer' in 'Grocer' and in 'Shop'\n"
    )


def test_a_file_path_that_cannot_be_used_is_a_usage_error(
    connection: sqlite3.Connection,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A missing file to import, and a folder to export to, give code 2."""
    missing = tmp_path / "missing.json"

    assert fail(["merchant", "import", str(missing)], connection, capsys, 2) == (
        f"penniless: cannot open {missing}: No such file or directory\n"
    )
    assert fail(["merchant", "export", str(tmp_path)], connection, capsys, 2) == (
        f"penniless: cannot write {tmp_path}: Is a directory\n"
    )


def test_a_storage_error_of_an_export_keeps_the_older_backup(
    closed: sqlite3.Connection, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file is written only after the merchants are read."""
    backup = tmp_path / "merchants.json"
    backup.write_text("older backup")

    fail(["merchant", "export", str(backup)], closed, capsys, 1)

    assert backup.read_text() == "older backup"
