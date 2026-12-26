# Check the playbooks that install the app on the Pi
[parallel]
ansible: _ansible-yamllint _ansible-lint

_ansible-yamllint: _sync
    @just _step ansible-yamllint uv run --no-sync yamllint --strict deploy

# It also checks the syntax, as ansible-playbook --syntax-check does. Ansible starts a library that warns about its
# own old code
_ansible-lint: _sync
    @just _step ansible-lint env PYTHONWARNINGS=ignore uv run --no-sync ansible-lint --offline --profile production deploy
