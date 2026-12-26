lint_suppression := 'noqa'
format_suppression := '(fmt|isort): *(off|on|skip)'
type_check_suppression := '(type|ty|pyright|mypy): *ignore'
pylint_suppression := 'pylint: *disable'
coverage_suppression := 'pragma: *no *(cover|branch)'
suppression_comment := '#.*(' + lint_suppression + '|' + format_suppression + '|' + type_check_suppression + '|' + pylint_suppression + '|' + coverage_suppression + ')'

# Check the types, the style, the import rules, the tests with 100% branch coverage, and the dependencies
[parallel]
python: _python-uv-check _python-ruff-check _python-ruff-format _python-import-linter _python-no-suppressions _python-coverage _python-uv-audit

_python-uv-check: _sync
    @just _step python-uv-check uv check --no-sync

_python-ruff-check: _sync
    @just _step python-ruff-check uv run --no-sync ruff check

_python-ruff-format: _sync
    @just _step python-ruff-format uv run --no-sync ruff format --check

_python-import-linter: _sync
    @just _step python-import-linter uv run --no-sync lint-imports

_python-no-suppressions:
    @just _step python-no-suppressions sh -c {{ quote("git grep --untracked -n -E '" + suppression_comment + "' -- '*.py'; [ $? -eq 1 ]") }}

_python-coverage: _sync css
    @just _step python-coverage sh -c 'uv run --no-sync coverage run -m pytest && uv run --no-sync coverage report'

# Find known vulnerabilities in the dependencies. Needs the network
_python-uv-audit:
    @just _step python-uv-audit uv audit --locked
