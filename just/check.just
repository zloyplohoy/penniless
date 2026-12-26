set working-directory := '..'

import '_web.just'
import 'check-python.just'
import 'check-templates.just'
import 'check-ansible.just'
import 'check-just.just'
import 'check-git.just'

_default:
    @just --list check --unsorted

# Run everything that must pass before a change is complete
[parallel]
all: python templates ansible just git

# Install all tools once, before the parallel steps, so that no step changes the environment of another
_sync:
    @uv sync --quiet --locked --all-groups
