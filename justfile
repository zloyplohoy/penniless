_default:
    @just --list --unsorted

# Run uv check, ruff (lint and format check) and the import rules
check: no-suppressions data-is-ignored
    uv check
    uv run ruff check
    uv run ruff format --check
    uv run lint-imports

# Run the tests with branch coverage
test:
    uv run coverage run -m pytest

# Report the coverage of the last test run, and fail if it is less than 100%
coverage:
    uv run coverage report

# The pattern finds a "#" comment that contains one of these:
#   noqa                          ruff and flake8, also "ruff: noqa"
#   fmt: off/on/skip              the formatter
#   isort: off/on/skip            import sorting
#   type: ignore                  all type checkers
#   ty: ignore                    ty
#   pyright: ignore               pyright
#   mypy: ignore-errors           mypy
#   pylint: disable               pylint
#   pragma: no cover/no branch    coverage
# Spaces after the colon are optional.

# Fail if a Python file has a comment that turns off a check
[private]
no-suppressions:
    ! git grep --untracked -n -E '#.*(noqa|(fmt|isort): *(off|on|skip)|(type|ty|pyright|mypy): *ignore|pylint: *disable|pragma: *no *(cover|branch))' -- '*.py'

# Fail if git can track a file in data/, which holds real financial data
[private]
data-is-ignored:
    @git check-ignore -q data/statement.csv || (echo "data/ must be in .gitignore: it holds real financial data" && exit 1)
