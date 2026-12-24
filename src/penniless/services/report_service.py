"""The service that gives reports about the stored transactions."""

from datetime import date

from penniless import ledger
from penniless.ports import MerchantRepository, TransactionRepository


class ReportService:
    """Load the ledger from the storage, and give reports of it.

    The core makes the reports, in ``penniless.ledger``. Each function there
    tells what its report has, and in which order. Each method raises the
    ``StorageError`` of a repository that cannot read its data.
    """

    def __init__(
        self, transactions: TransactionRepository, merchants: MerchantRepository
    ) -> None:
        """Make the service with its dependencies.

        Args:
            transactions: Gives the transactions and the transfer pairs.
            merchants: Gives the categories and the merchants.
        """
        self._transactions = transactions
        self._merchants = merchants

    def entries_newest_first(self) -> tuple[ledger.LedgerEntry, ...]:
        """Return each transaction with its kind, merchant and category."""
        return ledger.entries_newest_first(self._ledger())

    def month_report(self, month: date, current_month: date) -> ledger.MonthReport:
        """Return one month, and the expense of each category in all months."""
        return ledger.month_report(self._ledger(), month, current_month)

    def monthly_totals(self) -> tuple[ledger.MonthlyTotals, ...]:
        """Return the income, expense and transfers of each account and month."""
        return ledger.monthly_totals(self._ledger())

    def category_totals(self) -> tuple[ledger.CategoryTotals, ...]:
        """Return the income and the expense of each category and month."""
        return ledger.category_totals(self._ledger())

    def uncategorized_totals(self) -> tuple[ledger.UncategorizedTotal, ...]:
        """Return the totals of what the owner can still give a category."""
        return ledger.uncategorized_totals(self._ledger())

    def merchant_counts(self) -> tuple[ledger.MerchantCount, ...]:
        """Return each merchant with its category and its counts."""
        return ledger.merchant_counts(self._ledger())

    def category_counts(self) -> tuple[ledger.CategoryCount, ...]:
        """Return each category with its number of merchants and transactions."""
        return ledger.category_counts(self._ledger())

    def _ledger(self) -> ledger.Ledger:
        return ledger.Ledger(
            self._transactions.list_all(),
            self._transactions.list_transfers(),
            self._merchants.merchant_list(),
        )
