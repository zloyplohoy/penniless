# Check the Ansible files
[arg('verbose', long, value='true')]
[parallel]
ansible verbose='false': (_ansible-yamllint verbose) (_ansible-lint verbose)

_ansible-yamllint verbose='false': (_sync verbose)
    @just _step {{ verbose }} {{ recipe_name() }} uv run --no-sync yamllint --strict deploy

# It also checks the syntax, as ansible-playbook --syntax-check does. Ansible starts a library that warns about its
# own old code
_ansible-lint verbose='false': (_sync verbose)
    @just _step {{ verbose }} {{ recipe_name() }} env PYTHONWARNINGS=ignore uv run --no-sync ansible-lint --offline --profile production deploy
