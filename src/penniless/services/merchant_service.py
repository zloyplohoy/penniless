"""The service that keeps the merchant list."""

from typing import BinaryIO

from penniless.domain import (
    MAX_CATEGORIES,
    Category,
    Kind,
    Merchant,
    MerchantList,
    comparison_text,
)
from penniless.ports import (
    InvalidMerchantListError,
    MerchantListFormat,
    MerchantRepository,
    RemovedAlias,
    TransactionRepository,
)
from penniless.services.invalid_input import InvalidInputError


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


class UnknownMerchantError(Exception):
    """Tell that no merchant has the name that a caller gave.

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


class MerchantService:
    """Keep the merchant list, and back it up.

    The owner groups descriptions by giving them to a merchant as aliases. The
    owner also keeps a list of categories, and gives each merchant at most one
    of them.

    The service uses only the ports. The composition root gives it the
    adapters.
    """

    def __init__(
        self,
        repository: MerchantRepository,
        list_format: MerchantListFormat,
        transactions: TransactionRepository,
    ) -> None:
        """Make the service with its dependencies.

        Args:
            repository: Keeps the merchants, their aliases and the categories.
            list_format: Writes and reads the backup file of the merchant list.
            transactions: Gives the descriptions that name the automatic
                merchants.
        """
        self._repository = repository
        self._list_format = list_format
        self._transactions = transactions

    def merchant(self, name: str) -> Merchant:
        """Give the merchant that has a name, with its aliases and its category.

        Args:
            name: The name of the merchant. It can be an automatic one.

        Returns:
            The stored merchant, or the automatic merchant that has the name.

        Raises:
            UnknownMerchantError: If no merchant has the name.
            StorageError: If a repository cannot read its data. The service
                does not change the error of the repository.
        """
        merchant_list = self._repository.merchant_list()
        found = _merchant_name(
            merchant_list, [t.description for t in self._transactions.list_all()], name
        )
        stored = {merchant.name: merchant for merchant in merchant_list.merchants}
        if found in stored:
            return stored[found]
        (automatic,) = merchant_list.merchants_of([found])
        return automatic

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

    def rename_merchant(self, name: str, new_name: str) -> None:
        """Give a merchant a new name. It keeps its aliases and its category.

        The merchant also keeps its transactions. A transaction can belong to
        it only because the description is its name. Then the old name becomes
        an alias. Thus an automatic merchant becomes a stored merchant.

        Args:
            name: The name of the merchant. It can be an automatic one.
            new_name: The new name.

        Raises:
            InvalidInputError: If the new name is not valid for a
                ``Merchant``.
            UnknownMerchantError: If no merchant has the name.
            MerchantExistsError: If a different stored merchant has the new
                name. The service does not merge merchants.
            StorageError: If the repository cannot store the name. The service
                does not change the error of the repository.
        """
        try:
            Merchant(new_name)
        except ValueError as err:
            raise InvalidInputError(str(err)) from err
        merchant_list = self._repository.merchant_list()
        descriptions = [t.description for t in self._transactions.list_all()]
        old_name = _merchant_name(merchant_list, descriptions, name)
        (owner,) = merchant_list.merchants_of([old_name])
        is_description = comparison_text(old_name) in map(comparison_text, descriptions)
        alias = old_name if is_description and owner.name == old_name else None
        self._repository.rename_merchant(old_name, new_name, alias)

    def add_alias(self, name: str, alias: str) -> RemovedAlias | None:
        """Give a description to a merchant, and add the merchant if it is new.

        A description belongs to one merchant, so an alias of a different
        merchant moves to this merchant.

        Args:
            name: The name of the merchant.
            alias: The description. No transaction needs to have it yet.

        Returns:
            The removal from the different merchant, or None if no different
            merchant had the alias.

        Raises:
            InvalidInputError: If the name or the alias is not valid for a
                ``Merchant``.
            StorageError: If the repository cannot store the alias. The
                service does not change the error of the repository.
        """
        try:
            Merchant(name, frozenset({alias}))
        except ValueError as err:
            raise InvalidInputError(str(err)) from err
        return self._repository.add_alias(alias, name)

    def remove_alias(self, alias: str) -> RemovedAlias | None:
        """Take a description from the merchant that has it as an alias.

        Args:
            alias: The alias.

        Returns:
            The removal, or None if no merchant had the alias.

        Raises:
            StorageError: If the repository cannot remove the alias. The
                service does not change the error of the repository.
        """
        return self._repository.remove_alias(alias)

    def add_category(self, name: str, kind: Kind) -> bool:
        """Add a category without merchants.

        Args:
            name: The name of the category.
            kind: The kind of the category.

        Returns:
            True if the category is new, False if a category has the name
            already.

        Raises:
            InvalidInputError: If the name is not valid for a ``Category``.
            CategoryKindError: If the category exists with a different kind.
                Then it keeps that kind.
            TooManyCategoriesError: If the category is new, and there are
                ``MAX_CATEGORIES`` already.
            StorageError: If the repository cannot add the category. The
                service does not change the error of the repository.
        """
        try:
            new = Category(name, kind)
        except ValueError as err:
            raise InvalidInputError(str(err)) from err
        added = self._repository.add_category(new)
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
        transaction that is stored already. An automatic merchant that gets a
        category becomes a stored merchant.

        Args:
            merchant: The name of the merchant. It can be an automatic one.
            category: The name of the category, or None to take the category
                away.

        Raises:
            UnknownMerchantError: If no merchant has the name.
            UnknownCategoryError: If no category has the name.
            StorageError: If the repository cannot store the category. The
                service does not change the error of the repository.
        """
        name = _merchant_name(
            self._repository.merchant_list(),
            [t.description for t in self._transactions.list_all()],
            merchant,
        )
        self._repository.set_category(name, category)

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
            InvalidMerchantListError: If the file is not a valid merchant list,
                or has more than ``MAX_CATEGORIES`` categories. Then nothing
                changes.
            StorageError: If the repository cannot replace the merchant list.
                Then nothing changes.
        """
        merchant_list = self._list_format.read(stream)
        count = len(merchant_list.categories)
        if count > MAX_CATEGORIES:
            raise InvalidMerchantListError(
                f"merchant list must have {MAX_CATEGORIES} categories or fewer,"
                f" got {count}"
            )
        self._repository.replace_merchant_list(merchant_list)
        return merchant_list


def _merchant_name(
    merchant_list: MerchantList, descriptions: list[str], name: str
) -> str:
    merchants = (*merchant_list.merchants, *merchant_list.merchants_of(descriptions))
    names = {comparison_text(m.name): m.name for m in merchants}
    if comparison_text(name) not in names:
        raise UnknownMerchantError(name)
    return names[comparison_text(name)]
