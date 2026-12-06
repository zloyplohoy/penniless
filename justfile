_default:
    @just --list

# Run uv check, ruff (lint and format check) and the import rules
check: no-suppressions
    uv check
    uv run ruff check
    uv run ruff format --check
    uv run lint-imports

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
no-suppressions:
    ! git grep --untracked -n -E '#.*(noqa|(fmt|isort): *(off|on|skip)|(type|ty|pyright|mypy): *ignore|pylint: *disable|pragma: *no *(cover|branch))' -- '*.py'

# Run the tests with branch coverage
test:
    uv run coverage run -m pytest

# Report the coverage of the last test run, and fail if it is less than 100%.
# Flags go to "coverage report", for example: just coverage --format=markdown
coverage *flags:
    uv run coverage report {{flags}}
