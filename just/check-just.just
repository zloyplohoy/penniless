# Check the just files
[arg('verbose', long, value='true')]
just verbose='false': (just-fmt verbose)

[arg('verbose', long, value='true')]
[private]
just-fmt verbose='false':
    @just step {{ verbose }} {{ recipe_name() }} sh -c 'status=0; for file in justfile just/*.just; do just --fmt --check --justfile "$file" || status=1; done; exit $status'
