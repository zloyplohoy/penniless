"""Core types. They use one money convention."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

AMOUNT_LIMIT = Decimal("1E+16")
"""The absolute value of an amount must be less than this limit."""

AMOUNT_QUANTUM = Decimal("0.01")
"""The smallest step of an amount. Each amount is a multiple of this step."""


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
    """

    account: str
    started_on: date
    description: str
    amount: Decimal

    def __post_init__(self) -> None:
        """Check the fields. Reject a value that is not valid.

        Set the amount to the same value with the exponent of AMOUNT_QUANTUM.

        Raises:
            ValueError: If the account is blank, the amount is not finite,
                the absolute value of the amount is not less than
                AMOUNT_LIMIT, or the amount is not a multiple of
                AMOUNT_QUANTUM.
            TypeError: If started_on is not a date.
        """
        if self.account.strip() == "":
            raise ValueError(f"account must not be blank, got {self.account!r}")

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
        # This completes the construction of the frozen instance.
        object.__setattr__(self, "amount", quantized_amount)

        if type(self.started_on) is not date:
            raise TypeError(
                f"started_on must be a date, got {type(self.started_on).__name__}"
            )
