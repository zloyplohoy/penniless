# Check the Ansible files
[parallel]
ansible: ansible-yamllint ansible-lint

[private]
ansible-yamllint: sync
    @just step {{ recipe_name() }} uv run --no-sync yamllint --strict deploy

[private]
ansible-lint: sync
    @just step {{ recipe_name() }} uv run --no-sync ansible-lint --offline --profile production deploy
