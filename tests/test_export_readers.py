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
    the reader gets an error from the number parser. ``blank_description`` has
    only a space as the description of one transaction.
    """

    reader: ExportReader
    export: bytes
    bad_number: bytes
    blank_description: bytes


def seb_credit_with(column: int, value: str) -> bytes:
    """Make the SEB credit fixture with a different cell in its first purchase."""
    rows = list(FIXTURE_ROWS)
    purchase = list(rows[SEB_CREDIT_GROCERY_LINE - 1])
    purchase[column] = value
    rows[SEB_CREDIT_GROCERY_LINE - 1] = purchase
    return xlsx(rows)


SOURCES = {
    "revolut": Source(
        RevolutExportReader(),
        REVOLUT_EXPORT,
        REVOLUT_EXPORT.replace(b"-237.00", b"abc"),
        REVOLUT_EXPORT.replace(b"Pizza Place", b" "),
    ),
    "seb-debit": Source(
        SebDebitExportReader(),
        SEB_DEBIT_EXPORT,
        SEB_DEBIT_EXPORT.replace(b"-849.000", b"abc"),
        SEB_DEBIT_EXPORT.replace(b"PHONE COMPANY", b" "),
    ),
    "seb-credit": Source(
        SebCreditExportReader(),
        xlsx(FIXTURE_ROWS),
        seb_credit_with(6, "abc"),
        seb_credit_with(2, " "),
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


@each_source
def test_rejects_a_description_of_only_spaces(source: Source) -> None:
    """A description names a merchant, so it must have text."""
    with pytest.raises(InvalidExportError, match="must not be empty"):
        source.reader.read(source.blank_description, EXPORT)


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
