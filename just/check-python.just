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
python verbose='false': (python-uv-check verbose) (python-ruff-check verbose) (python-ruff-format verbose) (python-import-linter verbose) (python-no-suppressions verbose) (python-coverage verbose) (python-uv-audit verbose)

[arg('verbose', long, value='true')]
[private]
python-uv-check verbose='false': (sync verbose)
    @just step {{ verbose }} {{ recipe_name() }} uv check --no-sync

[arg('verbose', long, value='true')]
[private]
python-ruff-check verbose='false': (sync verbose)
    @just step {{ verbose }} {{ recipe_name() }} uv run --no-sync ruff check

[arg('verbose', long, value='true')]
[private]
python-ruff-format verbose='false': (sync verbose)
    @just step {{ verbose }} {{ recipe_name() }} uv run --no-sync ruff format --check

[arg('verbose', long, value='true')]
[private]
python-import-linter verbose='false': (sync verbose)
    @just step {{ verbose }} {{ recipe_name() }} uv run --no-sync lint-imports

[arg('verbose', long, value='true')]
[private]
python-no-suppressions verbose='false':
    @just step {{ verbose }} {{ recipe_name() }} sh -c {{ quote("git grep --untracked -n -E '" + suppression_comment + "' -- '*.py'; [ $? -eq 1 ]") }}

[arg('verbose', long, value='true')]
[private]
python-coverage verbose='false': (sync verbose) (css verbose)
    @just step {{ verbose }} {{ recipe_name() }} sh -c 'uv run --no-sync coverage run -m pytest -q --no-header && uv run --no-sync coverage report'

# Find known vulnerabilities in the dependencies. Needs the network
[arg('verbose', long, value='true')]
[private]
python-uv-audit verbose='false':
    @just step {{ verbose }} {{ recipe_name() }} uv audit --locked
