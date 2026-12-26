# Give the arguments of a recipe as "$@", so that an argument can have spaces
set positional-arguments

# Load .env for all recipes, also for those in modules
set dotenv-load

[private]
default:
    @just --list --unsorted

alias p := penniless

# Install the app on a Raspberry Pi and use it there
mod remote 'just/remote.just'

# Run all checks or one part. --verbose shows the output
[group('quality')]
mod check 'just/check.just'

import 'just/_config.just'
import 'just/_web.just'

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

# Format the code, the templates and the just files
[group('dev')]
format:
    uv run ruff format
    @# djlint exits with 1 when it changes a file, so check the result
    uv run djlint --reformat --quiet {{ web_dir }}/templates || uv run djlint --check --quiet {{ web_dir }}/templates
    for file in justfile just/*.just; do just --fmt --quiet --justfile "$file" || exit 1; done

# Build the package in dist/, with the stylesheet that git ignores
[group('release')]
build: css
    uv build

# Run one step of a check, and show its status, or also its output. Steps run at the same time, and cat writes the
# report in one piece, but printf writes each line separately
[no-exit-message]
[private]
[script('sh')]
step verbose name +command:
    verbose=$1 name=$2
    shift 2
    if output=$("$@" 2>&1); then code=0 status=OK color='{{ GREEN }}'; else code=1 status=FAIL color='{{ RED }}'; fi
    if [ -t 1 ]; then status="$color$status{{ NORMAL }}"; fi
    report="$status $name"
    if [ "$verbose" = true ] && [ -n "$output" ]; then report="$report
    $output"; fi
    cat <<END
    $report
    END
    exit $code
