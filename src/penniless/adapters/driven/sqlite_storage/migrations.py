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
    """
    ALTER TABLE exports ADD COLUMN account TEXT NOT NULL DEFAULT '';
    UPDATE exports
    SET account = (SELECT min(account) FROM transactions)
    WHERE (SELECT count(DISTINCT account) FROM transactions) = 1;
    """,
    """
    DELETE FROM transactions;
    ALTER TABLE transactions ADD COLUMN identity_key TEXT NOT NULL;
    CREATE UNIQUE INDEX transactions_identity
        ON transactions (account, identity_key);
    """,
    """
    DELETE FROM transactions;
    ALTER TABLE transactions
        ADD COLUMN export_row_id INTEGER NOT NULL REFERENCES export_rows (id);
    """,
    """
    ALTER TABLE exports ADD COLUMN source TEXT NOT NULL DEFAULT '';
    UPDATE exports
    SET source = 'Revolut CSV';
    """,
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
    """
    CREATE TABLE merchants
    (
        id   INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE
    );
    CREATE TABLE merchant_aliases
    (
        merchant_key TEXT PRIMARY KEY,
        merchant_id  INTEGER NOT NULL REFERENCES merchants (id) ON DELETE CASCADE
    );
    ALTER TABLE transactions ADD COLUMN merchant_key TEXT NOT NULL DEFAULT '';
    UPDATE transactions
    SET merchant_key = merchant_key(description);
    CREATE VIEW transaction_merchants AS
    SELECT
        t.id          AS transaction_id,
        a.merchant_id AS merchant_id
    FROM transactions AS t
    LEFT JOIN merchant_aliases AS a ON a.merchant_key = t.merchant_key;
    """,
    """
    CREATE TABLE categories
    (
        id   INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE
    );
    ALTER TABLE merchants
        ADD COLUMN category_id INTEGER
            REFERENCES categories (id) ON DELETE SET NULL;
    CREATE VIEW transaction_categories AS
    SELECT
        tm.transaction_id AS transaction_id,
        m.category_id     AS category_id
    FROM transaction_merchants AS tm
    LEFT JOIN merchants AS m ON m.id = tm.merchant_id;
    """,
    """
    CREATE VIEW category_totals AS
    SELECT
        substr(t.started_on, 1, 7)                                  AS month,
        c.name                                                      AS category,
        sum(CASE WHEN k.kind = 'income' THEN t.amount ELSE 0 END)   AS income,
        sum(CASE WHEN k.kind = 'expense' THEN t.amount ELSE 0 END)  AS expense
    FROM transactions AS t
    JOIN transaction_kinds AS k ON k.transaction_id = t.id
    JOIN transaction_categories AS tc ON tc.transaction_id = t.id
    LEFT JOIN categories AS c ON c.id = tc.category_id
    WHERE k.kind <> 'transfer'
    GROUP BY month, c.id;
    """,
    """
    CREATE VIEW uncategorized_totals AS
    SELECT
        m.name                                         AS merchant,
        CASE WHEN m.id IS NULL THEN t.merchant_key END AS unassigned_key,
        count(*)                                       AS transactions,
        sum(t.amount)                                  AS total
    FROM transactions AS t
    JOIN transaction_kinds AS k ON k.transaction_id = t.id
    JOIN transaction_categories AS tc ON tc.transaction_id = t.id
    JOIN transaction_merchants AS tm ON tm.transaction_id = t.id
    LEFT JOIN merchants AS m ON m.id = tm.merchant_id
    WHERE k.kind <> 'transfer' AND tc.category_id IS NULL
    GROUP BY m.id, unassigned_key;
    """,
    """
    -- SQLite rejects this column if the table has a row. Thus the migration
    -- stops, and does not lose an export whose bytes nobody stored.
    ALTER TABLE exports ADD COLUMN content BLOB NOT NULL;
    DELETE FROM transactions;
    ALTER TABLE transactions DROP COLUMN export_row_id;
    ALTER TABLE transactions
        ADD COLUMN export_id INTEGER NOT NULL REFERENCES exports (id);
    ALTER TABLE transactions ADD COLUMN line INTEGER NOT NULL;
    DROP TABLE export_rows;
    """,
    """
    -- SQLite rejects each of these columns if its table has a row. Thus the
    -- migration stops, and does not guess the type of a registered account.
    ALTER TABLE accounts ADD COLUMN type TEXT NOT NULL;
    ALTER TABLE exports DROP COLUMN source;
    ALTER TABLE exports DROP COLUMN account;
    ALTER TABLE exports ADD COLUMN account TEXT NOT NULL REFERENCES accounts (name);
    """,
    """
    DROP VIEW uncategorized_totals;
    DROP VIEW category_totals;
    DROP VIEW monthly_totals;
    DROP VIEW transaction_categories;
    DROP VIEW transaction_merchants;
    DROP VIEW transaction_kinds;
    ALTER TABLE transactions DROP COLUMN merchant_key;
    """,
    """
    -- SQLite rejects this column if the table has a row. Thus the migration
    -- stops, and does not guess the kind of a category.
    ALTER TABLE categories ADD COLUMN kind TEXT NOT NULL;
    """,
    """
    ALTER TABLE merchant_aliases RENAME COLUMN merchant_key TO alias;
    DELETE FROM merchants WHERE id NOT IN (SELECT merchant_id FROM merchant_aliases);
    """,
)
"""Scripts in version order. The script at index 0 is version 1.

Put a new script after the last script. After a database has run a script,
leave that script as it is. An old script calls the SQL function merchant_key,
which open_database registers on the connection. Do not call it in a new one.
"""
