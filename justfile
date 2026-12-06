_default:
    @just --list

# Run uv check, ruff and the import rules. A suppression comment fails the
# check: ruff ignores noqa, and ty has no setting to ignore "ty: ignore".
check:
    uv check
    uv run ruff check --ignore-noqa
    uv run lint-imports
    ! git grep --untracked -n -E 'ty: *ignore' -- '*.py'

# Run the tests
test:
    uv run pytest
