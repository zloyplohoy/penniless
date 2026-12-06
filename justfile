_default:
    @just --list

check:
    uv check
    uv run ruff check
    uv run lint-imports

# Run the tests
test:
    uv run pytest
