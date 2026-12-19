"""Read and write the merchants, their aliases and categories in a SQLite database."""

import sqlite3

from penniless.adapters.driven.sqlite_storage.database import (
    database_transaction,
    storage_failures,
)
from penniless.domain import Category, Kind, Merchant, MerchantList
from penniless.ports import UnknownCategoryError, UnknownMerchantError


class SQLiteMerchantRepository:
    """Keep the merchant list in a caller-owned SQLite connection.

    categories holds one row for each category, with its kind. merchants holds
    one row for each merchant, with the id of its category or NULL, and the
    delete of a category sets it to NULL. merchant_aliases holds one row for
    each alias, with the id of its merchant, and the delete of a merchant
    deletes its aliases. The ids stay inside this adapter. A rebuild does not
    touch these tables.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        """Bind this repository to an open connection.

        Args:
            connection: A connection on the current schema, with foreign keys
                on. The caller owns it.
        """
        self._connection = connection

    def merchant_list(self) -> MerchantList:
        """Build the merchant list from the rows of the three tables.

        One database transaction reads all rows, so a change of a different
        process cannot come between the categories and the merchants. Call
        merchant_list only when the connection has no open database
        transaction.

        Returns:
            The merchant list.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with (
            storage_failures("read the merchant list"),
            database_transaction(self._connection),
        ):
            categories = self._connection.execute(
                "SELECT name, kind FROM categories"
            ).fetchall()
            result = self._connection.execute(
                """
                SELECT m.name, c.name, a.merchant_key
                FROM merchants AS m
                LEFT JOIN categories AS c ON c.id = m.category_id
                LEFT JOIN merchant_aliases AS a ON a.merchant_id = m.id
                """
            ).fetchall()
        aliases: dict[tuple[str, str | None], set[str]] = {}
        for name, category, alias in result:
            keys = aliases.setdefault((name, category), set())
            if alias is not None:
                keys.add(alias)
        return MerchantList(
            tuple(Category(name, Kind(kind)) for name, kind in categories),
            tuple(
                Merchant(name, frozenset(keys), category)
                for (name, category), keys in aliases.items()
            ),
        )

    def add_merchant(self, name: str) -> bool:
        """Insert the merchant into merchants, if no merchant has the name.

        Args:
            name: The name of the merchant.

        Returns:
            True if the merchant is new, False if it was stored already.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("add the merchant"):
            inserted = self._connection.execute(
                """
                INSERT INTO merchants (name)
                VALUES (?)
                ON CONFLICT (name) DO NOTHING
                RETURNING id
                """,
                (name,),
            ).fetchall()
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
        with storage_failures("delete the merchant"):
            deleted = self._connection.execute(
                "DELETE FROM merchants WHERE name = ? RETURNING id", (name,)
            ).fetchall()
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
        with storage_failures("add the alias"), database_transaction(self._connection):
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
        with storage_failures("remove the alias"):
            deleted = self._connection.execute(
                """
                DELETE FROM merchant_aliases
                WHERE merchant_key = ?
                RETURNING merchant_id
                """,
                (merchant_key,),
            ).fetchall()
        return bool(deleted)

    def add_category(self, category: Category) -> bool:
        """Insert the category into categories, if no category has the name.

        Args:
            category: The category.

        Returns:
            True if the category is new, False if it was stored already.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("add the category"):
            inserted = self._connection.execute(
                """
                INSERT INTO categories (name, kind)
                VALUES (?, ?)
                ON CONFLICT (name) DO NOTHING
                RETURNING id
                """,
                (category.name, category.kind),
            ).fetchall()
        return bool(inserted)

    def set_category_kind(self, name: str, kind: Kind) -> None:
        """Store the kind of the category.

        Args:
            name: The name of the category.
            kind: The new kind.

        Raises:
            UnknownCategoryError: No category has the name. Nothing changes.
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("set the kind of the category"):
            updated = self._connection.execute(
                "UPDATE categories SET kind = ? WHERE name = ? RETURNING id",
                (kind, name),
            ).fetchall()
        if not updated:
            raise UnknownCategoryError(name)

    def delete_category(self, name: str) -> bool:
        """Delete the category. The foreign key takes it from its merchants.

        Args:
            name: The name of the category.

        Returns:
            True if a category was deleted, False if no category has the name.

        Raises:
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("delete the category"):
            deleted = self._connection.execute(
                "DELETE FROM categories WHERE name = ? RETURNING id", (name,)
            ).fetchall()
        return bool(deleted)

    def set_category(self, merchant: str, category: str | None) -> None:
        """Store the category of the merchant, in one database transaction.

        Call set_category only when the connection has no open database
        transaction.

        Args:
            merchant: The name of the merchant.
            category: The name of the category, or None to take the category
                away.

        Raises:
            UnknownMerchantError: No merchant has the name. Nothing changes.
            UnknownCategoryError: No category has the name. Nothing changes.
            StorageError: The connection is closed, or the database is locked.
                Nothing changes.
        """
        with (
            storage_failures("set the category"),
            database_transaction(self._connection),
        ):
            # An unknown category gives NULL here. The error rolls it back.
            updated = self._connection.execute(
                """
                UPDATE merchants
                SET category_id = (SELECT id FROM categories WHERE name = ?)
                WHERE name = ?
                RETURNING category_id
                """,
                (category, merchant),
            ).fetchone()
            if updated is None:
                raise UnknownMerchantError(merchant)
            (category_id,) = updated
            if category is not None and category_id is None:
                raise UnknownCategoryError(category)

    def replace_merchant_list(self, merchant_list: MerchantList) -> None:
        """Delete the stored list and store this one, in one database transaction.

        Call replace_merchant_list only when the connection has no open
        database transaction.

        Args:
            merchant_list: The new merchant list. It can be empty.

        Raises:
            StorageError: The connection is closed, or the database is locked.
                Nothing changes.
        """
        with (
            storage_failures("replace the merchant list"),
            database_transaction(self._connection),
        ):
            self._connection.execute("DELETE FROM merchant_aliases")
            self._connection.execute("DELETE FROM merchants")
            self._connection.execute("DELETE FROM categories")
            self._connection.executemany(
                "INSERT INTO categories (name, kind) VALUES (?, ?)",
                [(c.name, c.kind) for c in merchant_list.categories],
            )
            for merchant in merchant_list.merchants:
                (merchant_id,) = self._connection.execute(
                    """
                    INSERT INTO merchants (name, category_id)
                    VALUES (?, (SELECT id FROM categories WHERE name = ?))
                    RETURNING id
                    """,
                    (merchant.name, merchant.category),
                ).fetchone()
                self._connection.executemany(
                    """
                    INSERT INTO merchant_aliases (merchant_key, merchant_id)
                    VALUES (?, ?)
                    """,
                    [(alias, merchant_id) for alias in sorted(merchant.aliases)],
                )
