# Give the arguments of a recipe as "$@", so that an argument can have spaces
set positional-arguments

# Load .env for all recipes, also for those in modules
set dotenv-load

[private]
default:
    @just --list --unsorted

alias p := penniless

# Manage the app on the Raspberry Pi
mod remote 'just/remote.just'

# Run the quality checks
mod check 'just/check.just'

import 'just/_config.just'
import 'just/_web.just'

# Run the command line
[no-exit-message]
penniless *args:
    @uv run penniless "$@"

# Start the web app
dev: css
    uv run uvicorn --factory penniless.main:web_app --host 127.0.0.1 --reload --reload-dir src

# Start the web app with sample data
sample *args: css
    uv run python tests/sample_data.py
    uv run uvicorn --factory sample_data:sample_app --app-dir tests --host 127.0.0.1 --reload --reload-dir src "$@"

# Format the code
format:
    uv run ruff format
    @# djlint exits with 1 when it changes a file, so check the result
    uv run djlint --reformat --quiet {{ web_dir }}/templates || uv run djlint --check --quiet {{ web_dir }}/templates
    for file in justfile just/*.just; do just --fmt --quiet --justfile "$file" || exit 1; done

# Build the package
build: css
    uv build

[no-exit-message]
[private]
[script('sh')]
step name +command:
    name=$1
    shift
    if output=$("$@" 2>&1); then code=0 status=OK color='{{ GREEN }}'; else code=1 status=FAIL color='{{ RED }}'; fi
    if [ -t 1 ]; then status="$color$status{{ NORMAL }}"; fi
    report="$status $name"
    if [ $code -ne 0 ] && [ -n "$output" ]; then report="$report
    $output"; fi
    cat <<END
    $report
    END
    exit $code
