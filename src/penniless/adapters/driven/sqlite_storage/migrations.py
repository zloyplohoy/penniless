"""Schema scripts for the SQLite file."""

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE accounts
    (
        name TEXT PRIMARY KEY,
        type TEXT NOT NULL
    );
    CREATE TABLE exports
    (
        id          INTEGER PRIMARY KEY,
        sha256      TEXT    NOT NULL UNIQUE,
        name        TEXT    NOT NULL,
        ingested_at TEXT    NOT NULL,
        content     BLOB    NOT NULL,
        account     TEXT    NOT NULL REFERENCES accounts (name)
    );
    CREATE TABLE transactions
    (
        id           INTEGER PRIMARY KEY,
        account      TEXT    NOT NULL,
        started_on   TEXT    NOT NULL,
        description  TEXT    NOT NULL,
        amount       INTEGER NOT NULL,
        identity_key TEXT    NOT NULL,
        export_id    INTEGER NOT NULL REFERENCES exports (id),
        line         INTEGER NOT NULL
    );
    CREATE UNIQUE INDEX transactions_identity
        ON transactions (account, identity_key);
    CREATE TABLE transfers
    (
        id          INTEGER PRIMARY KEY,
        outgoing_id INTEGER NOT NULL UNIQUE
            REFERENCES transactions (id) ON DELETE CASCADE,
        incoming_id INTEGER NOT NULL UNIQUE
            REFERENCES transactions (id) ON DELETE CASCADE,
        CHECK (outgoing_id <> incoming_id)
    );
    CREATE TABLE categories
    (
        id   INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL
    );
    CREATE TABLE merchants
    (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL UNIQUE,
        category_id INTEGER REFERENCES categories (id) ON DELETE SET NULL
    );
    CREATE TABLE merchant_aliases
    (
        alias       TEXT PRIMARY KEY,
        merchant_id INTEGER NOT NULL REFERENCES merchants (id) ON DELETE CASCADE
    );
    """,
    """
    ALTER TABLE exports ADD COLUMN first_day TEXT;
    ALTER TABLE exports ADD COLUMN last_day TEXT
        CHECK ((first_day IS NULL) = (last_day IS NULL));
    """,
)
"""Scripts in version order. The script at index 0 is version 1.

Put a new script after the last script. After a database has run a script,
leave that script as it is.
"""
