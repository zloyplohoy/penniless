"""Tests that hold for each adapter of the ExportReader port."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import permutations
from pathlib import Path

import pytest
from seb_credit_workbook import FIXTURE_ROWS, xlsx

from penniless.adapters.driven.revolut_export_reader import RevolutExportReader
from penniless.adapters.driven.seb_credit_export_reader import SebCreditExportReader
from penniless.adapters.driven.seb_debit_export_reader import SebDebitExportReader
from penniless.domain import IngestedExport, Period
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
    period=None,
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


OCTOBER = Period(date(2026, 10, 1), date(2026, 10, 31))


@pytest.mark.parametrize(
    ("source", "name", "period"),
    [
        ("revolut", "account-statement_2026-10-01_2026-10-31_en-us_a1.csv", OCTOBER),
        ("revolut", "account-statement_2026-10-01_2026-10-31_sv_a1 (1).csv", OCTOBER),
        ("revolut", "5C1D7A20-3B4E-4F6A-9D8C-0A1B2C3D4E5F.csv", None),
        ("revolut", "account-statement_2026-10-31_2026-10-01_en-us_a1.csv", None),
        ("revolut", "account-statement_2026-02-01_2026-02-30_en-us_a1.csv", None),
        ("revolut", "transactions-2026-10-31-to-2026-10-01.xlsx", None),
        ("seb-credit", "transactions-2026-10-31-to-2026-10-01.xlsx", OCTOBER),
        ("seb-credit", "transactions-2026-10-31-to-2026-10-01 (1).xlsx", OCTOBER),
        ("seb-credit", "transactions-2026-10-01-to-2026-10-31.xlsx", None),
        ("seb-credit", "transactions-2026-02-30-to-2026-02-01.xlsx", None),
        ("seb-credit", "transactions.xlsx", None),
        ("seb-debit", "kontoutdrag 20261101-0900.csv", None),
    ],
)
def test_reads_the_period_from_the_name_of_the_export(
    source: str, name: str, period: Period | None
) -> None:
    """A name without a period that is valid gives None, and is not an error.

    The name of an SEB credit export has the last day first. The name of an
    SEB debit export has only the time of the export.
    """
    assert SOURCES[source].reader.period_from_name(name) == period
