# Check the Ansible files
[parallel]
ansible: ansible-yamllint ansible-lint

[private]
ansible-yamllint: sync
    @just step {{ recipe_name() }} uv run --no-sync yamllint --strict deploy

# It also checks the syntax, as ansible-playbook --syntax-check does. Ansible starts a library that warns about its
# own old code
[private]
ansible-lint: sync
    @just step {{ recipe_name() }} env PYTHONWARNINGS=ignore uv run --no-sync ansible-lint --offline --profile production deploy
