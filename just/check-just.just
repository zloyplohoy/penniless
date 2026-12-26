# Check the just files
[arg('verbose', long, value='true')]
just verbose='false': (_just-fmt verbose)

_just-fmt verbose='false':
    @just _step {{ verbose }} {{ recipe_name() }} sh -c 'status=0; for file in justfile just/*.just; do just --fmt --check --justfile "$file" || status=1; done; exit $status'
