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
)
"""Scripts in version order. The script at index 0 is version 1.

Put a new script after the last script. After a database has run a script,
leave that script as it is.
"""
