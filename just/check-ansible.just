# Check the Ansible files
[arg('verbose', long, value='true')]
[parallel]
ansible verbose='false': (ansible-yamllint verbose) (ansible-lint verbose)

[arg('verbose', long, value='true')]
[private]
ansible-yamllint verbose='false': (sync verbose)
    @just step {{ verbose }} {{ recipe_name() }} uv run --no-sync yamllint --strict deploy

# It also checks the syntax, as ansible-playbook --syntax-check does. Ansible starts a library that warns about its
# own old code
[arg('verbose', long, value='true')]
[private]
ansible-lint verbose='false': (sync verbose)
    @just step {{ verbose }} {{ recipe_name() }} env PYTHONWARNINGS=ignore uv run --no-sync ansible-lint --offline --profile production deploy
