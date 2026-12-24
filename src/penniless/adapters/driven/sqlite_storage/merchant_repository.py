"""Read and write the merchants, their aliases and categories in a SQLite database."""

import sqlite3

from penniless.adapters.driven.sqlite_storage.database import (
    database_transaction,
    storage_failures,
)
from penniless.domain import (
    MAX_CATEGORIES,
    Category,
    Kind,
    Merchant,
    MerchantList,
)
from penniless.ports import (
    MerchantExistsError,
    RemovedAlias,
    TooManyCategoriesError,
    UnknownCategoryError,
)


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
            database_transaction(self._connection, read_only=True),
        ):
            categories = self._connection.execute(
                "SELECT name, kind FROM categories"
            ).fetchall()
            result = self._connection.execute(
                """
                SELECT m.name, c.name, a.alias
                FROM merchants AS m
                LEFT JOIN categories AS c ON c.id = m.category_id
                JOIN merchant_aliases AS a ON a.merchant_id = m.id
                """
            ).fetchall()
        aliases: dict[tuple[str, str | None], set[str]] = {}
        for name, category, alias in result:
            aliases.setdefault((name, category), set()).add(alias)
        return MerchantList(
            tuple(Category(name, Kind(kind)) for name, kind in categories),
            tuple(
                Merchant(name, frozenset(texts), category)
                for (name, category), texts in aliases.items()
            ),
        )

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
                """
                DELETE FROM merchants
                WHERE comparison_text(name) = comparison_text(?)
                RETURNING id
                """,
                (name,),
            ).fetchall()
        return bool(deleted)

    def add_alias(self, alias: str, name: str) -> RemovedAlias | None:
        """Store the alias for the merchant, in one database transaction.

        Call add_alias only when the connection has no open database
        transaction.

        Args:
            alias: The alias.
            name: The name of the merchant.

        Returns:
            The removal from the different merchant that had the alias, or
            None.

        Raises:
            StorageError: The connection is closed, or the database is locked.
                Nothing changes.
        """
        with storage_failures("add the alias"), database_transaction(self._connection):
            _, removed = self._give_alias(alias, name)
        return removed

    def rename_merchant(self, name: str, new_name: str, alias: str | None) -> None:
        """Store the new name and the alias, in one database transaction.

        Call rename_merchant only when the connection has no open database
        transaction.

        Args:
            name: The name of the merchant.
            new_name: The new name.
            alias: An alias for the renamed merchant, or None.

        Raises:
            MerchantExistsError: A different merchant has the new name.
                Nothing changes.
            StorageError: The connection is closed, or the database is locked.
                Nothing changes.
        """
        with (
            storage_failures("rename the merchant"),
            database_transaction(self._connection),
        ):
            merchant_id = self._merchant_id(name)
            if self._merchant_id(new_name) not in (None, merchant_id):
                raise MerchantExistsError(new_name)
            self._connection.execute(
                "UPDATE merchants SET name = ? WHERE id = ?", (new_name, merchant_id)
            )
            if alias is not None:
                self._give_alias(alias, new_name)

    def remove_alias(self, alias: str) -> RemovedAlias | None:
        """Delete the alias, in one database transaction.

        Call remove_alias only when the connection has no open database
        transaction.

        Args:
            alias: The alias.

        Returns:
            The removal, or None if no merchant had the alias.

        Raises:
            StorageError: The connection is closed, or the database is locked.
                Nothing changes.
        """
        with (
            storage_failures("remove the alias"),
            database_transaction(self._connection),
        ):
            return self._take_alias(alias)

    def add_category(self, category: Category) -> bool:
        """Insert the category into categories, if no category has the name.

        One statement counts the categories and inserts the new one, so a
        different process cannot add one between the two.

        Args:
            category: The category.

        Returns:
            True if the category is new, False if it was stored already.

        Raises:
            TooManyCategoriesError: The category is not stored, and there is no
                space for it. Nothing changes.
            StorageError: The connection is closed, or the database is locked.
        """
        with storage_failures("add the category"):
            inserted = self._connection.execute(
                """
                INSERT INTO categories (name, kind)
                SELECT ?, ?
                WHERE (SELECT count(*) FROM categories) < ?
                ON CONFLICT (name) DO NOTHING
                RETURNING id
                """,
                (category.name, category.kind, MAX_CATEGORIES),
            ).fetchall()
            stored = self._connection.execute(
                "SELECT id FROM categories WHERE name = ?", (category.name,)
            ).fetchall()
        if not stored:
            raise TooManyCategoriesError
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
            UnknownCategoryError: No category has the name. Nothing changes.
            StorageError: The connection is closed, or the database is locked.
                Nothing changes.
        """
        with (
            storage_failures("set the category"),
            database_transaction(self._connection),
        ):
            merchant_id = self._merchant_id(merchant)
            category_id = None
            if category is not None:
                row = self._connection.execute(
                    "SELECT id FROM categories WHERE name = ?", (category,)
                ).fetchone()
                if row is None:
                    raise UnknownCategoryError(category)
                (category_id,) = row
                if merchant_id is None:
                    merchant_id, _ = self._give_alias(merchant, merchant)
            self._connection.execute(
                "UPDATE merchants SET category_id = ? WHERE id = ?",
                (category_id, merchant_id),
            )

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
            # The delete of a merchant also deletes its aliases.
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
                    INSERT INTO merchant_aliases (alias, merchant_id)
                    VALUES (?, ?)
                    """,
                    [(alias, merchant_id) for alias in sorted(merchant.aliases)],
                )

    def _merchant_id(self, name: str) -> int | None:
        row = self._connection.execute(
            "SELECT id FROM merchants WHERE comparison_text(name) = comparison_text(?)",
            (name,),
        ).fetchone()
        return None if row is None else row[0]

    def _give_alias(self, alias: str, name: str) -> tuple[int, RemovedAlias | None]:
        merchant_id = self._merchant_id(name)
        if merchant_id is None:
            (merchant_id,) = self._connection.execute(
                "INSERT INTO merchants (name) VALUES (?) RETURNING id", (name,)
            ).fetchone()
        owner = self._connection.execute(
            """
            SELECT merchant_id
            FROM merchant_aliases
            WHERE comparison_text(alias) = comparison_text(?)
            """,
            (alias,),
        ).fetchone()
        if owner == (merchant_id,):
            return merchant_id, None
        removed = self._take_alias(alias)
        self._connection.execute(
            "INSERT INTO merchant_aliases (alias, merchant_id) VALUES (?, ?)",
            (alias, merchant_id),
        )
        return merchant_id, removed

    def _take_alias(self, alias: str) -> RemovedAlias | None:
        taken = self._connection.execute(
            """
            DELETE FROM merchant_aliases
            WHERE comparison_text(alias) = comparison_text(?)
            RETURNING merchant_id
            """,
            (alias,),
        ).fetchall()
        if not taken:
            return None
        # All of them have the same merchant, because an alias belongs to one.
        merchant_id = taken[0][0]
        (name, has_alias) = self._connection.execute(
            """
            SELECT
                name,
                EXISTS (SELECT 1 FROM merchant_aliases WHERE merchant_id = m.id)
            FROM merchants AS m
            WHERE id = ?
            """,
            (merchant_id,),
        ).fetchone()
        if not has_alias:
            self._connection.execute(
                "DELETE FROM merchants WHERE id = ?", (merchant_id,)
            )
        return RemovedAlias(name, merchant_deleted=not has_alias)
