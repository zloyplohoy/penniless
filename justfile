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

# Find known vulnerabilities in the dependencies. Needs the network
audit:
    uv audit

lint_suppression := 'noqa'
format_suppression := '(fmt|isort): *(off|on|skip)'
type_check_suppression := '(type|ty|pyright|mypy): *ignore'
pylint_suppression := 'pylint: *disable'
coverage_suppression := 'pragma: *no *(cover|branch)'
suppression_comment := '#.*(' + lint_suppression + '|' + format_suppression + '|' + type_check_suppression + '|' + pylint_suppression + '|' + coverage_suppression + ')'

[private]
no-suppressions:
    ! git grep --untracked -n -E '{{suppression_comment}}' -- '*.py'

[private]
data-is-ignored:
    @git check-ignore -q data/statement.csv || (echo "data/ must be in .gitignore: it holds real financial data" && exit 1)
