"""Tests that hold for each adapter of the ExportReader port."""

import io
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
    name: str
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
        "Revolut CSV",
        REVOLUT_EXPORT,
        REVOLUT_EXPORT.replace(b"-237.00", b"abc"),
    ),
    "seb-debit": Source(
        SebDebitExportReader(),
        "SEB debit CSV",
        SEB_DEBIT_EXPORT,
        SEB_DEBIT_EXPORT.replace(b"-849.000", b"abc"),
    ),
    "seb-credit": Source(
        SebCreditExportReader(),
        "SEB credit XLSX",
        xlsx(FIXTURE_ROWS),
        seb_credit_with_text_belopp(),
    ),
}
each_source = pytest.mark.parametrize(
    "source", list(SOURCES.values()), ids=list(SOURCES)
)


@each_source
def test_does_not_close_the_stream(source: Source) -> None:
    """The caller owns the stream, so the adapter leaves it open."""
    export = io.BytesIO(source.export)

    source.reader.rows(export)

    assert not export.closed


@each_source
def test_source_is_the_source_of_its_errors(source: Source) -> None:
    """The name of the source is the name that the errors of the adapter give.

    An empty export has no header, so the error has no line.
    """
    with pytest.raises(InvalidExportError) as excinfo:
        source.reader.rows(io.BytesIO(b""))

    assert source.reader.source == excinfo.value.source == source.name
    assert excinfo.value.line is None


@each_source
def test_keeps_library_error_as_cause(source: Source) -> None:
    """The adapter raises with "from err", so a traceback shows the first error."""
    rows = source.reader.rows(io.BytesIO(source.bad_number))
    export = IngestedExport(
        sha256="d" * 64,
        name="export",
        ingested_at=datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
        account="account",
        source=source.name,
    )

    with pytest.raises(InvalidExportError) as excinfo:
        source.reader.transactions(rows, export)

    assert excinfo.value.__cause__ is not None


@pytest.mark.parametrize(
    ("source", "other"),
    [
        pytest.param(SOURCES[own], SOURCES[other], id=f"{own}-reads-{other}")
        for own, other in permutations(SOURCES, 2)
    ],
)
def test_does_not_recognize_an_export_of_another_source(
    source: Source, other: Source
) -> None:
    """Each reader gives False for the exports of the other sources."""
    assert source.reader.recognizes(io.BytesIO(other.export)) is False
