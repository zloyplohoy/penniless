"""The composition root and the entry point of the command line.

This is the only module that builds concrete adapters.
"""

import sys
from collections.abc import Sequence

from penniless.adapters.driven.in_memory_transaction_repository import (
    InMemoryTransactionRepository,
)
from penniless.adapters.driven.revolut_export_reader import RevolutExportReader
from penniless.adapters.driving import cli
from penniless.services.ingest_service import IngestService


def main(argv: Sequence[str] | None = None) -> int:
    """Build the adapters and the services, and run one command.

    Args:
        argv: The arguments of the command line, without the program name.
            If it is None, main uses the arguments of the process
            (``sys.argv[1:]``). The entry point gives None.

    Returns:
        The exit code of the command.
    """
    in_memory_transaction_repository = InMemoryTransactionRepository()

    revolut_export_reader = RevolutExportReader()
    revolut_ingest_service = IngestService(
        revolut_export_reader, in_memory_transaction_repository
    )

    if argv is None:
        argv = sys.argv[1:]

    return cli.run(argv, ingest_service=revolut_ingest_service)
