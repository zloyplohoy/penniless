set default-list

# A failed step already prints its name and its output
set no-exit-message
set working-directory := '..'

import 'check-ansible.just'
import 'check-git.just'
import 'check-html.just'
import 'check-just.just'
import 'check-python.just'

# Run all checks
[parallel]
all: ansible git html just python

# Install all tools once, before the parallel steps, so that no step changes the environment of another
[private]
sync:
    @just step {{ recipe_name() }} uv sync --quiet --locked --all-groups
