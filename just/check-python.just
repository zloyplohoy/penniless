import '_web.just'

lint_suppression := 'noqa'
format_suppression := '(fmt|isort): *(off|on|skip)'
type_check_suppression := '(type|ty|pyright|mypy): *ignore'
pylint_suppression := 'pylint: *disable'
coverage_suppression := 'pragma: *no *(cover|branch)'
suppression_comment := '#.*(' + lint_suppression + '|' + format_suppression + '|' + type_check_suppression + '|' + pylint_suppression + '|' + coverage_suppression + ')'

# Check the Python code
[parallel]
python: _python-uv-check _python-ruff-check _python-ruff-format _python-import-linter _python-no-suppressions _python-coverage _python-uv-audit

_python-uv-check: _sync
    @just _step {{ recipe_name() }} uv check --no-sync

_python-ruff-check: _sync
    @just _step {{ recipe_name() }} uv run --no-sync ruff check

_python-ruff-format: _sync
    @just _step {{ recipe_name() }} uv run --no-sync ruff format --check

_python-import-linter: _sync
    @just _step {{ recipe_name() }} uv run --no-sync lint-imports

_python-no-suppressions:
    @just _step {{ recipe_name() }} sh -c {{ quote("git grep --untracked -n -E '" + suppression_comment + "' -- '*.py'; [ $? -eq 1 ]") }}

_python-coverage: _sync css
    @just _step {{ recipe_name() }} sh -c 'uv run --no-sync coverage run -m pytest -q --no-header && uv run --no-sync coverage report'

# Find known vulnerabilities in the dependencies. Needs the network
_python-uv-audit:
    @just _step {{ recipe_name() }} uv audit --locked
