"""Tests for the report service.

The tests use a stub for the ReportQueries port.
"""

from datetime import date
from decimal import Decimal

from penniless.ports import MerchantCount, MerchantKeyCount, MonthlyTotals
from penniless.services.report_service import ReportService


class StubReportQueries:
    """Give fixed monthly totals."""

    def __init__(self, monthly_totals: tuple[MonthlyTotals, ...]) -> None:
        """Keep the monthly totals to give.

        Args:
            monthly_totals: The items that monthly_totals returns.
        """
        self._monthly_totals = monthly_totals

    def monthly_totals(self) -> tuple[MonthlyTotals, ...]:
        """Return the monthly totals from the constructor.

        Returns:
            The items that the test supplied.
        """
        return self._monthly_totals

    def merchant_key_counts(self) -> tuple[MerchantKeyCount, ...]:
        """Return no merchant keys. The tests of this file do not use them.

        Returns:
            An empty tuple.
        """
        return ()

    def merchant_counts(self) -> tuple[MerchantCount, ...]:
        """Return no merchants. The tests of this file do not use them.

        Returns:
            An empty tuple.
        """
        return ()


def test_monthly_totals_gives_the_items_of_the_port_unchanged() -> None:
    """The service gives the items of the port, in the same order."""
    items = (
        MonthlyTotals(
            "account-a", date(2026, 9, 1), Decimal("10.00"), Decimal(0), Decimal(0)
        ),
        MonthlyTotals(
            "account-a",
            date(2026, 10, 1),
            Decimal(0),
            Decimal("-5.00"),
            Decimal("5.00"),
        ),
    )

    assert ReportService(StubReportQueries(items)).monthly_totals() == items
