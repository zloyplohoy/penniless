"""Core types. Transactions use one money convention."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

AMOUNT_LIMIT = Decimal("1E+16")
"""The absolute value of an amount must be less than this limit."""

AMOUNT_QUANTUM = Decimal("0.01")
"""The smallest step of an amount. Each amount is a multiple of this step."""

_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class Transaction:
    """One movement of money on one account.

    Attributes:
        account: The account that the transaction belongs to.
        started_on: The date the transaction was made. It is not the date the
            bank posted it.
        description: The text that the source gives for the counterparty or
            purpose.
        amount: The change to the account balance, in SEK. A negative amount is
            money out. The amount includes fees. After construction, the
            amount always has the same exponent as AMOUNT_QUANTUM.
        identity_key: Text that the export reader makes from the row fields
            that stay the same across exports of its source. Two transactions
            with the same account and the same identity key are the same
            transaction. The core does not read the key.
        source_row: The row of an ingested export that gave the transaction.
            Two transactions with the same values in all other fields are
            equal, also if they came from different rows or exports.
    """

    account: str
    started_on: date
    description: str
    amount: Decimal
    identity_key: str
    source_row: SourceRow = field(compare=False)

    def __post_init__(self) -> None:
        """Check the fields. Reject a value that is not valid.

        Set the amount to the same value with the exponent of AMOUNT_QUANTUM.

        Raises:
            ValueError: If the account or the identity key is blank, the
                amount is not finite, the absolute value of the amount is not
                less than AMOUNT_LIMIT, or the amount is not a multiple of
                AMOUNT_QUANTUM.
            TypeError: If started_on is not a date.
        """
        if self.account.strip() == "":
            raise ValueError(f"account must not be blank, got {self.account!r}")

        if self.identity_key.strip() == "":
            raise ValueError(
                f"identity_key must not be blank, got {self.identity_key!r}"
            )

        if not self.amount.is_finite():
            raise ValueError(f"amount must be finite, got {self.amount!r}")

        if not abs(self.amount) < AMOUNT_LIMIT:
            raise ValueError(
                f"amount must be less than {AMOUNT_LIMIT} in absolute value,"
                f" got {self.amount!r}"
            )

        quantized_amount = self.amount.quantize(AMOUNT_QUANTUM)
        if quantized_amount != self.amount:
            raise ValueError(
                f"amount must be a multiple of {AMOUNT_QUANTUM}, got {self.amount!r}"
            )
        object.__setattr__(self, "amount", quantized_amount)

        if type(self.started_on) is not date:
            raise TypeError(
                f"started_on must be a date, got {type(self.started_on).__name__}"
            )


@dataclass(frozen=True, slots=True)
class IngestedExport:
    """One export file that the app ingested.

    Attributes:
        sha256: The SHA-256 hash of the bytes of the export, as 64 lowercase
            hexadecimal characters. Two files with the same bytes have the
            same hash, also if their names are different.
        name: The name of the export file, without its folder.
        ingested_at: The time of the first ingestion of the export. It has a
            time zone.
        account: The account that all transactions of the export belong to.
            The person who ingests the export gives it, because an export does
            not always name its account.
        source: The name of the source of the export, for example
            ``"Revolut CSV"``. It is the source of the export reader that read
            the export. Only that export reader can convert the stored rows
            again.
    """

    sha256: str
    name: str
    ingested_at: datetime
    account: str
    source: str

    def __post_init__(self) -> None:
        """Check the fields. Reject a value that is not valid.

        Raises:
            TypeError: If sha256, name, account or source is not a str, or
                ingested_at is not a datetime.
            ValueError: If sha256 is not 64 lowercase hexadecimal characters,
                the name, the account or the source is blank, or ingested_at
                has no time zone.
        """
        _check_sha256(self.sha256)

        if not isinstance(self.name, str):
            raise TypeError(f"name must be a str, got {type(self.name).__name__}")
        if self.name.strip() == "":
            raise ValueError(f"name must not be blank, got {self.name!r}")

        if not isinstance(self.ingested_at, datetime):
            raise TypeError(
                f"ingested_at must be a datetime, got {type(self.ingested_at).__name__}"
            )
        if self.ingested_at.utcoffset() is None:
            raise ValueError(
                f"ingested_at must have a time zone, got {self.ingested_at!r}"
            )

        if not isinstance(self.account, str):
            raise TypeError(f"account must be a str, got {type(self.account).__name__}")
        if self.account.strip() == "":
            raise ValueError(f"account must not be blank, got {self.account!r}")

        if not isinstance(self.source, str):
            raise TypeError(f"source must be a str, got {type(self.source).__name__}")
        if self.source.strip() == "":
            raise ValueError(f"source must not be blank, got {self.source!r}")


@dataclass(frozen=True, slots=True)
class ExportRow:
    """One row of an export, with the text of its cells exactly as read.

    A row is raw data. It keeps the rules of its source, so the core does not
    read its cells. An export reader converts rows to transactions.

    Attributes:
        line: The line in the export file where the row is. The first line
            of the file is line 1. In a sheet, a line is a sheet row.
        cells: The text of each cell, by the name of its column, in the
            order of the columns in the export. The source gives the column
            names, for example the header of a CSV file or the column letters
            of a sheet.
    """

    line: int
    cells: dict[str, str]

    def __post_init__(self) -> None:
        """Check the fields. Reject a value that is not valid.

        Raises:
            TypeError: If line is not an int, cells is not a dict, or a column
                name or a cell text is not a str.
            ValueError: If line is less than 1.
        """
        _check_line(self.line)

        if not isinstance(self.cells, dict):
            raise TypeError(f"cells must be a dict, got {type(self.cells).__name__}")
        for column, text in self.cells.items():
            if not isinstance(column, str):
                raise TypeError(
                    f"cells column must be a str, got {type(column).__name__}"
                )
            if not isinstance(text, str):
                raise TypeError(f"cells text must be a str, got {type(text).__name__}")


@dataclass(frozen=True, slots=True)
class SourceRow:
    """The row of an ingested export that gave a transaction.

    Attributes:
        sha256: The SHA-256 hash of the export, as in ``IngestedExport``.
        line: The line of the row in the export, as in ``ExportRow``. The
            first line of the file is line 1.
    """

    sha256: str
    line: int

    def __post_init__(self) -> None:
        """Check the fields. Reject a value that is not valid.

        Raises:
            TypeError: If sha256 is not a str, or line is not an int.
            ValueError: If sha256 is not 64 lowercase hexadecimal characters,
                or line is less than 1.
        """
        _check_sha256(self.sha256)
        _check_line(self.line)


def _check_sha256(sha256: object) -> None:
    if not isinstance(sha256, str):
        raise TypeError(f"sha256 must be a str, got {type(sha256).__name__}")
    if not _SHA256_PATTERN.fullmatch(sha256):
        raise ValueError(
            f"sha256 must be 64 lowercase hexadecimal characters, got {sha256!r}"
        )


def _check_line(line: object) -> None:
    if type(line) is not int:
        raise TypeError(f"line must be an int, got {type(line).__name__}")
    if line < 1:
        raise ValueError(f"line must be 1 or more, got {line!r}")
