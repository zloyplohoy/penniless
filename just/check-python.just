import '_web.just'

lint_suppression := 'noqa'
format_suppression := '(fmt|isort): *(off|on|skip)'
type_check_suppression := '(type|ty|pyright|mypy): *ignore'
pylint_suppression := 'pylint: *disable'
coverage_suppression := 'pragma: *no *(cover|branch)'
suppression_comment := '#.*(' + lint_suppression + '|' + format_suppression + '|' + type_check_suppression + '|' + pylint_suppression + '|' + coverage_suppression + ')'

# Check the Python code
[arg('verbose', long, value='true')]
[parallel]
python verbose='false': (_python-uv-check verbose) (_python-ruff-check verbose) (_python-ruff-format verbose) (_python-import-linter verbose) (_python-no-suppressions verbose) (_python-coverage verbose) (_python-uv-audit verbose)

_python-uv-check verbose='false': (_sync verbose)
    @just _step {{ verbose }} {{ recipe_name() }} uv check --no-sync

_python-ruff-check verbose='false': (_sync verbose)
    @just _step {{ verbose }} {{ recipe_name() }} uv run --no-sync ruff check

_python-ruff-format verbose='false': (_sync verbose)
    @just _step {{ verbose }} {{ recipe_name() }} uv run --no-sync ruff format --check

_python-import-linter verbose='false': (_sync verbose)
    @just _step {{ verbose }} {{ recipe_name() }} uv run --no-sync lint-imports

_python-no-suppressions verbose='false':
    @just _step {{ verbose }} {{ recipe_name() }} sh -c {{ quote("git grep --untracked -n -E '" + suppression_comment + "' -- '*.py'; [ $? -eq 1 ]") }}

_python-coverage verbose='false': (_sync verbose) (css verbose)
    @just _step {{ verbose }} {{ recipe_name() }} sh -c 'uv run --no-sync coverage run -m pytest -q --no-header && uv run --no-sync coverage report'

# Find known vulnerabilities in the dependencies. Needs the network
_python-uv-audit verbose='false':
    @just _step {{ verbose }} {{ recipe_name() }} uv audit --locked
