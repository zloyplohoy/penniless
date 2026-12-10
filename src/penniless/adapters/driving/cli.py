"""The command line. It is a driving adapter: it calls the services of the core."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from penniless.ports import InvalidExportError, StorageError
from penniless.services.ingest_service import IngestService


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="penniless",
        description="Penniless is a personal finance app.",
        suggest_on_error=True,
    )
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser(
        "ingest", help="Read an export and store its transactions."
    )
    ingest.add_argument("export", type=Path, help="The path of the export file.")
    ingest.add_argument(
        "--account",
        required=True,
        help="The account of the transactions in the export.",
    )
    return parser


def _print_error(message: str) -> None:
    print(f"penniless: {message}", file=sys.stderr)


def run(argv: Sequence[str], ingest_service: IngestService) -> int:
    """Run one command of the command line and return its exit code.

    The command prints its result to stdout.

    Args:
        argv: The arguments of the command line, without the program name.
        ingest_service: The service that the ingest command uses.

    Returns:
        The exit code. 0 tells that the command was successful.

    Raises:
        SystemExit: If the arguments are not valid, with the exit code 2,
            or after the help text, with the exit code 0. argparse prints
            the message.
    """
    args = _build_parser().parse_args(argv)

    # The parser accepts only the ingest command, thus it is the command to run.
    export_path: Path = args.export
    account_name: str = args.account

    try:
        export_file = export_path.open("rb")
    except OSError as err:
        _print_error(f"cannot open {export_path}: {err.strerror}")
        return 2

    try:
        with export_file:
            report = ingest_service.ingest(export_file, account_name)
    except InvalidExportError as err:
        _print_error(f"failed to load {export_path}: {err}")
        return 1
    except StorageError as err:
        _print_error(f"failed to ingest {export_path}: {err}")
        return 1

    print(f"ingested {report.inserted} transactions, total {report.total}")
    return 0
