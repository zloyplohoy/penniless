"""Write and read the merchant list as a JSON file."""

import json
from collections.abc import Sequence
from typing import BinaryIO

from penniless.domain import Category, Kind, Merchant, MerchantList
from penniless.ports import InvalidMerchantListError

FORMAT = "penniless merchant list"
"""The value of the "format" key. It tells a merchant list from other JSON."""

VERSION = 3
"""The "version" that write gives. A change to the layout gets a new version."""

_KEYS: dict[int, tuple[tuple[str, ...], tuple[str, ...]]] = {
    1: (("format", "version", "merchants"), ("name", "aliases")),
    3: (
        ("format", "version", "categories", "merchants"),
        ("name", "aliases", "category"),
    ),
}
"""The keys of the file and the keys of each merchant, by the version of the file.

Version 2 is not here. Its categories have no kind, and a read does not guess.
"""

_JSON_TYPES: dict[type, str] = {
    dict: "an object",
    list: "an array",
    str: "a string",
    int: "a number",
    float: "a number",
    bool: "a boolean",
    type(None): "null",
}


class JsonMerchantList:
    """Keep the merchant list in a UTF-8 JSON file that a person can read and diff.

    The file is an object with the keys "format", "version", "categories" and
    "merchants". "categories" is an array with one object for each category,
    with the keys "name" and "kind". "merchants" is an array with one object
    for each merchant, with the keys "name", "aliases" and "category".
    "category" is null if the merchant has none::

        {
          "format": "penniless merchant list",
          "version": 3,
          "categories": [
            {
              "name": "Groceries",
              "kind": "expense"
            }
          ],
          "merchants": [
            {
              "name": "Grocer",
              "aliases": [
                "GROCER 12",
                "Grocer Northside"
              ],
              "category": "Groceries"
            }
          ]
        }

    The categories, the merchants and the aliases of each merchant are
    sorted, so the same list always gives the same bytes. A read accepts only
    this layout and version 1, and no other keys. Version 1 is a backup from
    before the categories: it has no "categories" and no "category".
    """

    def write(self, merchant_list: MerchantList, stream: BinaryIO) -> None:
        """Write the merchant list as indented JSON, with a newline at the end.

        Letters outside ASCII stay as they are, not as escapes.

        Args:
            merchant_list: The merchant list.
            stream: A binary stream to write to. The caller owns the stream.
        """
        document = {
            "format": FORMAT,
            "version": VERSION,
            "categories": [
                {"name": category.name, "kind": category.kind}
                for category in merchant_list.categories
            ],
            "merchants": [
                {
                    "name": merchant.name,
                    "aliases": sorted(merchant.aliases),
                    "category": merchant.category,
                }
                for merchant in merchant_list.merchants
            ],
        }
        text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        stream.write(text.encode())

    def read(self, stream: BinaryIO) -> MerchantList:
        """Read and check a whole merchant list.

        Args:
            stream: A binary stream at the start of the file. The caller owns
                the stream.

        Returns:
            The merchant list. From a file of version 1, it has no categories.

        Raises:
            InvalidMerchantListError: If the file is not UTF-8 JSON in the
                layout of one of the versions, or it does not give a valid
                MerchantList. The message names the location of the problem,
                for example ``merchants[2].aliases[0]``.
        """
        try:
            document = json.loads(stream.read().decode())
        except UnicodeDecodeError as err:
            raise InvalidMerchantListError(
                "merchant list must be UTF-8 text, got a byte that is not UTF-8"
                f" at position {err.start}"
            ) from err
        except json.JSONDecodeError as err:
            raise InvalidMerchantListError(
                "merchant list must be JSON, got an error at line"
                f" {err.lineno}, column {err.colno}: {err.msg}"
            ) from err

        document = _object(document, "merchant list", ("format", "version"))
        if document["format"] != FORMAT:
            raise InvalidMerchantListError(
                f"format must be {FORMAT!r}, got {document['format']!r}"
            )
        version = document["version"]
        if type(version) is not int or version not in _KEYS:
            reason = ", whose categories have no kind" if version == 2 else ""
            raise InvalidMerchantListError(
                f"version must be {' or '.join(map(str, _KEYS))},"
                f" got {version!r}{reason}"
            )
        document_keys, merchant_keys = _KEYS[version]
        document = _exact_object(document, "merchant list", document_keys)

        # Only a file of version 1 has no key for the categories here.
        categories = tuple(
            _category(item, f"categories[{index}]")
            for index, item in enumerate(
                _array(document.get("categories", []), "categories")
            )
        )
        merchants = tuple(
            _merchant(item, f"merchants[{index}]", merchant_keys)
            for index, item in enumerate(_array(document["merchants"], "merchants"))
        )
        try:
            return MerchantList(categories, merchants)
        except ValueError as err:
            raise InvalidMerchantListError(f"merchant list: {err}") from err


def _category(item: object, where: str) -> Category:
    item = _exact_object(item, where, ("name", "kind"))
    name = _string(item["name"], f"{where}.name")
    kind = _string(item["kind"], f"{where}.kind")
    if kind not in list(Kind):
        raise InvalidMerchantListError(
            f"{where}.kind must be {' or '.join(Kind)}, got {kind!r}"
        )
    try:
        return Category(name, Kind(kind))
    except ValueError as err:
        raise InvalidMerchantListError(f"{where}: {err}") from err


def _merchant(item: object, where: str, keys: Sequence[str]) -> Merchant:
    item = _exact_object(item, where, keys)
    name = _string(item["name"], f"{where}.name")
    aliases = _strings(item["aliases"], f"{where}.aliases")
    category = item.get("category")
    if category is not None:
        category = _string(category, f"{where}.category")
    try:
        return Merchant(name, aliases, category)
    except ValueError as err:
        raise InvalidMerchantListError(f"{where}: {err}") from err


def _object(value: object, where: str, keys: Sequence[str]) -> dict[str, object]:
    if not isinstance(value, dict):
        raise InvalidMerchantListError(
            f"{where} must be an object, got {_json_type(value)}"
        )
    for key in keys:
        if key not in value:
            raise InvalidMerchantListError(
                f"{where} must have the key {key!r}, got {_keys(value)}"
            )
    return value


def _exact_object(value: object, where: str, keys: Sequence[str]) -> dict[str, object]:
    value = _object(value, where, keys)
    extra = sorted(value.keys() - set(keys))
    if extra:
        raise InvalidMerchantListError(
            f"{where} must have only the keys {', '.join(map(repr, keys))},"
            f" got also {extra[0]!r}"
        )
    return value


def _array(value: object, where: str) -> list[object]:
    if not isinstance(value, list):
        raise InvalidMerchantListError(
            f"{where} must be an array, got {_json_type(value)}"
        )
    return value


def _strings(value: object, where: str) -> frozenset[str]:
    return frozenset(
        _string(item, f"{where}[{index}]")
        for index, item in enumerate(_array(value, where))
    )


def _string(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise InvalidMerchantListError(
            f"{where} must be a string, got {_json_type(value)}"
        )
    return value


def _keys(value: dict[str, object]) -> str:
    if not value:
        return "no keys"
    return "the keys " + ", ".join(map(repr, value))


def _json_type(value: object) -> str:
    return _JSON_TYPES[type(value)]
