default:
    @just --list

check:
    uv check
    uv run ruff check

test:
    uv run pytest
