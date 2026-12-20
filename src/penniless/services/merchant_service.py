"""The service that keeps the merchant list."""

from dataclasses import dataclass
from typing import BinaryIO

from penniless.domain import Category, Kind, Merchant, MerchantList, merchant_key
from penniless.ports import MerchantListFormat, MerchantRepository


class CategoryKindError(Exception):
    """Tell that a stored category has a different kind.

    Attributes:
        stored: The category as it is stored.
        kind: The kind that the caller gave.
    """

    def __init__(self, stored: Category, kind: Kind) -> None:
        """Make the error for one category.

        Args:
            stored: The category as it is stored.
            kind: The kind that the caller gave.
        """
        super().__init__(
            f"the category {stored.name!r} exists already with the kind"
            f" {stored.kind.value!r}, got {kind.value!r}"
        )
        self.stored = stored
        self.kind = kind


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
    """Keep the merchant list, and back it up.

    The owner gives a merchant key to a merchant as an alias. The service
    makes the key from any text with the merchant key rule, so the owner can
    give a description as it is. The owner also keeps a list of categories,
    and gives each merchant at most one of them.

    The service uses only the ports. The composition root gives it the
    adapters.
    """

    def __init__(
        self, repository: MerchantRepository, list_format: MerchantListFormat
    ) -> None:
        """Make the service with its dependencies.

        Args:
            repository: Keeps the merchants, their aliases and the categories.
            list_format: Writes and reads the backup file of the merchant list.
        """
        self._repository = repository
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

    def add_category(self, name: str, kind: Kind) -> bool:
        """Add a category without merchants.

        Args:
            name: The name of the category.
            kind: The kind of the category.

        Returns:
            True if the category is new, False if a category has the name
            already.

        Raises:
            ValueError: If the name is not valid for a ``Category``.
            CategoryKindError: If the category exists with a different kind.
                Then it keeps that kind.
            StorageError: If the repository cannot add the category. The
                service does not change the error of the repository.
        """
        added = self._repository.add_category(Category(name, kind))
        (stored,) = (
            category
            for category in self._repository.merchant_list().categories
            if category.name == name
        )
        if stored.kind is not kind:
            raise CategoryKindError(stored, kind)
        return added

    def set_category_kind(self, name: str, kind: Kind) -> None:
        """Give a category a kind in place of the one that it has.

        The reports then use the new kind for each transaction of the
        category, also for a transaction that is stored already.

        Args:
            name: The name of the category.
            kind: The new kind.

        Raises:
            UnknownCategoryError: If no category has the name.
            StorageError: If the repository cannot store the kind. The service
                does not change the error of the repository.
        """
        self._repository.set_category_kind(name, kind)

    def delete_category(self, name: str) -> bool:
        """Delete a category. Its merchants stay, without a category.

        Args:
            name: The name of the category.

        Returns:
            True if the category was deleted, False if no category has the
            name.

        Raises:
            StorageError: If the repository cannot delete the category. The
                service does not change the error of the repository.
        """
        return self._repository.delete_category(name)

    def set_category(self, merchant: str, category: str | None) -> None:
        """Give a merchant a category in place of the one that it has.

        Each transaction of the merchant then has this category, also a
        transaction that is stored already.

        Args:
            merchant: The name of the merchant.
            category: The name of the category, or None to take the category
                away.

        Raises:
            UnknownMerchantError: If no merchant has the name.
            UnknownCategoryError: If no category has the name.
            StorageError: If the repository cannot store the category. The
                service does not change the error of the repository.
        """
        self._repository.set_category(merchant, category)

    def export_merchants(self, stream: BinaryIO) -> MerchantList:
        """Write the merchant list to a backup file.

        Args:
            stream: A binary stream to write to. The caller owns the stream.

        Returns:
            The merchant list that the service wrote.

        Raises:
            StorageError: If the repository cannot read the merchant list.
                Then the service writes nothing.
        """
        merchant_list = self._repository.merchant_list()
        self._list_format.write(merchant_list, stream)
        return merchant_list

    def import_merchants(self, stream: BinaryIO) -> MerchantList:
        """Replace the whole merchant list with the one of a backup file.

        The service reads the whole file before it changes the stored list.
        Thus a bad file changes nothing. The categories are part of the list,
        so a file without categories leaves none.

        Args:
            stream: A binary stream at the start of the file. The caller owns
                the stream.

        Returns:
            The merchant list that is stored now.

        Raises:
            InvalidMerchantListError: If the file is not a valid merchant list.
                Then nothing changes.
            StorageError: If the repository cannot replace the merchant list.
                Then nothing changes.
        """
        merchant_list = self._list_format.read(stream)
        self._repository.replace_merchant_list(merchant_list)
        return merchant_list


def _alias(text: str) -> str:
    key = merchant_key(text)
    if key == "":
        raise ValueError(
            f"alias must have a merchant key that is not empty, got {text!r}"
        )
    return key
