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
)
"""Scripts in version order. The script at index 0 is version 1.

Put a new script after the last script. After a database has run a script,
leave that script as it is.
"""
