"""Tests for the error types that the ports define."""

from penniless.ports import InvalidExportError


def test_message_names_source_and_line() -> None:
    """The message starts with the source and the line. The parts stay as attributes."""
    err = InvalidExportError("Revolut export", "Amount must not be empty", line=7)

    assert str(err) == "Revolut export, line 7: Amount must not be empty"
    assert (err.source, err.problem, err.line) == (
        "Revolut export",
        "Amount must not be empty",
        7,
    )


def test_message_without_line_names_only_source() -> None:
    """A problem with the whole export has no line."""
    err = InvalidExportError("Revolut export", "the export is not UTF-8")

    assert str(err) == "Revolut export: the export is not UTF-8"
    assert err.line is None
