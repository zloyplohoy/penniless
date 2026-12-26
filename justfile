# Give the arguments of a recipe as "$@", so that an argument can have spaces
set positional-arguments

# Load .env for all recipes, also for those in modules
set dotenv-load

_default:
    @just --list --unsorted

alias p := penniless

# Install the app on a Raspberry Pi and use it there
mod remote 'just/remote.just'

# Run everything that must pass before a change is complete, or one part: just check python
[group('quality')]
mod check 'just/check.just'

import 'just/_module.just'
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
    uv run djlint --reformat --quiet {{ web }}/templates || uv run djlint --check --quiet {{ web }}/templates
    for file in justfile just/*.just; do just --fmt --quiet --justfile "$file" || exit 1; done

# Build the package in dist/, with the stylesheet that git ignores
[group('release')]
build: css
    uv build

# Run one step of a check. Steps run at the same time, so show the output in one piece, and only after a failure
[no-exit-message]
_step name +command:
    @shift; if output=$("$@" 2>&1); then just _ok {{ quote(name) }}; else [ -t 1 ] && fail={{ quote(RED + 'FAIL' + NORMAL) }} || fail=FAIL; printf '%s %s\n%s\n' "$fail" {{ quote(name) }} "$output"; exit 1; fi
