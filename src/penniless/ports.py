"""Ports. The core uses them, and driven adapters implement them."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Protocol

from penniless.domain import (
    MAX_CATEGORIES,
    Account,
    AccountType,
    Category,
    IngestedExport,
    Kind,
    MerchantList,
    Period,
    Transaction,
    TransferPair,
)


class ExportChange(Protocol):
    """Write exports, and the transactions that the core makes from them.

    ``TransactionRepository.exclusive_change`` gives this object. Use it only
    inside that ``with`` block.
    """

    def add_export(
        self,
        export: IngestedExport,
        content: bytes,
        transactions: tuple[Transaction, ...],
        pairs: tuple[TransferPair, ...],
    ) -> None:
        """Store a new export, and replace all transactions and transfer links.

        The method stores the export after all stored exports, and then does
        what ``replace_transactions`` does. Thus the stored transactions always
        agree with the stored exports.

        An export with the sha256 of a stored export is a bug, and so is an
        export whose account is not registered. Then the method raises an
        error that is not a ``StorageError``.

        Args:
            export: The new export.
            content: The bytes of the export file, exactly as received.
            transactions: All transactions of all exports, with the new one.
            pairs: All transfer pairs in these transactions.

        Raises:
            StorageError: If the storage fails for a reason outside the app.
        """
        ...

    def replace_transactions(
        self, transactions: tuple[Transaction, ...], pairs: tuple[TransferPair, ...]
    ) -> None:
        """Replace all stored transactions and all stored transfer links.

        Both are derived data. The core makes all of them again from the
        stored exports, so the repository does not find which ones changed.
        The stored exports stay as they are.

        A pair names its two transactions by their identity. The repository
        links the stored transactions. It does not store the other values of
        the transactions in the pair.

        These are bugs: two transactions with the same identity, a source row
        that is not in a stored export, a pair with a transaction that is not
        in ``transactions``, a pair of one transaction with itself, and a
        transaction that is on the same side of two pairs. Then the method
        raises an error that is not a ``StorageError``.

        Args:
            transactions: All transactions, in the order that ``list_all``
                must give them. The tuple can be empty.
            pairs: All transfer pairs. The tuple can be empty.

        Raises:
            StorageError: If the storage fails for a reason outside the app.
        """
        ...

    def move_export(
        self,
        sha256: str,
        account: str,
        transactions: tuple[Transaction, ...],
        pairs: tuple[TransferPair, ...],
    ) -> None:
        """Give a stored export to an account, and replace all transactions and links.

        The export keeps its place in the order of ``list_exports``. The
        method then does what ``replace_transactions`` does. An account that is
        not registered is a bug.

        Args:
            sha256: The SHA-256 hash of a stored export.
            account: The name of the new account.
            transactions: All transactions of all exports after the move.
            pairs: All transfer pairs in these transactions.

        Raises:
            StorageError: If the storage fails for a reason outside the app.
        """
        ...

    def set_period(self, sha256: str, period: Period) -> None:
        """Give a stored export a period, in place of the one it has.

        All else stays as it is, also the place of the export in the order of
        ``list_exports``.

        Args:
            sha256: The SHA-256 hash of a stored export.
            period: The new period.

        Raises:
            StorageError: If the storage fails for a reason outside the app.
        """
        ...

    def remove_export(
        self,
        sha256: str,
        transactions: tuple[Transaction, ...],
        pairs: tuple[TransferPair, ...],
    ) -> None:
        """Delete a stored export, and replace all transactions and links.

        The method deletes the bytes of the export too. A transaction whose
        source row is in the deleted export is a bug.

        Args:
            sha256: The SHA-256 hash of a stored export.
            transactions: All transactions of the other exports.
            pairs: All transfer pairs in these transactions.

        Raises:
            StorageError: If the storage fails for a reason outside the app.
        """
        ...


class TransactionRepository(Protocol):
    """Store transactions and the exports they came from, and give them back.

    The core uses only this port. A storage adapter, such as one for SQLite,
    supplies the implementation.
    """

    def exclusive_change(self) -> AbstractContextManager[ExportChange]:
        """Open a change of the stored exports and transactions.

        Use it in a ``with`` statement. Until the block ends, nobody else can
        change the stored data, so what the block reads from this repository
        is still true when it writes. Others can still read, and they see the
        data from before the change. If someone else is making a change, the
        method waits for a short time.

        When the block ends, all its writes are stored together. If an error
        leaves the block, nothing changes. Do not catch an error of a write
        inside the block.

        Keep the block short: do not wait for a person or a network in it. Do
        not open a change inside a change.

        Returns:
            A context manager that gives the only object that can write
            exports and transactions.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a full disk or a change by someone else that takes
                too long. Then nothing changes.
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

    def export_content(self, sha256: str) -> bytes:
        """Return the bytes of one ingested export, exactly as received.

        The repository must have an export with this sha256. A different
        sha256 is a bug. Then the method raises an error that is not a
        ``StorageError``.

        Args:
            sha256: The SHA-256 hash of the export, as in ``IngestedExport``.

        Returns:
            The bytes of the export file.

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

    def add_account(self, account: Account) -> bool:
        """Register an account, so that exports of that account can be ingested.

        If an account with this name is registered already, it stays as it is,
        also if its type is different.

        Args:
            account: The account.

        Returns:
            True if the account is new, False if its name was registered
            already.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def list_accounts(self) -> tuple[Account, ...]:
        """Return the registered accounts.

        Returns:
            The accounts, sorted by name.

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


@dataclass(frozen=True, slots=True)
class RemovedAlias:
    """Tell which merchant lost an alias.

    Attributes:
        merchant: The name of the merchant that had the alias.
        merchant_deleted: True if it was the last alias of the merchant. Then
            the merchant and its category are gone.
    """

    merchant: str
    merchant_deleted: bool


class MerchantRepository(Protocol):
    """Keep the merchants that the owner adds, their aliases and the categories.

    The merchants and the categories are owner data. A rebuild replaces the
    stored transactions, and does not change the merchants or the categories.
    Only the merchants of the owner are stored, not the automatic ones. Each
    stored merchant has an alias: a change that takes its last alias deletes
    it. A merchant has at most one category.

    The methods compare the names of merchants and the aliases as
    ``comparison_text`` gives them.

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

    def add_alias(self, alias: str, name: str) -> RemovedAlias | None:
        """Give an alias to a merchant, and store the merchant if it is new.

        An alias of a different merchant moves to this merchant, because an
        alias belongs to one merchant. The method does all of this or nothing.

        Args:
            alias: The alias, valid as in ``Merchant``.
            name: The name of the merchant, valid as in ``Merchant``. A stored
                merchant keeps its name as it is.

        Returns:
            The removal from the different merchant, or None if no different
            merchant had the alias.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
                Then nothing changes.
        """
        ...

    def rename_merchant(self, name: str, new_name: str, alias: str | None) -> None:
        """Give a merchant a new name. It keeps its aliases and its category.

        With an alias, the method also gives the alias to the renamed
        merchant, and stores the merchant if no stored merchant has the old
        name. The method does all of this or nothing.

        Args:
            name: The name of the merchant.
            new_name: The new name, valid as in ``Merchant``. It can be the
                old name in a different case.
            alias: An alias for the renamed merchant, valid as in
                ``Merchant``, or None.

        Raises:
            MerchantExistsError: If a different stored merchant has the new
                name. Then nothing changes.
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
                Then nothing changes.
        """
        ...

    def remove_alias(self, alias: str) -> RemovedAlias | None:
        """Take an alias from the merchant that has it.

        Args:
            alias: The alias.

        Returns:
            The removal, or None if no merchant had the alias.

        Raises:
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
                Then nothing changes.
        """
        ...

    def add_category(self, category: Category) -> bool:
        """Store a new category without merchants.

        If a category with this name is stored already, it stays as it is,
        also if its kind is different.

        Args:
            category: The category.

        Returns:
            True if the category is new, False if a category has the name
            already.

        Raises:
            TooManyCategoriesError: If the category is new, and there are
                ``MAX_CATEGORIES`` already. Nothing changes.
            StorageError: If the storage fails for a reason outside the app,
                for example a database file that a different process uses.
        """
        ...

    def set_category_kind(self, name: str, kind: Kind) -> None:
        """Give a category a kind in place of the one that it has.

        Args:
            name: The name of the category.
            kind: The new kind.

        Raises:
            UnknownCategoryError: If no category has the name. Then nothing
                changes.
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

        If no stored merchant has the name, the method stores a merchant with
        the name, the name as its alias, and the category. Without a category,
        it then stores nothing, because an automatic merchant has none.

        Args:
            merchant: The name of the merchant.
            category: The name of the category, or None to take the category
                away.

        Raises:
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


class MerchantExistsError(Exception):
    """Tell that a different stored merchant has the new name of a merchant.

    The core defines this error, and a ``MerchantRepository`` raises it for a
    rename.

    Attributes:
        name: The new name that the caller gave.
    """

    def __init__(self, name: str) -> None:
        """Make the error for one name.

        Args:
            name: The new name that the caller gave.
        """
        super().__init__(f"a different merchant has the name {name!r}")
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


class StorageError(Exception):
    """Tell that the storage failed for a reason outside the app.

    The core defines this error. A ``TransactionRepository`` and a
    ``MerchantRepository`` raise only this error when their storage fails.
    Examples are a full disk, a database file that a different process uses,
    or a COMMIT that fails. An adapter converts the errors of its libraries to
    this error with ``raise ... from err``, so the original error stays
    available as ``__cause__``. Callers catch this error and not the errors of
    the libraries.

    An error that comes from a bug, for example SQL that does not fit the
    schema, is not a ``StorageError``. The adapter does not convert it.
    """


class ExportReader(Protocol):
    """Read the exports of one account type and give their transactions.

    The core uses only this port. Each account type has its own adapter. The
    adapter knows the rules of the source (encoding, columns, signs, fees and
    row states) and converts each row to the core convention.

    The core keeps the bytes of each export and reads them again in a rebuild.
    Thus a fix in any part of the adapter applies to exports that are already
    ingested. If a bank changes the format of its exports, the adapter must
    read the new format and also each earlier format. The same transaction
    must get the same identity key from each format.
    """

    @property
    def account_type(self) -> AccountType:
        """The type of the accounts whose exports this export reader reads."""
        ...

    def period_from_name(self, name: str) -> Period | None:
        """Read the period of an export from its file name.

        How a source names its files is a rule of the source. The period is
        only a suggestion for the owner, so a name without one is not an error.

        Args:
            name: The name of the export file, without its folder.

        Returns:
            The period, or ``None`` if the name does not have a period that is
            valid. The owner or a browser can change a name, and a source can
            leave the period out of it.
        """
        ...

    def read(self, content: bytes, export: IngestedExport) -> tuple[Transaction, ...]:
        """Convert one export to transactions in the core convention.

        Args:
            content: The bytes of the export file. The adapter decodes them,
                because the encoding is a rule of the source.
            export: The register entry of the export. Each transaction gets
                the account of the export.

        Returns:
            The transactions in the order of their rows in the file. Rows that
            moved no money, or that are not complete, give no transaction. The
            read is all or nothing: the tuple is complete before the method
            returns.

            The source row of each transaction is the sha256 of the export and
            the line of the row that gave the transaction.

            The adapter makes the identity key of each transaction only from
            the row fields that stay the same across exports of its source.
            If two rows of the export have the same such fields, the key also
            has the occurrence number of the row among them (1, 2, and so
            on). Thus each transaction of one export has a different key, and
            an export that overlaps it gives the same keys again.

        Raises:
            InvalidExportError: If the export is bad, for example: the
                encoding is wrong, the export is from a different source, the
                header does not have the columns of the source, or a cell is
                not valid. If one row is bad, the error gives the line of that
                row. Then the method returns no transactions.
        """
        ...


class InvalidExportError(Exception):
    """Tell that an export is bad and where the problem is.

    The core defines this error, and an ``ExportReader`` raises only this
    error for a bad export. An adapter converts the errors of its
    libraries to this error with ``raise ... from err``, so the original error
    stays available as ``__cause__``. Callers catch this error and not the
    errors of the libraries.

    ``str(error)`` is ``"<account type>, line <line>: <problem>"``, or
    ``"<account type>: <problem>"`` if the problem is not on one line.

    Attributes:
        account_type: The account type of the export reader that read the
            export.
        problem: What is wrong, for example
            ``"header must be present, got an empty file"``.
        line: The line in the export file where the problem is. The first
            line of the file is line 1. ``None`` if the problem is in the
            whole export, for example a wrong header or a wrong encoding.
    """

    def __init__(
        self, account_type: AccountType, problem: str, line: int | None = None
    ) -> None:
        """Make the error and its message.

        Args:
            account_type: The account type of the export reader.
            problem: What is wrong.
            line: The line in the export file where the problem is, or
                ``None`` if the problem is in the whole export.
        """
        location = account_type if line is None else f"{account_type}, line {line}"
        super().__init__(f"{location}: {problem}")
        self.account_type = account_type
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
        """Read a merchant list that ``write`` wrote.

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


class TooManyCategoriesError(Exception):
    """Tell that there is no space for a new category."""

    def __init__(self) -> None:
        """Make the error with the largest number of categories."""
        super().__init__(f"there can be only {MAX_CATEGORIES} categories")


class InvalidMerchantListError(Exception):
    """Tell that a file is not a valid merchant list, and what is wrong.

    The core defines this error, and a ``MerchantListFormat`` raises only this
    error for a bad file. An adapter converts the errors of its libraries and
    of the domain checks to this error with ``raise ... from err``. ``str(error)``
    tells the problem.
    """


class DatabaseFile(Protocol):
    """Copy the whole database, or replace it.

    A backup holds the bytes that this port gives. The core does not know what
    is in them.
    """

    def snapshot(self) -> bytes:
        """Copy the database at one moment, also while the app uses it.

        The database keeps its schema version. A snapshot never runs a
        migration.

        Returns:
            The bytes of the copy.

        Raises:
            StorageError: If there is no database, or it cannot be read.
            InvalidBackupError: If the database is damaged.
        """
        ...

    def replace(self, content: bytes, timestamp: str) -> Path | None:
        """Put a snapshot in the place of the database.

        The method checks the snapshot first. If a check fails, the database
        does not change. The app sees the old database or the new one, and
        never a part of one.

        Args:
            content: The bytes that ``snapshot`` gave.
            timestamp: The time of the change. It names the file that keeps
                the previous database.

        Returns:
            The file that has the previous database, or ``None`` if there was
            no database.

        Raises:
            InvalidBackupError: If the content is damaged, is not a database
                of the app, or is from a newer version of the app.
            StorageError: If the new database cannot be written.
        """
        ...


class BackupEncryption(Protocol):
    """Encrypt backups with a public key, and decrypt them with a private key.

    The computer that makes backups stores only the public key, so it cannot
    read them again. The owner keeps the private key.
    """

    def new_private_key(self) -> str:
        """Make a private key. The method does not store it."""
        ...

    def use_private_key(self, private_key: str) -> None:
        """Store the public key of a private key, for the next backups.

        Args:
            private_key: The private key. The method does not store it.

        Raises:
            InvalidPrivateKeyError: If the text is not a private key.
            StorageError: If the public key cannot be written.
        """
        ...

    def encrypt(self, content: bytes) -> bytes:
        """Encrypt the content for the owner of the private key.

        Raises:
            StorageError: If there is no public key yet.
        """
        ...

    def decrypt(self, content: bytes, private_key: str) -> bytes:
        """Decrypt what ``encrypt`` gave.

        Raises:
            InvalidPrivateKeyError: If the text is not a private key.
            InvalidBackupError: If the private key is for other backups, or
                the content is damaged.
        """
        ...


class BackupStorage(Protocol):
    """Keep encrypted backups in a place outside this computer.

    The timestamp of a backup is its name. Timestamps sort by time.
    """

    def store(self, timestamp: str, content: bytes) -> None:
        """Store a backup, and check that all its bytes arrived.

        Raises:
            BackupStorageError: If the storage did not store the backup.
        """
        ...

    def timestamps(self) -> tuple[str, ...]:
        """List the stored backups, oldest first.

        Raises:
            BackupStorageError: If the storage does not answer.
        """
        ...

    def load(self, timestamp: str) -> bytes:
        """Give the bytes of a stored backup.

        Args:
            timestamp: One of ``timestamps``.

        Raises:
            BackupStorageError: If the storage did not give all the bytes.
        """
        ...


class BackupStorageLogin(Protocol):
    """Get permission from the owner to use a backup storage."""

    def log_in(
        self, client_id: str, client_secret: str, show: Callable[[str, str], None]
    ) -> str:
        """Ask for permission, and wait until the owner gives it.

        Args:
            client_id: The ID of the client that the owner registered.
            client_secret: The secret of that client.
            show: Shows the owner an address to open and a code to enter there.

        Returns:
            The login, as text. The backup storage reads it later. It is a
            secret.

        Raises:
            BackupStorageError: If the owner or the storage refuses.
        """
        ...


class BackupAlert(Protocol):
    """Tell a service outside this computer that a backup was made.

    That service sends the owner a message when it hears nothing for too long.
    Thus the owner also learns about a computer that is off.
    """

    def backup_made(self) -> None:
        """Tell that a backup was made.

        Raises:
            BackupStorageError: If the service does not answer.
        """
        ...


class InvalidBackupError(Exception):
    """Tell that a backup cannot be restored, and why."""


class InvalidPrivateKeyError(Exception):
    """Tell that a text is not a private key. The message never has the text."""


class BackupStorageError(Exception):
    """Tell that a service outside this computer failed or refused.

    The core defines this error. An adapter converts the errors of its
    libraries to this error with ``raise ... from err``.
    """
