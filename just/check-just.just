# Check the format of the just files
just: _just-fmt

_just-fmt:
    @just _step just-fmt sh -c 'status=0; for file in justfile just/*.just; do just --fmt --check --justfile "$file" || status=1; done; exit $status'
