_default:
    @just --list --unsorted

# Run uv check, ruff and djlint (lint and format check) and the import rules
check: no-suppressions data-is-ignored safe-templates
    uv check
    uv run ruff check
    uv run ruff format --check
    uv run djlint --lint {{web}}/templates
    uv run djlint --check {{web}}/templates
    uv run lint-imports

# Make the stylesheet of the web pages from the classes in the templates
css:
    uv run tailwindcss --input {{web}}/app.css --output {{web}}/static/app.css --minify

# Start the web app on this computer, and start it again when the code changes
web: css
    uv run uvicorn --factory penniless.main:web_app --host 127.0.0.1 --reload --reload-dir src

# Build the package in dist/, with the stylesheet that git ignores
build: css
    uv build

# Run the tests with branch coverage
test: css
    uv run coverage run -m pytest

# Report the coverage of the last test run, and fail if it is less than 100%
coverage:
    uv run coverage report

# Find known vulnerabilities in the dependencies. Needs the network
audit:
    uv audit

web := 'src/penniless/adapters/driving/web'

lint_suppression := 'noqa'
format_suppression := '(fmt|isort): *(off|on|skip)'
type_check_suppression := '(type|ty|pyright|mypy): *ignore'
pylint_suppression := 'pylint: *disable'
coverage_suppression := 'pragma: *no *(cover|branch)'
suppression_comment := '#.*(' + lint_suppression + '|' + format_suppression + '|' + type_check_suppression + '|' + pylint_suppression + '|' + coverage_suppression + ')'

[private]
no-suppressions:
    ! git grep --untracked -n -E '{{suppression_comment}}' -- '*.py'

# Text from a bank must stay escaped, and scripts and styles must stay in files
unsafe_template := '\|\s*safe\b|autoescape|<script(?![^>]*\ssrc=)|<style|\s(on[a-z]+|hx-on[^=\s]*|style)=|\bjs:|djlint:\s*off'

[private]
safe-templates:
    ! git grep --untracked -n -i -P '{{unsafe_template}}' -- '*.html'

[private]
data-is-ignored:
    @git check-ignore -q data/statement.csv || (echo "data/ must be in .gitignore: it holds real financial data" && exit 1)
