_default:
    @just --list

# Run uv check and ruff
check:
    uv check
    uv run ruff check

# Run the tests
test:
    uv run pytest
