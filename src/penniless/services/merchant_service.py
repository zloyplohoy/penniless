"""The service that keeps the merchants of the owner and counts their transactions."""

from dataclasses import dataclass
from typing import BinaryIO

from penniless.domain import Merchant, merchant_key
from penniless.ports import (
    MerchantCount,
    MerchantKeyCount,
    MerchantListFormat,
    MerchantRepository,
    ReportQueries,
)


@dataclass(frozen=True, slots=True)
class AddedAlias:
    """Tell what one added alias did.

    Attributes:
        merchant_key: The merchant key that the service made from the text.
        moved_from: The name of the merchant that had the key before, or None
            if no different merchant had it.
    """

    merchant_key: str
    moved_from: str | None


@dataclass(frozen=True, slots=True)
class RemovedAlias:
    """Tell what one removed alias did.

    Attributes:
        merchant_key: The merchant key that the service made from the text.
        removed: True if a merchant had the key, False if no merchant had it.
    """

    merchant_key: str
    removed: bool


class MerchantService:
    """Keep the merchants and their aliases, count their transactions, and back them up.

    The owner gives a merchant key to a merchant as an alias. The service
    makes the key from any text with the merchant key rule, so the owner can
    give a description as it is.

    The service uses only the ports. The composition root gives it the
    adapters. The counts come from the report port, because the storage gives
    the merchant of each transaction from the aliases.
    """

    def __init__(
        self,
        repository: MerchantRepository,
        queries: ReportQueries,
        list_format: MerchantListFormat,
    ) -> None:
        """Make the service with its dependencies.

        Args:
            repository: Keeps the merchants and their aliases.
            queries: Counts the transactions of each merchant key and merchant.
            list_format: Writes and reads the backup file of the merchant list.
        """
        self._repository = repository
        self._queries = queries
        self._list_format = list_format

    def add_merchant(self, name: str) -> bool:
        """Add a merchant without aliases.

        Args:
            name: The name of the merchant.

        Returns:
            True if the merchant is new, False if a merchant has the name
            already.

        Raises:
            ValueError: If the name is not valid for a ``Merchant``.
            StorageError: If the repository cannot add the merchant. The
                service does not change the error of the repository.
        """
        return self._repository.add_merchant(Merchant(name).name)

    def delete_merchant(self, name: str) -> bool:
        """Delete a merchant and its aliases.

        Args:
            name: The name of the merchant.

        Returns:
            True if the merchant was deleted, False if no merchant has the
            name.

        Raises:
            StorageError: If the repository cannot delete the merchant. The
                service does not change the error of the repository.
        """
        return self._repository.delete_merchant(name)

    def add_alias(self, name: str, text: str) -> AddedAlias:
        """Give the merchant key of a text to a merchant.

        A merchant key has at most one merchant, so a key of a different
        merchant moves to this merchant.

        Args:
            name: The name of the merchant.
            text: A description or a merchant key.

        Returns:
            The merchant key, and the merchant that it moved from.

        Raises:
            ValueError: If the text gives an empty merchant key.
            UnknownMerchantError: If no merchant has the name.
            StorageError: If the repository cannot store the alias. The
                service does not change the error of the repository.
        """
        key = _alias(text)
        return AddedAlias(key, self._repository.add_alias(key, name))

    def remove_alias(self, text: str) -> RemovedAlias:
        """Take the merchant key of a text from the merchant that has it.

        Args:
            text: A description or a merchant key.

        Returns:
            The merchant key, and whether a merchant had it.

        Raises:
            ValueError: If the text gives an empty merchant key.
            StorageError: If the repository cannot remove the alias. The
                service does not change the error of the repository.
        """
        key = _alias(text)
        return RemovedAlias(key, self._repository.remove_alias(key))

    def list_merchants(self) -> tuple[MerchantCount, ...]:
        """Return each merchant with its number of aliases and transactions.

        Returns:
            One item for each merchant, sorted by the count of transactions
            from high to low, then by the name.

        Raises:
            StorageError: If the storage cannot count. The service does not
                change the error of the port.
        """
        return self._queries.merchant_counts()

    def list_merchant_keys(self) -> tuple[MerchantKeyCount, ...]:
        """Return each merchant key of the stored transactions, with its count.

        Returns:
            One item for each merchant key, sorted by the count from high to
            low, then by the merchant key.

        Raises:
            StorageError: If the storage cannot count. The service does not
                change the error of the port.
        """
        return self._queries.merchant_key_counts()

    def export_merchants(self, stream: BinaryIO) -> tuple[Merchant, ...]:
        """Write the merchant list to a backup file.

        Args:
            stream: A binary stream to write to. The caller owns the stream.

        Returns:
            The merchants that the service wrote.

        Raises:
            StorageError: If the repository cannot read the merchants. Then
                the service writes nothing.
        """
        merchants = self._repository.list_merchants()
        self._list_format.write(merchants, stream)
        return merchants

    def import_merchants(self, stream: BinaryIO) -> tuple[Merchant, ...]:
        """Replace all merchants and aliases with the merchant list of a backup file.

        The service reads the whole file before it changes the merchants.
        Thus a bad file changes nothing.

        Args:
            stream: A binary stream at the start of the file. The caller owns
                the stream.

        Returns:
            The merchants that are stored now.

        Raises:
            InvalidMerchantListError: If the file is not a valid merchant list.
                Then nothing changes.
            StorageError: If the repository cannot replace the merchants. Then
                nothing changes.
        """
        merchants = self._list_format.read(stream)
        self._repository.replace_merchants(merchants)
        return merchants


def _alias(text: str) -> str:
    key = merchant_key(text)
    if key == "":
        raise ValueError(
            f"alias must have a merchant key that is not empty, got {text!r}"
        )
    return key
