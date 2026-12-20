"""Tests for the JSON file format of the merchant list."""

import io

import pytest

from penniless.adapters.driven.json_merchant_list import JsonMerchantList
from penniless.domain import Category, Kind, Merchant, MerchantList
from penniless.ports import InvalidMerchantListError

MERCHANT_LIST = MerchantList(
    (
        Category("Unused", Kind.EXPENSE),
        Category("Food", Kind.EXPENSE),
    ),
    (
        Merchant("Grocer", frozenset({"Grocer Northside", "GROCER 12"}), "Food"),
        Merchant("Åre Café", frozenset({"Åre Café"})),
        Merchant("Bakery", frozenset({"BAKERY"})),
    ),
)

EXPECTED_FILE = """\
{
  "format": "penniless merchant list",
  "version": 3,
  "categories": [
    {
      "name": "Food",
      "kind": "expense"
    },
    {
      "name": "Unused",
      "kind": "expense"
    }
  ],
  "merchants": [
    {
      "name": "Bakery",
      "aliases": [
        "BAKERY"
      ],
      "category": null
    },
    {
      "name": "Grocer",
      "aliases": [
        "GROCER 12",
        "Grocer Northside"
      ],
      "category": "Food"
    },
    {
      "name": "Åre Café",
      "aliases": [
        "Åre Café"
      ],
      "category": null
    }
  ]
}
"""


def written(merchant_list: MerchantList) -> bytes:
    """Write the merchant list to a new stream and return its bytes."""
    stream = io.BytesIO()
    JsonMerchantList().write(merchant_list, stream)
    return stream.getvalue()


def read(content: bytes) -> MerchantList:
    """Read a merchant list from the bytes."""
    return JsonMerchantList().read(io.BytesIO(content))


def test_write_gives_sorted_indented_utf8_json() -> None:
    """All names sorted, letters as they are, a newline at the end."""
    assert written(MERCHANT_LIST) == EXPECTED_FILE.encode()


def test_read_gives_back_the_written_list() -> None:
    """Each merchant comes back with its aliases and its category.

    A category without merchants comes back too.
    """
    assert read(EXPECTED_FILE.encode()) == MERCHANT_LIST


def test_read_accepts_a_file_of_version_1() -> None:
    """A backup from before the categories gives merchants without a category."""
    content = document(
        version="1",
        categories="",
        merchants='[{"name": "Grocer", "aliases": ["grocer"]}]',
    )

    assert read(content) == MerchantList(
        merchants=(Merchant("Grocer", frozenset({"grocer"})),)
    )


VALID = {
    "format": '"penniless merchant list"',
    "version": "3",
    "categories": '[{"name": "Food", "kind": "expense"}]',
    "merchants": '[{"name": "Grocer", "aliases": ["grocer"], "category": "Food"}]',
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
            " 'categories', 'merchants'",
            id="no-version",
        ),
        pytest.param(
            document(note='"mine"'),
            "merchant list must have only the keys 'format', 'version',"
            " 'categories', 'merchants', got also 'note'",
            id="extra-key",
        ),
        pytest.param(
            document(categories=""),
            "merchant list must have the key 'categories', got the keys 'format',"
            " 'version', 'merchants'",
            id="no-categories",
        ),
        pytest.param(
            document(version="1", categories=""),
            "merchants[0] must have only the keys 'name', 'aliases', got also"
            " 'category'",
            id="version-1-merchant-with-category",
        ),
        pytest.param(
            document(format='"penniless category list"'),
            "format must be 'penniless merchant list', got 'penniless category list'",
            id="other-format",
        ),
        pytest.param(
            document(version="4"), "version must be 1 or 3, got 4", id="newer-version"
        ),
        pytest.param(
            document(version="2", categories='["Food"]'),
            "version must be 1 or 3, got 2, whose categories have no kind",
            id="version-2",
        ),
        pytest.param(
            document(categories='["Food"]'),
            "categories[0] must be an object, got a string",
            id="category-string",
        ),
        pytest.param(
            document(categories='[{"name": "Food", "kind": "spend"}]'),
            "categories[0].kind must be income or expense or transfer, got 'spend'",
            id="category-kind",
        ),
        pytest.param(
            document(categories='[{"name": " ", "kind": "expense"}]'),
            "categories[0]: category must not be blank, got ' '",
            id="category-blank",
        ),
        pytest.param(
            document(version="true"),
            "version must be 1 or 3, got True",
            id="version-boolean",
        ),
        pytest.param(
            document(version="1.0"),
            "version must be 1 or 3, got 1.0",
            id="version-float",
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
            merchants('{"name": "Grocer", "aliases": []}'),
            "merchants[0] must have the key 'category', got the keys 'name', 'aliases'",
            id="no-category",
        ),
        pytest.param(
            merchants('{"name": null, "aliases": [], "category": null}'),
            "merchants[0].name must be a string, got null",
            id="name-null",
        ),
        pytest.param(
            merchants('{"name": "Grocer", "aliases": "grocer", "category": null}'),
            "merchants[0].aliases must be an array, got a string",
            id="aliases-string",
        ),
        pytest.param(
            merchants(
                '{"name": "Bakery", "aliases": [], "category": null}',
                '{"name": "Grocer", "aliases": ["grocer", 12], "category": null}',
            ),
            "merchants[1].aliases[1] must be a string, got a number",
            id="alias-number",
        ),
        pytest.param(
            merchants('{"name": "Grocer", "aliases": [" "], "category": null}'),
            "merchants[0]: alias must not be blank, got ' '",
            id="alias-blank",
        ),
        pytest.param(
            merchants('{"name": "Grocer", "aliases": [], "category": null}'),
            "merchant list: merchant must have an alias, got none in 'Grocer'",
            id="no-alias",
        ),
        pytest.param(
            merchants(
                '{"name": "Grocer", "aliases": ["grocer"], "category": null}',
                '{"name": "Shop", "aliases": ["grocer"], "category": null}',
            ),
            "merchant list: alias must belong to one merchant, got 'grocer' in"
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
    assert read(document()) == MerchantList(
        (Category("Food", Kind.EXPENSE),),
        (Merchant("Grocer", frozenset({"grocer"}), "Food"),),
    )
