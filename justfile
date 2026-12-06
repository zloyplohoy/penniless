_default:
    @just --list

# Run uv check, ruff and the import rules
check:
    uv check
    uv run ruff check
    uv run lint-imports

# Run the tests
test:
    uv run pytest
