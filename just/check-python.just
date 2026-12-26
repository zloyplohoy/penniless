import '_web.just'

lint_suppression := 'noqa'
format_suppression := '(fmt|isort): *(off|on|skip)'
type_check_suppression := '(type|ty|pyright|mypy): *ignore'
pylint_suppression := 'pylint: *disable'
coverage_suppression := 'pragma: *no *(cover|branch)'
suppression_comment := '#.*(' + lint_suppression + '|' + format_suppression + '|' + type_check_suppression + '|' + pylint_suppression + '|' + coverage_suppression + ')'

# Check the Python code
[parallel]
python: python-uv-check python-ruff-check python-ruff-format python-import-linter python-no-suppressions python-coverage python-uv-audit

[private]
python-uv-check: sync
    @just step {{ recipe_name() }} uv check --no-sync

[private]
python-ruff-check: sync
    @just step {{ recipe_name() }} uv run --no-sync ruff check

[private]
python-ruff-format: sync
    @just step {{ recipe_name() }} uv run --no-sync ruff format --check

[private]
python-import-linter: sync
    @just step {{ recipe_name() }} uv run --no-sync lint-imports

[private]
python-no-suppressions:
    @just step {{ recipe_name() }} sh -c {{ quote("git grep --untracked -n -E '" + suppression_comment + "' -- '*.py'; [ $? -eq 1 ]") }}

[private]
python-coverage: sync css
    @just step {{ recipe_name() }} sh -c 'uv run --no-sync coverage run -m pytest -q --no-header && uv run --no-sync coverage report'

# Find known vulnerabilities in the dependencies. Needs the network
[private]
python-uv-audit:
    @just step {{ recipe_name() }} uv audit --locked
