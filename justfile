# Give the arguments of a recipe as "$@", so that an argument can have spaces
set positional-arguments

# Load .env for all recipes, also for those in modules
set dotenv-load

[private]
default:
    @just --list --unsorted

alias p := cli

# Manage the app on the Raspberry Pi
mod remote 'just/remote.just'

# Run the quality checks
mod check 'just/check.just'

import 'just/_web.just'

# Run the command line
[no-exit-message]
cli *args:
    @uv run penniless "$@"

# Start the web app
server: css
    uv run penniless server --reload

# Start the web app with sample data
sample-server: css
    uv run python tests/sample_data.py
    PENNILESS_DATABASE=sandbox/sample.sqlite uv run penniless server --reload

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
