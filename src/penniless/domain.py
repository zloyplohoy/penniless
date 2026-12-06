"""Core types. They use one money convention."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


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
            money out. The amount includes fees.
    """

    account: str
    started_on: date
    description: str
    amount: Decimal

    def __post_init__(self) -> None:
        """Check the fields. Reject a value that is not valid.

        Raises:
            ValueError: If the account is blank, the amount is not finite, or
                the amount has more than 2 decimal places.
            TypeError: If started_on is not a date.
        """
        if self.account.strip() == "":
            raise ValueError(f"account must not be blank, got {self.account!r}")

        if not self.amount.is_finite():
            raise ValueError(f"amount must be finite, got {self.amount!r}")

        if not self.amount.quantize(Decimal("1.00")) == self.amount:
            raise ValueError(
                f"amount must have at most 2 decimal places, got {self.amount!r}"
            )

        if type(self.started_on) is not date:
            raise TypeError(
                f"started_on must be a date, got {type(self.started_on).__name__}"
            )
