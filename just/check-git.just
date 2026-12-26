# Check the Git settings
[arg('verbose', long, value='true')]
git verbose='false': (git-data-ignored verbose)

[arg('verbose', long, value='true')]
[private]
git-data-ignored verbose='false':
    @just step {{ verbose }} {{ recipe_name() }} sh -c 'git check-ignore -q data/statement.csv || { echo "data/ must be in .gitignore: it holds real financial data"; exit 1; }'
