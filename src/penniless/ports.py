"""Ports. The core uses them, and driven adapters implement them."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import BinaryIO, Protocol

from penniless.domain import (
    ExportRow,
    IngestedExport,
    MerchantList,
    Transaction,
    TransferPair,
)


@dataclass(frozen=True, slots=True)
class StoredCounts:
    """Tell what a repository did with each transaction that it got.

    Attributes:
        inserted: The number of new transactions that the repository added.
        updated: The number of stored transactions that got new values.
        skipped: The number of transactions that the repository had already,
            with the same values.
    """

    inserted: int
    updated: int
    skipped: int


class TransactionRepository(Protocol):
    """Store transactions with their exports and rows, and give them back.

    The core uses only this port. A storage adapter, such as one for SQLite,
    supplies the implementation.
    """

    def add_export(
        self,
        export: IngestedExport,
        rows: tuple[ExportRow, ...],
        transactions: tuple[Transaction, ...],
    ) -> StoredCounts:
        """Store one ingested export, its rows and its transactions, or none of them.

        If the method cannot store the export, one of the rows or one of the
        transactions, it stores none of them. Thus a failure does not leave
        part of an export in the repository, and the register of exports
        names only exports whose rows and transactions are stored.

        If the repository has an export with the same sha256, the method keeps
        that first export with its name, ingested_at, account and rows. It
        does not add a second export, and it does not store the rows again:
        the same bytes give the same rows. It stores the transactions all the
        same, by their identity.

        Two transactions are the same transaction if they have the same
        account and the same identity key. The method stores each transaction
        in the order of the tuple:

        - If the repository does not have the same transaction, the method
          inserts it after all stored transactions, with its source row.
        - If the repository has the same transaction with the same
          started_on, description and amount, the method skips it. The
          stored transaction keeps its source row, because a skip changes
          nothing.
        - If the repository has the same transaction with a different value,
          the method updates the stored transaction to the new values and
          the new source row, because the stored values now come from that row.
          The transaction keeps its position in the order of ``list_all``.

        If the tuple has the same transaction two or more times, the method
        stores each one as if it came in a later call. Thus the last one
        wins.

        The source row of each transaction must be a row of this export or a
        stored row of a stored export. A different source row is a bug. Then the
        method raises an error that is not a ``StorageError``, and stores
        nothing.

        Args:
            export: The export that the rows and the transactions came from.
            rows: All rows of the export. Each row has a different line. The
                tuple can be empty.
            transactions: The transactions to store, in the order to store
                them. The tuple can be empty.

        Returns:
            The number of transactions that the method inserted, updated and
            skipped. The sum is the length of ``transactions``.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a full disk or a database file that a different
                process uses. Then the method stores neither the export nor
                its rows nor the transactions.
        """
        ...

    def replace_transactions(
        self, transactions: tuple[Transaction, ...]
    ) -> StoredCounts:
        """Remove all stored transactions, and store these transactions in their place.

        The method stores the transactions by their identity, as
        ``add_export`` does, after it removes all stored transactions. Thus
        the repository has each transaction one time, with the source of the
        values that it stores. The exports and their rows stay as they are.
        If the method cannot store one of the transactions, it keeps the
        transactions that were stored before the call.

        The method also removes all stored transfer links, because each link
        names a removed transaction. Call ``replace_transfers`` after this
        method to store the links again.

        The source row of each transaction must be a stored row of a stored
        export. A different source row is a bug. Then the method raises an error
        that is not a ``StorageError``, and keeps the transactions that were
        stored before the call.

        Args:
            transactions: The transactions to store, in the order to store
                them. The tuple can be empty.

        Returns:
            The number of transactions that the method inserted, updated and
            skipped. ``inserted`` is the number of stored transactions after
            the call.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
                Then the stored transactions do not change.
        """
        ...

    def replace_transfers(self, pairs: tuple[TransferPair, ...]) -> None:
        """Remove all stored transfer links, and store links for these pairs.

        A transfer link is derived data. Matching is a pure function of all
        stored transactions, so the caller makes all pairs again from
        ``list_all`` and gives all of them to this method. The method does not
        find which links changed. It replaces all links. Thus each run of
        matching on the same transactions gives the same stored links, and a
        run after a failed run corrects the links.

        A pair names its two transactions by their account and identity key.
        The repository links the stored transactions. It does not store the
        other values of the transactions in the pair.

        Each transaction of a pair must be a stored transaction. The two
        transactions of a pair must be different. A transaction can be the
        outgoing transaction of only one pair, and the incoming transaction of
        only one pair. A different pair is a bug. Then the method raises an
        error that is not a ``StorageError``, and the stored links do not
        change.

        Args:
            pairs: All transfer pairs to store. The tuple can be empty.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
                Then the stored links do not change.
        """
        ...

    def list_transfers(self) -> tuple[TransferPair, ...]:
        """Return the stored transfer links as pairs.

        Returns:
            One pair for each stored link, with the stored transactions. The
            pairs are sorted by the started-on date, then by the account and
            the identity key of the outgoing transaction.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def list_rows(self, sha256: str) -> tuple[ExportRow, ...]:
        """Return the rows of one ingested export.

        Args:
            sha256: The SHA-256 hash of the export, as in ``IngestedExport``.

        Returns:
            The rows of the export, in the order of their lines. An empty
            tuple if the repository has no export with this sha256.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def list_all(self) -> tuple[Transaction, ...]:
        """Return all stored transactions.

        Returns:
            All transactions in the repository, in the order they were first
            inserted. An update does not change the order. Each transaction
            has the source row of its stored values. The result is a tuple, so a
            caller cannot change the stored transactions through it.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def add_account(self, account: str) -> bool:
        """Register an account, so that exports of that account can be ingested.

        An account that is registered already stays as it is.

        Args:
            account: The name of the account. It is not blank.

        Returns:
            True if the account is new, False if it was registered already.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def list_accounts(self) -> tuple[str, ...]:
        """Return the names of the registered accounts.

        Returns:
            The names, sorted.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def list_exports(self) -> tuple[IngestedExport, ...]:
        """Return the register of ingested exports.

        Returns:
            One item for each different sha256, in the order of the first
            ingestion.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...


class MerchantRepository(Protocol):
    """Keep the merchants that the owner adds, their aliases and the categories.

    The merchants and the categories are owner data. A rebuild replaces the
    stored transactions, and does not change the merchants or the categories.
    Each alias is a merchant key, and a merchant key is an alias of at most
    one merchant. A merchant has at most one category.

    One port keeps all of them, because an import replaces them together.

    The core uses only this port. A storage adapter, such as one for SQLite,
    supplies the implementation.
    """

    def merchant_list(self) -> MerchantList:
        """Return the stored categories, and the merchants with their aliases.

        Returns:
            The merchant list. It is empty if nothing is stored.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def add_merchant(self, name: str) -> bool:
        """Store a new merchant without aliases and without a category.

        A merchant that is stored already keeps its aliases and its category.

        Args:
            name: The name of the merchant, valid as in ``Merchant``.

        Returns:
            True if the merchant is new, False if a merchant has the name
            already.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def delete_merchant(self, name: str) -> bool:
        """Delete a merchant and its aliases.

        Args:
            name: The name of the merchant.

        Returns:
            True if the merchant was deleted, False if no merchant has the
            name.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def add_alias(self, merchant_key: str, name: str) -> str | None:
        """Give a merchant key to a merchant as an alias.

        If a different merchant has the merchant key, the key moves to this
        merchant, because a merchant key has at most one merchant.

        Args:
            merchant_key: The alias, valid as in ``Merchant``.
            name: The name of the merchant.

        Returns:
            The name of the merchant that the key moved from, or None if no
            different merchant had the key.

        Raises:
            UnknownMerchantError: If no merchant has the name. Then nothing
                changes.
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
                Then nothing changes.
        """
        ...

    def remove_alias(self, merchant_key: str) -> bool:
        """Take a merchant key from the merchant that has it.

        Args:
            merchant_key: The alias.

        Returns:
            True if a merchant had the key, False if no merchant had it.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def add_category(self, name: str) -> bool:
        """Store a new category without merchants.

        A category that is stored already keeps its merchants.

        Args:
            name: The name of the category, valid as in ``MerchantList``.

        Returns:
            True if the category is new, False if a category has the name
            already.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def delete_category(self, name: str) -> bool:
        """Delete a category. Its merchants stay, without a category.

        Args:
            name: The name of the category.

        Returns:
            True if the category was deleted, False if no category has the
            name.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def set_category(self, merchant: str, category: str | None) -> None:
        """Give a merchant a category in place of the one that it has.

        Args:
            merchant: The name of the merchant.
            category: The name of the category, or None to take the category
                away.

        Raises:
            UnknownMerchantError: If no merchant has the name. Then nothing
                changes.
            UnknownCategoryError: If no category has the name. Then nothing
                changes.
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
                Then nothing changes.
        """
        ...

    def replace_merchant_list(self, merchant_list: MerchantList) -> None:
        """Replace all stored categories, merchants and aliases with this list.

        After the call, ``merchant_list`` gives this list. The replacement is
        all or nothing.

        Args:
            merchant_list: The new merchant list. It can be empty.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
                Then the stored merchant list does not change.
        """
        ...


class UnknownMerchantError(Exception):
    """Tell that no stored merchant has the name that a caller gave.

    The core defines this error, and a ``MerchantRepository`` raises it for an
    unknown name.

    Attributes:
        name: The name that the caller gave.
    """

    def __init__(self, name: str) -> None:
        """Make the error for one name.

        Args:
            name: The name that the caller gave.
        """
        super().__init__(f"name must be the name of a merchant, got {name!r}")
        self.name = name


class UnknownCategoryError(Exception):
    """Tell that no stored category has the name that a caller gave.

    The core defines this error, and a ``MerchantRepository`` raises it for an
    unknown name.

    Attributes:
        name: The name that the caller gave.
    """

    def __init__(self, name: str) -> None:
        """Make the error for one name.

        Args:
            name: The name that the caller gave.
        """
        super().__init__(f"category must be the name of a category, got {name!r}")
        self.name = name


@dataclass(frozen=True, slots=True)
class MerchantKeyCount:
    """The number of stored transactions of one merchant key.

    Attributes:
        merchant_key: The merchant key of the descriptions.
        merchant: The name of the merchant that has the key as an alias, or
            None if no merchant has it.
        transactions: The number of stored transactions with this merchant
            key. Transfers are counted too.
    """

    merchant_key: str
    merchant: str | None
    transactions: int


@dataclass(frozen=True, slots=True)
class MerchantCount:
    """The category of one merchant, and its number of aliases and transactions.

    Attributes:
        merchant: The name of the merchant.
        category: The name of the category of the merchant, or None if it has
            no category.
        aliases: The number of aliases of the merchant.
        transactions: The number of stored transactions whose merchant key is
            an alias of the merchant. Transfers are counted too.
    """

    merchant: str
    category: str | None
    aliases: int
    transactions: int


@dataclass(frozen=True, slots=True)
class CategoryCount:
    """The number of merchants and stored transactions of one category.

    Attributes:
        category: The name of the category.
        merchants: The number of merchants with this category.
        transactions: The number of stored transactions whose merchant has
            this category. Transfers are counted too.
    """

    category: str
    merchants: int
    transactions: int


@dataclass(frozen=True, slots=True)
class MonthlyTotals:
    """The income, the expense and the transfers of one account in one month.

    The kind of a transaction is not stored, because a transfer is a link
    between two transactions, and that link can change. The storage
    calculates the kind in one location, so all reports use the same rule.

    Attributes:
        account: The account.
        month: The first day of the month. The month of a transaction is the
            month of its started-on date.
        income: The sum of the amounts of the income transactions. It is 0 or
            more.
        expense: The sum of the amounts of the expense transactions. It is 0
            or less.
        transfer: The sum of the amounts of the transfer transactions. A
            transfer out of the account makes it smaller, and a transfer in to
            the account makes it larger.
    """

    account: str
    month: date
    income: Decimal
    expense: Decimal
    transfer: Decimal


@dataclass(frozen=True, slots=True)
class CategoryTotals:
    """The income and the expense of one category in one month, without transfers.

    Attributes:
        category: The name of the category, or None for the transactions
            without a category.
        month: The first day of the month. The month of a transaction is the
            month of its started-on date.
        income: The sum of the amounts of the income transactions, such as
            refunds. It is 0 or more.
        expense: The sum of the amounts of the expense transactions. It is 0
            or less.
    """

    category: str | None
    month: date
    income: Decimal
    expense: Decimal

    @property
    def total(self) -> Decimal:
        """The sum of the income and the expense. A refund offsets an expense."""
        return self.income + self.expense


@dataclass(frozen=True, slots=True)
class UncategorizedTotal:
    """The total of one merchant without a category, or of one unassigned key.

    Attributes:
        merchant: The name of the merchant, or None for a merchant key that no
            merchant has.
        merchant_key: The merchant key that no merchant has, or None for a
            merchant.
        transactions: The number of transactions, without transfers.
        total: The sum of their amounts. A refund offsets an expense.
    """

    merchant: str | None
    merchant_key: str | None
    transactions: int
    total: Decimal


class ReportQueries(Protocol):
    """Give reports that the storage calculates from the stored transactions.

    The core uses only this port. A storage adapter, such as one for SQLite,
    supplies the implementation.
    """

    def monthly_totals(self) -> tuple[MonthlyTotals, ...]:
        """Return the income, the expense and the transfers of each account and month.

        Returns:
            One item for each account and month that has a transaction,
            ordered by month, then by account.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def category_totals(self) -> tuple[CategoryTotals, ...]:
        """Return the income and the expense of each category and month.

        Returns:
            One item for each category and month that has a transaction that is
            not a transfer, ordered by month, then by the total from the
            largest expense up, then by the category. The item without a
            category is the last one of its month.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def uncategorized_totals(self) -> tuple[UncategorizedTotal, ...]:
        """Return the totals of what the owner can still give a category.

        Returns:
            One item for each merchant without a category, and one for each
            merchant key without a merchant, that has a transaction that is not
            a transfer. They are ordered by the total from the largest spend
            up, then by the merchant or the merchant key.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def merchant_key_counts(self) -> tuple[MerchantKeyCount, ...]:
        """Return each merchant key of the stored transactions, with its count.

        Returns:
            One item for each merchant key that a stored transaction has,
            sorted by the count from high to low, then by the merchant key.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def merchant_counts(self) -> tuple[MerchantCount, ...]:
        """Return each merchant with its category and its counts.

        Returns:
            One item for each stored merchant, also for a merchant without
            transactions, sorted by the count of transactions from high to
            low, then by the name.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def category_counts(self) -> tuple[CategoryCount, ...]:
        """Return each category with its number of merchants and transactions.

        Returns:
            One item for each stored category, also for a category without
            merchants, sorted by the count of transactions from high to low,
            then by the name.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...


class StorageError(Exception):
    """Tell that the storage failed for a reason outside the app.

    The core defines this error. A ``TransactionRepository``, a
    ``MerchantRepository`` and a ``ReportQueries`` raise only this error when
    their storage fails.
    Examples are a full disk, a database file that a different process uses,
    or a COMMIT that fails. An adapter converts the errors of its libraries to
    this error with ``raise ... from err``, so the original error stays
    available as ``__cause__``. Callers catch this error and not the errors of
    the libraries.

    An error that comes from a bug, for example SQL that does not fit the
    schema, is not a ``StorageError``. The adapter does not convert it.
    """


class ExportReader(Protocol):
    """Read an export from one source and give its rows and transactions.

    The core uses only this port. Each source, such as the Revolut CSV,
    has its own adapter. The adapter knows the rules of the source (encoding,
    columns, signs, fees and row states) and converts each row to the core
    convention.

    The read has two steps. ``rows`` splits the export into rows and does not
    change the text of a cell. ``transactions`` converts rows to transactions.
    Thus the core can keep the rows and convert them again later.

    The core can have an export reader for each of several sources. It uses
    ``recognizes`` to find the export reader for a new export, and
    ``source`` to find it again for a stored export.
    """

    @property
    def source(self) -> str:
        """The name of the source, for example ``"Revolut CSV"``.

        Each export reader has a different name. The core stores the name
        with each export. A rebuild uses the name to find the export reader
        that converts the stored rows again. The stored rows are in the
        format of their source, so only that export reader can convert them.
        """
        ...

    def recognizes(self, export: BinaryIO) -> bool:
        """Tell if the export comes from the source of this export reader.

        The person who ingests an export does not tell its source. The file
        name does not tell it reliably. Only the content of the export can
        tell it, and only the adapter knows the format of its source. Thus
        the core asks each export reader, and the core does not know the
        format.

        The method reads only as much of the export as it needs, for example
        the header of a CSV file or the title of a sheet. The caller owns the
        stream. The method does not close it, and it does not move back to
        the start. Thus the caller gives a new stream to each export reader.

        The method uses the same rule that ``rows`` uses for the start of the
        export. Thus if the method returns True, ``rows`` does not reject the
        start of the export.

        Args:
            export: The export as a binary stream, at its start.

        Returns:
            True if the start of the export has the format of this source,
            for example its header or its title. False for any
            other content, for example an empty export, an export of a
            different source, text in a different encoding, or a binary
            file. The method does not raise for such content.
        """
        ...

    def rows(self, export: BinaryIO) -> tuple[ExportRow, ...]:
        """Split one export into its rows.

        The caller owns the stream: the caller opens it before the call and
        closes it after the call. This method only reads the stream. It does
        not close it.

        Args:
            export: The export as a binary stream, for example a file opened
                with ``open(path, "rb")`` or an ``io.BytesIO``. The adapter
                decodes the bytes, because the encoding is a rule of the source.

        Returns:
            All rows of the export in the order of the file, also the rows
            that give no transaction. The read is all or nothing: the tuple
            is complete before the method returns.

            The adapter decides which lines of the export are rows. It keeps
            each line that ``transactions`` needs, because a rebuild has only
            the stored rows. For example, a CSV reader uses the header for
            the column names and does not keep it as a row. A reader of a
            report with sections keeps the title, section and total lines as
            rows, because they tell the section of each line below them.

        Raises:
            InvalidExportError: If the export is bad, for example: the
                encoding is wrong, the export is not valid in the format of
                the source, the header is missing or does not have the
                columns of the source, or a row has too few or too many
                cells. Then the method returns no rows.
        """
        ...

    def transactions(
        self, rows: tuple[ExportRow, ...], export: IngestedExport
    ) -> tuple[Transaction, ...]:
        """Convert the rows of one export to transactions in the core convention.

        Args:
            rows: The rows of one export, in the order of the file, as
                ``rows`` gives them.
            export: The ingested export that the rows come from. Each
                transaction gets the account of the export.

        Returns:
            The transactions in the order of the rows. Rows that moved no
            money, or that are not complete, give no transaction. The
            conversion is all or nothing: the tuple is complete before the
            method returns.

            The source row of each transaction is the sha256 of the export and
            the line of the row that gave the transaction.

            The adapter makes the identity key of each transaction only from
            the row fields that stay the same across exports of its source.
            If two rows of the export have the same such fields, the key also
            has the occurrence number of the row among them (1, 2, and so
            on). Thus each transaction of one export has a different key, and
            an export that overlaps it gives the same keys again.

        Raises:
            InvalidExportError: If a row is bad, for example a row without a
                column that the source must have, or a cell that is not valid.
                The error gives the line of that row. Then the method returns
                no transactions.
        """
        ...


class InvalidExportError(Exception):
    """Tell that an export is bad and where the problem is.

    The core defines this error, and an ``ExportReader`` raises only this
    error for a bad export. An adapter converts the errors of its
    libraries to this error with ``raise ... from err``, so the original error
    stays available as ``__cause__``. Callers catch this error and not the
    errors of the libraries.

    ``str(error)`` is ``"<source>, line <line>: <problem>"``, or
    ``"<source>: <problem>"`` if the problem is not on one line.

    Attributes:
        source: The name of the source, for example ``"Revolut CSV"``, or
            ``"Unknown source"`` if no export reader recognizes the export.
        problem: What is wrong, for example
            ``"header must be present, got an empty file"``.
        line: The line in the export file where the problem is. The first
            line of the file is line 1. ``None`` if the problem is in the
            whole export, for example a wrong header or a wrong encoding.
    """

    def __init__(self, source: str, problem: str, line: int | None = None) -> None:
        """Make the error and its message.

        Args:
            source: The name of the source, for example ``"Revolut CSV"``.
            problem: What is wrong.
            line: The line in the export file where the problem is, or
                ``None`` if the problem is in the whole export.
        """
        location = source if line is None else f"{source}, line {line}"
        super().__init__(f"{location}: {problem}")
        self.source = source
        self.problem = problem
        self.line = line


class MerchantListFormat(Protocol):
    """Write the merchant list to a file, and read it back.

    The owner keeps the file as a backup of the categories, the merchants and
    their aliases.
    The core uses only this port. An adapter supplies one file format.
    """

    def write(self, merchant_list: MerchantList, stream: BinaryIO) -> None:
        """Write the merchant list to the stream.

        The same list gives the same bytes, so two backups can be compared
        line by line.

        Args:
            merchant_list: The merchant list.
            stream: A binary stream to write to. The caller owns the stream.
                The method does not close it.
        """
        ...

    def read(self, stream: BinaryIO) -> MerchantList:
        """Read a merchant list that ``write`` wrote, also in an older version.

        Args:
            stream: A binary stream at the start of the file. The caller owns
                the stream. The method reads it to the end and does not close
                it.

        Returns:
            The merchant list of the file.

        Raises:
            InvalidMerchantListError: If the file is not a merchant list of
                this format, for example the wrong encoding, a different
                format, an unknown version, or a list that is not a valid
                ``MerchantList``.
        """
        ...


class InvalidMerchantListError(Exception):
    """Tell that a file is not a valid merchant list, and what is wrong.

    The core defines this error, and a ``MerchantListFormat`` raises only this
    error for a bad file. An adapter converts the errors of its libraries and
    of the domain checks to this error with ``raise ... from err``. ``str(error)``
    tells the problem.
    """
