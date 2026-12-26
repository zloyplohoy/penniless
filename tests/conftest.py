"""Fixtures that several test modules share."""

import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from sample_data import build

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


@pytest.fixture(scope="session")
def _built_sample(tmp_path_factory: pytest.TempPathFactory) -> Path:
    database = tmp_path_factory.mktemp("sample") / "sample.sqlite"
    build(database)
    return database


@pytest.fixture
def sample_database(_built_sample: Path, tmp_path: Path) -> Path:
    """Give the path of a copy of the sample database, which the test can change."""
    return shutil.copyfile(_built_sample, tmp_path / "sample.sqlite")
