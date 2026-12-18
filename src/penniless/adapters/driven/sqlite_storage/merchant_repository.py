"""Read and write the merchants and their aliases in a SQLite database."""

import sqlite3

from penniless.adapters.driven.sqlite_storage.database import (
    database_transaction,
    raise_if_storage_failure,
)
from penniless.domain import Merchant
from penniless.ports import UnknownMerchantError


class SQLiteMerchantRepository:
    """Keep the merchants and their aliases in a caller-owned SQLite connection.

    merchants holds one row for each merchant. Its id stays inside this
    adapter. merchant_aliases holds one row for each alias, with the id of
    its merchant, and the delete of a merchant deletes its aliases. A rebuild
    does not touch these tables.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Bind this repository to an open connection.

        Args:
            connection: A connection on the current schema, with foreign keys
                on. The caller owns it.
        """
        self._connection = connection

    def list_merchants(self) -> tuple[Merchant, ...]:
        """Build a Merchant with its aliases for each row of merchants.

        Returns:
            The merchants, sorted by name.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            result = self._connection.execute(
                """
                SELECT m.name, a.merchant_key
                FROM merchants AS m
                LEFT JOIN merchant_aliases AS a ON a.merchant_id = m.id
                ORDER BY m.name
                """
            ).fetchall()
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "read the merchants")
            raise
        aliases: dict[str, set[str]] = {}
        for name, alias in result:
            keys = aliases.setdefault(name, set())
            if alias is not None:
                keys.add(alias)
        return tuple(Merchant(name, frozenset(keys)) for name, keys in aliases.items())

    def add_merchant(self, name: str) -> bool:
        """Insert the merchant into merchants, if no merchant has the name.

        Args:
            name: The name of the merchant.

        Returns:
            True if the merchant is new, False if it was stored already.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            inserted = self._connection.execute(
                """
                INSERT INTO merchants (name)
                VALUES (?)
                ON CONFLICT (name) DO NOTHING
                RETURNING id
                """,
                (name,),
            ).fetchall()
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "add the merchant")
            raise
        return bool(inserted)

    def delete_merchant(self, name: str) -> bool:
        """Delete the merchant. The foreign key deletes its aliases.

        Args:
            name: The name of the merchant.

        Returns:
            True if a merchant was deleted, False if no merchant has the name.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            deleted = self._connection.execute(
                "DELETE FROM merchants WHERE name = ? RETURNING id", (name,)
            ).fetchall()
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "delete the merchant")
            raise
        return bool(deleted)

    def add_alias(self, merchant_key: str, name: str) -> str | None:
        """Store the alias for the merchant, in one database transaction.

        An alias of a different merchant gets the id of this merchant. Call
        add_alias only when the connection has no open database transaction.

        Args:
            merchant_key: The alias.
            name: The name of the merchant.

        Returns:
            The name of the merchant that had the alias before, or None if no
            different merchant had it.

        Raises:
            UnknownMerchantError: No merchant has the name. Nothing changes.
            StorageError: The connection is closed, or the database is locked.
                Nothing changes.
        """
        try:
            with database_transaction(self._connection):
                merchant = self._connection.execute(
                    "SELECT id FROM merchants WHERE name = ?", (name,)
                ).fetchone()
                if merchant is None:
                    raise UnknownMerchantError(name)
                (merchant_id,) = merchant
                previous = self._connection.execute(
                    """
                    SELECT m.name
                    FROM merchant_aliases AS a
                    JOIN merchants AS m ON m.id = a.merchant_id
                    WHERE a.merchant_key = ? AND a.merchant_id <> ?
                    """,
                    (merchant_key, merchant_id),
                ).fetchone()
                self._connection.execute(
                    """
                    INSERT INTO merchant_aliases (merchant_key, merchant_id)
                    VALUES (?, ?)
                    ON CONFLICT (merchant_key) DO UPDATE
                    SET merchant_id = excluded.merchant_id
                    """,
                    (merchant_key, merchant_id),
                )
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "add the alias")
            raise
        return None if previous is None else previous[0]

    def remove_alias(self, merchant_key: str) -> bool:
        """Delete the alias from merchant_aliases.

        Args:
            merchant_key: The alias.

        Returns:
            True if an alias was deleted, False if no merchant had the key.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        try:
            deleted = self._connection.execute(
                """
                DELETE FROM merchant_aliases
                WHERE merchant_key = ?
                RETURNING merchant_id
                """,
                (merchant_key,),
            ).fetchall()
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "remove the alias")
            raise
        return bool(deleted)

    def replace_merchants(self, merchants: tuple[Merchant, ...]) -> None:
        """Delete all merchants and store these, in one database transaction.

        Call replace_merchants only when the connection has no open database
        transaction.

        Args:
            merchants: The new merchant list. The tuple can be empty.

        Raises:
            StorageError: The connection is closed, or the database is locked.
                Nothing changes.
            sqlite3.IntegrityError: A constraint rejects the list, for example
                because two merchants have one alias. Nothing changes.
        """
        try:
            with database_transaction(self._connection):
                self._connection.execute("DELETE FROM merchant_aliases")
                self._connection.execute("DELETE FROM merchants")
                for merchant in merchants:
                    (merchant_id,) = self._connection.execute(
                        "INSERT INTO merchants (name) VALUES (?) RETURNING id",
                        (merchant.name,),
                    ).fetchone()
                    self._connection.executemany(
                        """
                        INSERT INTO merchant_aliases (merchant_key, merchant_id)
                        VALUES (?, ?)
                        """,
                        [(alias, merchant_id) for alias in sorted(merchant.aliases)],
                    )
        except sqlite3.Error as err:
            raise_if_storage_failure(err, "replace the merchants")
            raise
