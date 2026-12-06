_default:
    @just --list

# Run uv check, ruff and the import rules
check: no-suppressions
    uv check
    uv run ruff check
    uv run lint-imports

# Fail if a Python file has a comment that turns off a check
no-suppressions:
    ! git grep --untracked -n -E '#.*(noqa|(fmt|isort): *(off|on|skip)|(type|ty|pyright|mypy): *ignore|pylint: *disable|pragma: *no *(cover|branch))' -- '*.py'

# Run the tests
test:
    uv run pytest
