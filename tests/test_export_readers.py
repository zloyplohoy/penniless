"""Tests that hold for each adapter of the ExportReader port."""

from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import permutations
from pathlib import Path

import pytest
from seb_credit_workbook import FIXTURE_ROWS, xlsx

from penniless.adapters.driven.revolut_export_reader import RevolutExportReader
from penniless.adapters.driven.seb_credit_export_reader import SebCreditExportReader
from penniless.adapters.driven.seb_debit_export_reader import SebDebitExportReader
from penniless.domain import IngestedExport
from penniless.ports import ExportReader, InvalidExportError

FIXTURES = Path(__file__).parent / "fixtures"
REVOLUT_EXPORT = (FIXTURES / "revolut-export.csv").read_bytes()
SEB_DEBIT_EXPORT = (FIXTURES / "seb-debit-export.csv").read_bytes()
SEB_CREDIT_GROCERY_LINE = 13


@dataclass(frozen=True, slots=True)
class Source:
    """A source, its export reader, and two exports of it.

    ``export`` is valid. ``bad_number`` has text in the first amount cell, so
    the reader gets an error from the number parser.
    """

    reader: ExportReader
    export: bytes
    bad_number: bytes


def seb_credit_with_text_belopp() -> bytes:
    """Make the SEB credit fixture with text in Belopp of its first purchase."""
    rows = list(FIXTURE_ROWS)
    purchase = rows[SEB_CREDIT_GROCERY_LINE - 1]
    rows[SEB_CREDIT_GROCERY_LINE - 1] = [*purchase[:6], "abc", *purchase[7:]]
    return xlsx(rows)


SOURCES = {
    "revolut": Source(
        RevolutExportReader(),
        REVOLUT_EXPORT,
        REVOLUT_EXPORT.replace(b"-237.00", b"abc"),
    ),
    "seb-debit": Source(
        SebDebitExportReader(),
        SEB_DEBIT_EXPORT,
        SEB_DEBIT_EXPORT.replace(b"-849.000", b"abc"),
    ),
    "seb-credit": Source(
        SebCreditExportReader(),
        xlsx(FIXTURE_ROWS),
        seb_credit_with_text_belopp(),
    ),
}
each_source = pytest.mark.parametrize(
    "source", list(SOURCES.values()), ids=list(SOURCES)
)


EXPORT = IngestedExport(
    sha256="d" * 64,
    name="export",
    ingested_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
    account="account",
)


@each_source
def test_keeps_library_error_as_cause(source: Source) -> None:
    """The adapter raises with "from err", so a traceback shows the first error."""
    with pytest.raises(InvalidExportError) as excinfo:
        source.reader.read(source.bad_number, EXPORT)

    assert excinfo.value.__cause__ is not None


@pytest.mark.parametrize(
    ("source", "other"),
    [
        pytest.param(SOURCES[own], SOURCES[other], id=f"{own}-reads-{other}")
        for own, other in permutations(SOURCES, 2)
    ],
)
def test_rejects_an_export_of_another_account_type(
    source: Source, other: Source
) -> None:
    """Thus an export cannot go to an account of the wrong type.

    The error names the account type of the reader. The problem is not on one
    line.
    """
    with pytest.raises(InvalidExportError) as excinfo:
        source.reader.read(other.export, EXPORT)

    assert excinfo.value.account_type is source.reader.account_type
    assert excinfo.value.line is None
