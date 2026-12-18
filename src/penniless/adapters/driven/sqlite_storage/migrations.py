"""Schema scripts for the SQLite file."""

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE transactions
    (
        id          INTEGER PRIMARY KEY,
        account     TEXT    NOT NULL,
        started_on  TEXT    NOT NULL,
        description TEXT    NOT NULL,
        amount      INTEGER NOT NULL
    );
    """,
    """
    CREATE VIEW monthly_totals AS
    SELECT
        account,
        substr(started_on, 1, 7)                          AS month,
        sum(CASE WHEN amount > 0 THEN amount ELSE 0 END)  AS money_in,
        sum(CASE WHEN amount < 0 THEN amount ELSE 0 END)  AS money_out
    FROM transactions
    GROUP BY account, month;
    """,
    """
    CREATE TABLE exports
    (
        id          INTEGER PRIMARY KEY,
        sha256      TEXT    NOT NULL UNIQUE,
        name        TEXT    NOT NULL,
        ingested_at TEXT    NOT NULL
    );
    """,
    """
    CREATE TABLE export_rows
    (
        id        INTEGER PRIMARY KEY,
        export_id INTEGER NOT NULL REFERENCES exports (id),
        line      INTEGER NOT NULL,
        cells     TEXT    NOT NULL,
        UNIQUE (export_id, line)
    );
    """,
    # An export from before this script has no account. If all stored
    # transactions have the same account, that account is the account of each
    # such export.
    """
    ALTER TABLE exports ADD COLUMN account TEXT NOT NULL DEFAULT '';
    UPDATE exports
    SET account = (SELECT min(account) FROM transactions)
    WHERE (SELECT count(DISTINCT account) FROM transactions) = 1;
    """,
    # Only an export reader can make the identity key of a transaction, so
    # this script cannot give a key to a stored transaction. It removes all
    # transactions. The rebuild command makes them again, with their keys,
    # from the stored rows.
    """
    DELETE FROM transactions;
    ALTER TABLE transactions ADD COLUMN identity_key TEXT NOT NULL;
    CREATE UNIQUE INDEX transactions_identity
        ON transactions (account, identity_key);
    """,
    # Only an export reader can tell the row that gave a transaction, so this
    # script cannot link a stored transaction to its row. It removes all
    # transactions. The rebuild command makes them again from the stored rows,
    # and links each one to the row that gave it.
    """
    DELETE FROM transactions;
    ALTER TABLE transactions
        ADD COLUMN export_row_id INTEGER NOT NULL REFERENCES export_rows (id);
    """,
    # Before this script, the Revolut CSV export reader was the only export
    # reader. Thus each stored export came from the Revolut CSV. SQLite needs
    # a default to add a NOT NULL column. The empty default is not a valid
    # source. Thus an insert without a source fails when the app reads the
    # export.
    """
    ALTER TABLE exports ADD COLUMN source TEXT NOT NULL DEFAULT '';
    UPDATE exports
    SET source = 'Revolut CSV';
    """,
    # A transaction is income, expense or a transfer. A transfer is a link
    # between two transactions, and that link can change, so no table stores
    # the kind. This view gives the kind of each transaction, and each report
    # view reads the kind from it. Thus all reports use the same rule. There
    # are no transfer links yet, so the view gives only income and expense.
    # When the links exist, add the transfer rule to this view.
    """
    CREATE VIEW transaction_kinds AS
    SELECT
        id                                                      AS transaction_id,
        CASE WHEN amount >= 0 THEN 'income' ELSE 'expense' END  AS kind
    FROM transactions;
    DROP VIEW monthly_totals;
    CREATE VIEW monthly_totals AS
    SELECT
        t.account,
        substr(t.started_on, 1, 7)                                AS month,
        sum(CASE WHEN k.kind = 'income' THEN t.amount ELSE 0 END)  AS income,
        sum(CASE WHEN k.kind = 'expense' THEN t.amount ELSE 0 END) AS expense
    FROM transactions AS t
    JOIN transaction_kinds AS k ON k.transaction_id = t.id
    GROUP BY t.account, month;
    """,
    # A transfer link names the outgoing and the incoming transaction of one
    # transfer. After each ingest and rebuild, the app finds the pairs in all
    # stored transactions and replaces all links. A database from before this
    # script has no links. The rebuild command or the next ingest makes them.
    #
    # When a transaction is deleted, SQLite deletes the links that name it.
    # Thus a link always names stored transactions.
    #
    # The kind view now has the transfer rule: a transaction that a link names
    # is a transfer. Each other transaction is income or expense by the sign
    # of its amount. The monthly totals also give the sum of the transfers.
    """
    CREATE TABLE transfers
    (
        id          INTEGER PRIMARY KEY,
        outgoing_id INTEGER NOT NULL UNIQUE
            REFERENCES transactions (id) ON DELETE CASCADE,
        incoming_id INTEGER NOT NULL UNIQUE
            REFERENCES transactions (id) ON DELETE CASCADE,
        CHECK (outgoing_id <> incoming_id)
    );
    DROP VIEW monthly_totals;
    DROP VIEW transaction_kinds;
    CREATE VIEW transaction_kinds AS
    SELECT
        id AS transaction_id,
        CASE
            WHEN id IN (
                SELECT outgoing_id FROM transfers
                UNION ALL
                SELECT incoming_id FROM transfers
            ) THEN 'transfer'
            WHEN amount >= 0 THEN 'income'
            ELSE 'expense'
        END AS kind
    FROM transactions;
    CREATE VIEW monthly_totals AS
    SELECT
        t.account,
        substr(t.started_on, 1, 7)                                  AS month,
        sum(CASE WHEN k.kind = 'income' THEN t.amount ELSE 0 END)   AS income,
        sum(CASE WHEN k.kind = 'expense' THEN t.amount ELSE 0 END)  AS expense,
        sum(CASE WHEN k.kind = 'transfer' THEN t.amount ELSE 0 END) AS transfer
    FROM transactions AS t
    JOIN transaction_kinds AS k ON k.transaction_id = t.id
    GROUP BY t.account, month;
    """,
    # An export can be ingested only for a registered account. Thus a
    # misspelled account name cannot make a second account for the same
    # money. This script registers each account that the stored exports and
    # transactions use. The empty account of an old export is not a name.
    """
    CREATE TABLE accounts
    (
        name TEXT PRIMARY KEY
    );
    INSERT INTO accounts (name)
    SELECT account FROM exports WHERE account <> ''
    UNION
    SELECT account FROM transactions;
    """,
)
"""Scripts in version order. The script at index 0 is version 1.

Put a new script after the last script. After a database has run a script,
leave that script as it is.
"""
