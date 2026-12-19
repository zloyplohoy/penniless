"""The service that gives reports about the stored transactions."""

from penniless.ports import (
    CategoryTotals,
    MonthlyTotals,
    ReportQueries,
    UncategorizedTotal,
)


class ReportService:
    """Give reports about the stored transactions.

    The service uses only the report port. The composition root gives it the
    adapter, so the service does not know the type of storage.
    """

    def __init__(self, queries: ReportQueries) -> None:
        """Make the service with its dependency.

        Args:
            queries: Gives the reports.
        """
        self._queries = queries

    def monthly_totals(self) -> tuple[MonthlyTotals, ...]:
        """Return the income, the expense and the transfers of each account and month.

        Returns:
            One item for each account and month that has a transaction,
            ordered by month, then by account.

        Raises:
            StorageError: If the storage cannot read the report. The service
                does not change the error of the port.
        """
        return self._queries.monthly_totals()

    def category_totals(self) -> tuple[CategoryTotals, ...]:
        """Return the income and the expense of each category and month.

        Returns:
            One item for each category and month that has a transaction that is
            not a transfer, ordered by month, then by the total from the
            largest expense up, then by the category. The item without a
            category is the last one of its month.

        Raises:
            StorageError: If the storage cannot read the report. The service
                does not change the error of the port.
        """
        return self._queries.category_totals()

    def uncategorized_totals(self) -> tuple[UncategorizedTotal, ...]:
        """Return the totals of what the owner can still give a category.

        Returns:
            One item for each merchant without a category, and one for each
            merchant key without a merchant, that has a transaction that is not
            a transfer. They are ordered by the total from the largest spend
            up, then by the merchant or the merchant key.

        Raises:
            StorageError: If the storage cannot read the report. The service
                does not change the error of the port.
        """
        return self._queries.uncategorized_totals()
