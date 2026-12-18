"""A transaction repository that keeps transactions in memory."""

from penniless.domain import (
    ExportRow,
    IngestedExport,
    SourceRow,
    Transaction,
    TransferPair,
)
from penniless.ports import StoredCounts

type _Identity = tuple[str, str]
"""The account and the identity key of a transaction."""


class InMemoryTransactionRepository:
    """Keep transactions, ingested exports and their rows in memory.

    This class implements the `TransactionRepository` port. It does not keep
    the data after the process stops. Use it in tests and as a simple
    reference implementation of the port.
    """

    def __init__(self) -> None:
        """Make an empty repository."""
        # A dict keeps the order of the first insert of each key. When a key
        # gets a new value, it keeps its position.
        self._items: dict[_Identity, Transaction] = {}
        self._exports: list[IngestedExport] = []
        self._rows: dict[str, tuple[ExportRow, ...]] = {}
        # Each link is the identity of the outgoing and the incoming
        # transaction.
        self._transfers: tuple[tuple[_Identity, _Identity], ...] = ()
        self._accounts: set[str] = set()

    def add_export(
        self,
        export: IngestedExport,
        rows: tuple[ExportRow, ...],
        transactions: tuple[Transaction, ...],
    ) -> StoredCounts:
        """Store the export, its rows and its transactions by their identity.

        If an export with the same sha256 is stored, the method keeps that
        export and its rows, and does not add this export or its rows. The
        method checks the source row of each transaction before it changes
        anything. Thus a bad source row stores nothing.

        Args:
            export: The export that the rows and the transactions came from.
            rows: All rows of the export.
            transactions: The transactions to store, in the order to store
                them.

        Returns:
            The number of transactions that the method inserted, updated and
            skipped.

        Raises:
            ValueError: If the source row of a transaction is not a row of this
                export or a stored row of a stored export.
        """
        new_rows = (
            {}
            if export.sha256 in self._rows
            else {export.sha256: tuple(sorted(rows, key=lambda row: row.line))}
        )
        _check_source_rows(transactions, {**self._rows, **new_rows})
        if new_rows:
            self._exports.append(export)
            self._rows.update(new_rows)
        return self._store(transactions)

    def replace_transactions(
        self, transactions: tuple[Transaction, ...]
    ) -> StoredCounts:
        """Remove all stored transactions, and store these by their identity.

        The method checks the source row of each transaction before it removes
        the stored transactions. Thus a bad source row changes nothing. The
        method also removes all transfer links, because each link names a
        removed transaction.

        Args:
            transactions: The transactions to store, in the order to store
                them.

        Returns:
            The number of transactions that the method inserted, updated and
            skipped.

        Raises:
            ValueError: If the source row of a transaction is not a stored row of
                a stored export.
        """
        _check_source_rows(transactions, self._rows)
        self._items = {}
        self._transfers = ()
        return self._store(transactions)

    def _store(self, transactions: tuple[Transaction, ...]) -> StoredCounts:
        inserted = updated = skipped = 0
        for transaction in transactions:
            identity = _identity(transaction)
            stored = self._items.get(identity)
            if stored == transaction:
                # A skip keeps the stored transaction with its source row.
                skipped += 1
                continue
            if stored is None:
                inserted += 1
            else:
                updated += 1
            self._items[identity] = transaction
        return StoredCounts(inserted=inserted, updated=updated, skipped=skipped)

    def list_all(self) -> tuple[Transaction, ...]:
        """Return all stored transactions.

        Returns:
            All transactions in the repository, in the order they were first
            inserted.
        """
        return tuple(self._items.values())

    def replace_transfers(self, pairs: tuple[TransferPair, ...]) -> None:
        """Remove all transfer links, and keep a link for each pair.

        The method checks all pairs before it removes the links. Thus a bad
        pair changes nothing.

        Args:
            pairs: All transfer pairs to keep.

        Raises:
            ValueError: If a pair names a transaction that is not stored, the
                two transactions of a pair are the same, or two pairs have the
                same outgoing or the same incoming transaction.
        """
        links = tuple(
            (_identity(pair.outgoing), _identity(pair.incoming)) for pair in pairs
        )
        for outgoing, incoming in links:
            for identity in (outgoing, incoming):
                if identity not in self._items:
                    raise ValueError(
                        f"pairs must name stored transactions, got {identity!r}"
                    )
            if outgoing == incoming:
                raise ValueError(
                    f"pairs must name two different transactions, got {outgoing!r}"
                    " two times"
                )
        for side, identities in (
            ("outgoing", [outgoing for outgoing, _ in links]),
            ("incoming", [incoming for _, incoming in links]),
        ):
            if len(set(identities)) != len(identities):
                raise ValueError(
                    f"pairs must each have a different {side} transaction,"
                    f" got {identities!r}"
                )
        self._transfers = links

    def list_transfers(self) -> tuple[TransferPair, ...]:
        """Return a pair with the stored transactions for each link.

        Returns:
            The pairs, sorted by the started-on date, then by the account and
            the identity key of the outgoing transaction.
        """
        pairs = (
            TransferPair(outgoing=self._items[outgoing], incoming=self._items[incoming])
            for outgoing, incoming in self._transfers
        )
        return tuple(
            sorted(
                pairs,
                key=lambda pair: (
                    pair.outgoing.started_on,
                    *_identity(pair.outgoing),
                ),
            )
        )

    def add_account(self, account: str) -> bool:
        """Register an account.

        Args:
            account: The name of the account.

        Returns:
            True if the account is new, False if it was registered already.
        """
        if account in self._accounts:
            return False
        self._accounts.add(account)
        return True

    def list_accounts(self) -> tuple[str, ...]:
        """Return the names of the registered accounts.

        Returns:
            The names, sorted.
        """
        return tuple(sorted(self._accounts))

    def list_exports(self) -> tuple[IngestedExport, ...]:
        """Return the stored exports.

        Returns:
            One export for each different sha256, in the order they were
            first added.
        """
        return tuple(self._exports)

    def list_rows(self, sha256: str) -> tuple[ExportRow, ...]:
        """Return the rows of one stored export.

        Args:
            sha256: The SHA-256 hash of the export.

        Returns:
            The rows in the order of their lines, or an empty tuple for an
            unknown sha256.
        """
        return self._rows.get(sha256, ())


def _identity(transaction: Transaction) -> _Identity:
    return (transaction.account, transaction.identity_key)


def _check_source_rows(
    transactions: tuple[Transaction, ...], rows: dict[str, tuple[ExportRow, ...]]
) -> None:
    source_rows = {
        SourceRow(sha256=sha256, line=row.line)
        for sha256, export_rows in rows.items()
        for row in export_rows
    }
    for transaction in transactions:
        if transaction.source_row not in source_rows:
            raise ValueError(
                f"source_row must be a stored row of a stored export,"
                f" got {transaction.source_row!r}"
            )
