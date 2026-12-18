"""Read reports from the views of a SQLite database."""

import sqlite3
from datetime import date
from decimal import Decimal

from penniless.adapters.driven.sqlite_storage.database import raise_if_storage_failure
from penniless.domain import AMOUNT_QUANTUM
from penniless.ports import MerchantCount, MerchantKeyCount, MonthlyTotals


class SQLiteReportQueries:
    """Read reports from the views of a caller-owned SQLite connection.

    The views calculate each report from the transactions table, the kind of
    each transaction and the merchant of each transaction. This class only
    converts the rows of a query to the types of the core.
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
        try:
            result = self._connection.execute(
                """
                SELECT account, month, income, expense, transfer
                FROM monthly_totals
                ORDER BY month, account
                """
            ).fetchall()
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "read the monthly totals")
            raise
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

    def merchant_key_counts(self) -> tuple[MerchantKeyCount, ...]:
        """Count the transactions of each merchant key, with its merchant.

        The merchant comes from the transaction_merchants view.

        Returns:
            One item for each merchant key that a stored transaction has,
            sorted by the count from high to low, then by the merchant key.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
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
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "read the merchant keys")
            raise
        return tuple(
            MerchantKeyCount(merchant_key=key, merchant=name, transactions=count)
            for key, name, count in result
        )

    def merchant_counts(self) -> tuple[MerchantCount, ...]:
        """Count the aliases and the transactions of each merchant.

        The merchant of each transaction comes from the transaction_merchants
        view.

        Returns:
            One item for each stored merchant, also for a merchant without
            transactions, sorted by the count of transactions from high to
            low, then by the name.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            result = self._connection.execute(
                """
                SELECT
                    m.name,
                    (SELECT count(*) FROM merchant_aliases AS a
                     WHERE a.merchant_id = m.id)  AS aliases,
                    count(tm.transaction_id)      AS transactions
                FROM merchants AS m
                LEFT JOIN transaction_merchants AS tm ON tm.merchant_id = m.id
                GROUP BY m.id
                ORDER BY transactions DESC, m.name
                """
            ).fetchall()
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "read the merchants")
            raise
        return tuple(
            MerchantCount(merchant=name, aliases=aliases, transactions=count)
            for name, aliases, count in result
        )
