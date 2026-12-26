# Check the Git settings
git: _git-data-ignored

_git-data-ignored:
    @just _step {{ recipe_name() }} sh -c 'git check-ignore -q data/statement.csv || { echo "data/ must be in .gitignore: it holds real financial data"; exit 1; }'
