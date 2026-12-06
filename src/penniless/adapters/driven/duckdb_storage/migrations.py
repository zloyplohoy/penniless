"""The schema changes of the DuckDB database."""

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE SEQUENCE transaction_id;
    CREATE TABLE transactions
    (
        id           BIGINT PRIMARY KEY DEFAULT nextval('transaction_id'),
        account      VARCHAR        NOT NULL,
        started_on   DATE           NOT NULL,
        description  VARCHAR        NOT NULL,
        amount       DECIMAL(18, 2) NOT NULL
    );
    """,
)
"""The schema changes, oldest first. Version N is MIGRATIONS[N - 1].

Only add a migration at the end. Do not change or move a migration, because
a database that has applied it does not apply it again.
"""
