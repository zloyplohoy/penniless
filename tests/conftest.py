"""Fixtures that several test modules share."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from penniless.adapters.driven.sqlite_storage.database import open_database


@pytest.fixture
def connection() -> Iterator[sqlite3.Connection]:
    """Yield a connection to a new database in memory, and close it after the test."""
    with open_database(Path(":memory:")) as connection:
        yield connection


@pytest.fixture
def closed() -> sqlite3.Connection:
    """Give a closed connection, so each storage call raises StorageError."""
    with open_database(Path(":memory:")) as connection:
        return connection
