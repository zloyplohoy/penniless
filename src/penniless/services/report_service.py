"""The service that gives reports about the stored transactions."""

from penniless.ports import MonthlyTotals, ReportQueries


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
