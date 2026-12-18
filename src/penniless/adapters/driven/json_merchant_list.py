"""Write and read the merchant list as a JSON file."""

import json
from collections.abc import Sequence
from typing import BinaryIO

from penniless.domain import Merchant, check_merchant_list
from penniless.ports import InvalidMerchantListError

FORMAT = "penniless merchant list"
"""The value of the "format" key. It tells a merchant list from other JSON."""

VERSION = 1
"""The value of the "version" key. A change to the layout gets a new version."""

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

    The file is an object with the keys "format", "version" and "merchants".
    "merchants" is an array with one object for each merchant, with the keys
    "name" and "aliases"::

        {
          "format": "penniless merchant list",
          "version": 1,
          "merchants": [
            {
              "name": "Grocer",
              "aliases": [
                "grocer",
                "grocer northside"
              ]
            }
          ]
        }

    The merchants are sorted by name and the aliases of each merchant are
    sorted, so the same list always gives the same bytes. A read accepts only
    this layout, and no other keys.
    """

    def write(self, merchants: tuple[Merchant, ...], stream: BinaryIO) -> None:
        """Write the merchant list as indented JSON, with a newline at the end.

        Letters outside ASCII stay as they are, not as escapes.

        Args:
            merchants: The merchant list.
            stream: A binary stream to write to. The caller owns the stream.
        """
        document = {
            "format": FORMAT,
            "version": VERSION,
            "merchants": [
                {"name": merchant.name, "aliases": sorted(merchant.aliases)}
                for merchant in sorted(merchants, key=lambda merchant: merchant.name)
            ],
        }
        text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        stream.write(text.encode())

    def read(self, stream: BinaryIO) -> tuple[Merchant, ...]:
        """Read and check a whole merchant list.

        Args:
            stream: A binary stream at the start of the file. The caller owns
                the stream.

        Returns:
            The merchants, in the order of the file.

        Raises:
            InvalidMerchantListError: If the file is not UTF-8 JSON in the
                layout of this format, a merchant is not valid, or the list
                fails check_merchant_list. The message names the location of
                the problem, for example ``merchants[2].aliases[0]``.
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

        document = _object(
            document, "merchant list", ("format", "version", "merchants")
        )
        if document["format"] != FORMAT:
            raise InvalidMerchantListError(
                f"format must be {FORMAT!r}, got {document['format']!r}"
            )
        version = document["version"]
        if type(version) is not int or version != VERSION:
            raise InvalidMerchantListError(
                f"version must be {VERSION}, got {version!r}"
            )

        merchants = tuple(
            _merchant(item, f"merchants[{index}]")
            for index, item in enumerate(_array(document["merchants"], "merchants"))
        )
        try:
            check_merchant_list(merchants)
        except ValueError as err:
            raise InvalidMerchantListError(f"merchants: {err}") from err
        return merchants


def _merchant(item: object, where: str) -> Merchant:
    item = _object(item, where, ("name", "aliases"))
    name = item["name"]
    if not isinstance(name, str):
        raise InvalidMerchantListError(
            f"{where}.name must be a string, got {_json_type(name)}"
        )
    aliases: list[str] = []
    for index, alias in enumerate(_array(item["aliases"], f"{where}.aliases")):
        if not isinstance(alias, str):
            raise InvalidMerchantListError(
                f"{where}.aliases[{index}] must be a string, got {_json_type(alias)}"
            )
        aliases.append(alias)
    try:
        return Merchant(name, frozenset(aliases))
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


def _keys(value: dict[str, object]) -> str:
    if not value:
        return "no keys"
    return "the keys " + ", ".join(map(repr, value))


def _json_type(value: object) -> str:
    return _JSON_TYPES[type(value)]
