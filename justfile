# Give the arguments of a recipe as "$@", so that an argument can have spaces
set positional-arguments

# Load .env for all recipes, also for those in modules
set dotenv-load

web := 'src/penniless/adapters/driving/web'

lint_suppression := 'noqa'
format_suppression := '(fmt|isort): *(off|on|skip)'
type_check_suppression := '(type|ty|pyright|mypy): *ignore'
pylint_suppression := 'pylint: *disable'
coverage_suppression := 'pragma: *no *(cover|branch)'
suppression_comment := '#.*(' + lint_suppression + '|' + format_suppression + '|' + type_check_suppression + '|' + pylint_suppression + '|' + coverage_suppression + ')'

# Text from a bank must stay escaped, and scripts and styles must stay in files
unsafe_template := '\|\s*safe\b|autoescape|<script(?![^>]*\ssrc=)|<style|\s(on[a-z]+|hx-on[^=\s]*|style)=|\bjs:|djlint:\s*off'

_default:
    @just --list --unsorted

alias p := penniless

# Install the app on a Raspberry Pi and use it there
mod remote 'just/remote.just'

# Run the command line. A relative path starts at the project root
[group('app')]
[no-exit-message]
penniless *args:
    @uv run penniless "$@"

# Start the web app on this computer, and start it again when the code changes
[group('app')]
dev: css
    uv run uvicorn --factory penniless.main:web_app --host 127.0.0.1 --reload --reload-dir src

# Make the sample database again, and start the web app on it. Real data stays as it is
[group('app')]
sample *args: css
    uv run python tests/sample_data.py
    uv run uvicorn --factory sample_data:sample_app --app-dir tests --host 127.0.0.1 --reload --reload-dir src "$@"

# Run everything that must pass before a change is complete
[group('quality')]
check: lint coverage

# Check the types, the style, the templates, the import rules and the just files
[group('quality')]
lint: no-suppressions data-is-ignored safe-templates
    uv check
    uv run ruff check
    uv run ruff format --check
    uv run djlint --lint {{ web }}/templates
    uv run djlint --check {{ web }}/templates
    uv run lint-imports
    for file in justfile just/*.just; do just --fmt --check --justfile "$file" || exit 1; done
    uv run --group deploy ansible-playbook --syntax-check --inventory localhost, deploy/*.yml

# Run the tests without coverage. Arguments go to pytest, such as -k merchant
[group('quality')]
test *args: css
    uv run pytest "$@"

# Run all tests, and fail if the branch coverage is less than 100%
[group('quality')]
coverage: css
    uv run coverage run -m pytest
    uv run coverage report

# Format the code, the templates and the just files
[group('quality')]
format:
    uv run ruff format
    @# djlint exits with 1 when it changes a file, so check the result
    uv run djlint --reformat --quiet {{ web }}/templates || uv run djlint --check --quiet {{ web }}/templates
    for file in justfile just/*.just; do just --fmt --quiet --justfile "$file" || exit 1; done

# Find known vulnerabilities in the dependencies. Needs the network
[group('release')]
audit:
    uv audit

# Build the package in dist/, with the stylesheet that git ignores
[group('release')]
build: css
    uv build

# Make the stylesheet of the web pages from the classes in the templates
[private]
css:
    uv run tailwindcss --input {{ web }}/app.css --output {{ web }}/static/app.css --minify

[private]
no-suppressions:
    @! git grep --untracked -n -E '{{ suppression_comment }}' -- '*.py'

[private]
safe-templates:
    @! git grep --untracked -n -i -P '{{ unsafe_template }}' -- '*.html'

[private]
data-is-ignored:
    @git check-ignore -q data/statement.csv || (echo "data/ must be in .gitignore: it holds real financial data" && exit 1)
