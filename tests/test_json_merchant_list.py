"""Tests for the JSON file format of the merchant list."""

import io

import pytest

from penniless.adapters.driven.json_merchant_list import JsonMerchantList
from penniless.domain import Merchant
from penniless.ports import InvalidMerchantListError

MERCHANTS = (
    Merchant("Grocer", frozenset({"grocer northside", "grocer"})),
    Merchant("Åre Café", frozenset({"are cafe"})),
    Merchant("Bakery"),
)

EXPECTED_FILE = """\
{
  "format": "penniless merchant list",
  "version": 1,
  "merchants": [
    {
      "name": "Bakery",
      "aliases": []
    },
    {
      "name": "Grocer",
      "aliases": [
        "grocer",
        "grocer northside"
      ]
    },
    {
      "name": "Åre Café",
      "aliases": [
        "are cafe"
      ]
    }
  ]
}
"""


def written(merchants: tuple[Merchant, ...]) -> bytes:
    """Write the merchants to a new stream and return its bytes."""
    stream = io.BytesIO()
    JsonMerchantList().write(merchants, stream)
    return stream.getvalue()


def read(content: bytes) -> tuple[Merchant, ...]:
    """Read a merchant list from the bytes."""
    return JsonMerchantList().read(io.BytesIO(content))


def test_write_gives_sorted_indented_utf8_json() -> None:
    """Merchants by name, aliases sorted, letters as they are, a newline at the end."""
    assert written(MERCHANTS) == EXPECTED_FILE.encode()


def test_write_gives_the_same_bytes_for_the_same_list_in_any_order() -> None:
    """Two backups of one list can be compared line by line."""
    assert written(tuple(reversed(MERCHANTS))) == written(MERCHANTS)


def test_write_of_an_empty_list_has_an_empty_array() -> None:
    """A list without merchants is still a valid file."""
    assert read(written(())) == ()


def test_read_gives_back_the_written_merchants() -> None:
    """Each merchant comes back with its aliases, in the order of the file."""
    assert read(EXPECTED_FILE.encode()) == (MERCHANTS[2], MERCHANTS[0], MERCHANTS[1])


VALID = {
    "format": '"penniless merchant list"',
    "version": "1",
    "merchants": '[{"name": "Grocer", "aliases": ["grocer"]}]',
}


def document(**values: str) -> bytes:
    """Make a file from VALID, with some values changed as JSON text.

    A value of an empty text leaves the key out.
    """
    members = {**VALID, **values}
    return (
        "{"
        + ", ".join(f'"{key}": {value}' for key, value in members.items() if value)
        + "}"
    ).encode()


def merchants(*items: str) -> bytes:
    """Make a valid file whose merchants array has these JSON items."""
    return document(merchants=f"[{', '.join(items)}]")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        pytest.param(
            b'{"format": "\xff"}',
            "merchant list must be UTF-8 text, got a byte that is not UTF-8 at"
            " position 12",
            id="not-utf8",
        ),
        pytest.param(
            b"",
            "merchant list must be JSON, got an error at line 1, column 1:"
            " Expecting value",
            id="empty-file",
        ),
        pytest.param(
            b'{"format": \n',
            "merchant list must be JSON, got an error at line 2, column 1:"
            " Expecting value",
            id="cut-off",
        ),
        pytest.param(
            b"[]", "merchant list must be an object, got an array", id="array"
        ),
        pytest.param(
            b"{}",
            "merchant list must have the key 'format', got no keys",
            id="no-keys",
        ),
        pytest.param(
            document(version=""),
            "merchant list must have the key 'version', got the keys 'format',"
            " 'merchants'",
            id="no-version",
        ),
        pytest.param(
            document(note='"mine"'),
            "merchant list must have only the keys 'format', 'version',"
            " 'merchants', got also 'note'",
            id="extra-key",
        ),
        pytest.param(
            document(format='"penniless category list"'),
            "format must be 'penniless merchant list', got 'penniless category list'",
            id="other-format",
        ),
        pytest.param(
            document(version="2"), "version must be 1, got 2", id="newer-version"
        ),
        pytest.param(
            document(version='"1"'), "version must be 1, got '1'", id="version-text"
        ),
        pytest.param(
            document(version="true"),
            "version must be 1, got True",
            id="version-boolean",
        ),
        pytest.param(
            document(version="1.0"), "version must be 1, got 1.0", id="version-float"
        ),
        pytest.param(
            document(merchants='{"name": "Grocer"}'),
            "merchants must be an array, got an object",
            id="merchants-object",
        ),
        pytest.param(
            merchants('"Grocer"'),
            "merchants[0] must be an object, got a string",
            id="merchant-string",
        ),
        pytest.param(
            merchants('{"name": "Grocer"}'),
            "merchants[0] must have the key 'aliases', got the keys 'name'",
            id="no-aliases",
        ),
        pytest.param(
            merchants('{"name": "Grocer", "aliases": [], "category": "Food"}'),
            "merchants[0] must have only the keys 'name', 'aliases', got also"
            " 'category'",
            id="merchant-extra-key",
        ),
        pytest.param(
            merchants('{"name": null, "aliases": []}'),
            "merchants[0].name must be a string, got null",
            id="name-null",
        ),
        pytest.param(
            merchants('{"name": "Grocer", "aliases": "grocer"}'),
            "merchants[0].aliases must be an array, got a string",
            id="aliases-string",
        ),
        pytest.param(
            merchants(
                '{"name": "Bakery", "aliases": []}',
                '{"name": "Grocer", "aliases": ["grocer", 12]}',
            ),
            "merchants[1].aliases[1] must be a string, got a number",
            id="alias-number",
        ),
        pytest.param(
            merchants('{"name": " ", "aliases": []}'),
            "merchants[0]: name must not be blank, got ' '",
            id="blank-name",
        ),
        pytest.param(
            merchants('{"name": "Grocer", "aliases": ["GROCER 12"]}'),
            "merchants[0]: alias must be a merchant key, got 'GROCER 12', whose"
            " merchant key is 'grocer'",
            id="alias-not-a-key",
        ),
        pytest.param(
            merchants(
                '{"name": "Grocer", "aliases": []}',
                '{"name": "Grocer", "aliases": ["grocer"]}',
            ),
            "merchants: name must be different for each merchant, got 'Grocer'"
            " two times",
            id="name-two-times",
        ),
        pytest.param(
            merchants(
                '{"name": "Grocer", "aliases": ["grocer"]}',
                '{"name": "Shop", "aliases": ["grocer"]}',
            ),
            "merchants: alias must belong to one merchant, got 'grocer' in"
            " 'Grocer' and in 'Shop'",
            id="alias-of-two-merchants",
        ),
    ],
)
def test_read_rejects_a_bad_file(content: bytes, message: str) -> None:
    """Each problem gives InvalidMerchantListError with its location."""
    with pytest.raises(InvalidMerchantListError) as excinfo:
        read(content)

    assert str(excinfo.value) == message


def test_the_valid_document_of_the_bad_file_cases_reads() -> None:
    """The cases above fail only by the value that each one changes."""
    assert read(document()) == (Merchant("Grocer", frozenset({"grocer"})),)
