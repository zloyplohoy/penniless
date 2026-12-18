"""Checks the words in the Python code of the project."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PYTHON_FILES = sorted(
    path
    for folder in ("src", "tests")
    for path in (ROOT / folder).rglob("*.py")
    if path != Path(__file__).resolve()
)

# Each word that the glossary tells us to avoid, and the term to use.
# Code reads only parts of names, so "transaction_date" matches as one part.
AVOIDED_WORDS = {
    "importer": "export reader",
    "dedupe": "deduplication",
    "fingerprint": "identity key",
    "natural_key": "identity key",
    "use_case": "service",
    "usecase": "service",
    "interactor": "service",
    "gateway": "port",
    "saldo": "balance",
    "running_total": "balance",
    "transaction_date": "started_on",
    "purchase_date": "started_on",
    "base_currency": "home currency",
    "local_currency": "home currency",
    "internal_transfer": "transfer",
    "reprocess": "rebuild",
    "lineage": "source_row",
}
AVOIDED_PATTERN = re.compile(
    r"(?<![a-z0-9])(" + "|".join(AVOIDED_WORDS) + r")(?![a-z0-9])", re.IGNORECASE
)

# A name such as "D9" or "D14": the number of an architecture decision.
DECISION_NUMBER = re.compile(r"\bD\d{1,3}\b")


@pytest.mark.parametrize("path", PYTHON_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_code_uses_glossary_terms(path: Path) -> None:
    """The code does not use a word that the glossary tells us to avoid."""
    found = [
        f"line {number}: use {AVOIDED_WORDS[match.group(1).lower()]!r}, "
        f"not {match.group(1)!r}"
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        for match in AVOIDED_PATTERN.finditer(line)
    ]

    assert not found, "\n".join(found)


@pytest.mark.parametrize("path", PYTHON_FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_code_does_not_name_decision_numbers(path: Path) -> None:
    """The code does not refer to architecture decisions by their number.

    The decisions guide the people who write new code. They do not explain the
    code. Write the rule in your own words.
    """
    found = [
        f"line {number}: {line.strip()}"
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if DECISION_NUMBER.search(line)
    ]

    assert not found, "Remove the decision number:\n" + "\n".join(found)
