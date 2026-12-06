"""Tests for the composition root.

The CLI tests cover the commands. These tests only show that main connects
the real adapters to the CLI, and that main reads the arguments of the
process when the caller gives none.
"""

import sys
from pathlib import Path

import pytest

from penniless.main import main

FIXTURE = Path(__file__).parent / "fixtures" / "revolut-export.csv"


def test_main_ingests_an_export(capsys: pytest.CaptureFixture[str]) -> None:
    """Main reads the fixture through the real adapters and returns 0."""
    exit_code = main(["ingest", str(FIXTURE), "--account", "revolut-main"])

    assert exit_code == 0
    assert "4532.26" in capsys.readouterr().out


def test_main_without_argv_reads_the_arguments_of_the_process(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The entry point calls main() without arguments, so main uses sys.argv[1:].

    The export does not exist. The CLI names it in its error, which shows that
    the arguments from sys.argv reached the CLI.
    """
    monkeypatch.setattr(
        sys, "argv", ["penniless", "ingest", "no-such-export.csv", "--account", "x"]
    )

    exit_code = main()

    assert exit_code == 2
    assert "no-such-export.csv" in capsys.readouterr().err
