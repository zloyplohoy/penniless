set default-list

# A failed step already prints its name
set no-exit-message
set working-directory := '..'

import 'check-ansible.just'
import 'check-git.just'
import 'check-html.just'
import 'check-just.just'
import 'check-python.just'

# Run all checks
[arg('verbose', long, value='true')]
[parallel]
all verbose='false': (ansible verbose) (git verbose) (html verbose) (just verbose) (python verbose)

# Install all tools once, before the parallel steps, so that no step changes the environment of another
[arg('verbose', long, value='true')]
[private]
sync verbose='false':
    @just step {{ verbose }} {{ recipe_name() }} uv sync --quiet --locked --all-groups
