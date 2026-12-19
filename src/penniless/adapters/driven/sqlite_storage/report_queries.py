"""Read reports from the views of a SQLite database."""

import sqlite3
from datetime import date
from decimal import Decimal

from penniless.adapters.driven.sqlite_storage.database import storage_failures
from penniless.domain import AMOUNT_QUANTUM
from penniless.ports import (
    CategoryCount,
    CategoryTotals,
    MerchantCount,
    MerchantKeyCount,
    MonthlyTotals,
    UncategorizedTotal,
)


class SQLiteReportQueries:
    """Read reports from the views of a caller-owned SQLite connection.

    The views calculate each report from the transactions table, and the kind,
    the merchant and the category of each transaction. This class only converts
    the rows of a query to the types of the core.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Bind the queries to an open connection.

        Args:
            connection: A connection on the current schema. The caller owns it.
        """
        self._connection = connection

    def monthly_totals(self) -> tuple[MonthlyTotals, ...]:
        """Return the income, the expense and the transfers of each account and month.

        Returns:
            One item for each account and month that has a transaction,
            ordered by month, then by account.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("read the monthly totals"):
            result = self._connection.execute(
                """
                SELECT account, month, income, expense, transfer
                FROM monthly_totals
                ORDER BY month, account
                """
            ).fetchall()
        return tuple(
            MonthlyTotals(
                account=account,
                month=date.fromisoformat(f"{month}-01"),
                income=Decimal(income) * AMOUNT_QUANTUM,
                expense=Decimal(expense) * AMOUNT_QUANTUM,
                transfer=Decimal(transfer) * AMOUNT_QUANTUM,
            )
            for account, month, income, expense, transfer in result
        )

    def category_totals(self) -> tuple[CategoryTotals, ...]:
        """Return the income and the expense of each category and month.

        Returns:
            One item for each category and month that has a transaction that is
            not a transfer, ordered by month, then by the total from the
            largest expense up, then by the category. The item without a
            category is the last one of its month.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("read the category totals"):
            result = self._connection.execute(
                """
                SELECT category, month, income, expense
                FROM category_totals
                ORDER BY month, category IS NULL, income + expense, category
                """
            ).fetchall()
        return tuple(
            CategoryTotals(
                category=category,
                month=date.fromisoformat(f"{month}-01"),
                income=Decimal(income) * AMOUNT_QUANTUM,
                expense=Decimal(expense) * AMOUNT_QUANTUM,
            )
            for category, month, income, expense in result
        )

    def uncategorized_totals(self) -> tuple[UncategorizedTotal, ...]:
        """Return the totals of what the owner can still give a category.

        Returns:
            One item for each merchant without a category, and one for each
            merchant key without a merchant, that has a transaction that is not
            a transfer. They are ordered by the total from the largest spend
            up, then by the merchant or the merchant key.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("read the uncategorized totals"):
            result = self._connection.execute(
                """
                SELECT merchant, unassigned_key, transactions, total
                FROM uncategorized_totals
                ORDER BY total, coalesce(merchant, unassigned_key) COLLATE NOCASE
                """
            ).fetchall()
        return tuple(
            UncategorizedTotal(
                merchant=merchant,
                merchant_key=key,
                transactions=count,
                total=Decimal(total) * AMOUNT_QUANTUM,
            )
            for merchant, key, count, total in result
        )

    def merchant_key_counts(self) -> tuple[MerchantKeyCount, ...]:
        """Count the transactions of each merchant key, with its merchant.

        The merchant comes from the transaction_merchants view.

        Returns:
            One item for each merchant key that a stored transaction has,
            sorted by the count from high to low, then by the merchant key.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("read the merchant keys"):
            result = self._connection.execute(
                """
                SELECT t.merchant_key, m.name, count(*) AS transactions
                FROM transactions AS t
                JOIN transaction_merchants AS tm ON tm.transaction_id = t.id
                LEFT JOIN merchants AS m ON m.id = tm.merchant_id
                GROUP BY t.merchant_key
                ORDER BY transactions DESC, t.merchant_key
                """
            ).fetchall()
        return tuple(
            MerchantKeyCount(merchant_key=key, merchant=name, transactions=count)
            for key, name, count in result
        )

    def merchant_counts(self) -> tuple[MerchantCount, ...]:
        """Count the aliases and the transactions of each merchant, with its category.

        The merchant of each transaction comes from the transaction_merchants
        view.

        Returns:
            One item for each stored merchant, also for a merchant without
            transactions, sorted by the count of transactions from high to
            low, then by the name.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("read the merchants"):
            result = self._connection.execute(
                """
                SELECT
                    m.name,
                    c.name                        AS category,
                    (SELECT count(*) FROM merchant_aliases AS a
                     WHERE a.merchant_id = m.id)  AS aliases,
                    count(tm.transaction_id)      AS transactions
                FROM merchants AS m
                LEFT JOIN categories AS c ON c.id = m.category_id
                LEFT JOIN transaction_merchants AS tm ON tm.merchant_id = m.id
                GROUP BY m.id
                ORDER BY transactions DESC, m.name
                """
            ).fetchall()
        return tuple(
            MerchantCount(
                merchant=name, category=category, aliases=aliases, transactions=count
            )
            for name, category, aliases, count in result
        )

    def category_counts(self) -> tuple[CategoryCount, ...]:
        """Count the merchants and the transactions of each category.

        The category of each transaction comes from the transaction_categories
        view.

        Returns:
            One item for each stored category, also for a category without
            merchants, sorted by the count of transactions from high to low,
            then by the name.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("read the categories"):
            result = self._connection.execute(
                """
                SELECT
                    c.name,
                    (SELECT count(*) FROM merchants AS m
                     WHERE m.category_id = c.id)  AS merchants,
                    count(tc.transaction_id)      AS transactions
                FROM categories AS c
                LEFT JOIN transaction_categories AS tc ON tc.category_id = c.id
                GROUP BY c.id
                ORDER BY transactions DESC, c.name
                """
            ).fetchall()
        return tuple(
            CategoryCount(category=name, merchants=merchants, transactions=count)
            for name, merchants, count in result
        )
