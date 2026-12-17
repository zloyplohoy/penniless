"""Read reports from the views of a SQLite database."""

import sqlite3
from datetime import date
from decimal import Decimal

from penniless.adapters.driven.sqlite_storage.database import raise_if_storage_failure
from penniless.domain import AMOUNT_QUANTUM
from penniless.ports import MonthlyTotals


class SQLiteReportQueries:
    """Read reports from the views of a caller-owned SQLite connection.

    The views calculate each report from the transactions table. This class
    only converts the rows of a view to the types of the core.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Bind the queries to an open connection.

        Args:
            connection: A connection on the current schema. The caller owns it.
        """
        self._connection = connection

    def monthly_totals(self) -> tuple[MonthlyTotals, ...]:
        """Return the money in and the money out of each account in each month.

        Returns:
            One item for each account and month that has a transaction,
            ordered by month, then by account.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            result = self._connection.execute(
                """
                SELECT account, month, money_in, money_out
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
                money_in=Decimal(money_in) * AMOUNT_QUANTUM,
                money_out=Decimal(money_out) * AMOUNT_QUANTUM,
            )
            for account, month, money_in, money_out in result
        )
