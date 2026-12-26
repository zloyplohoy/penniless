# Check the Git settings
git: git-data-ignored

[private]
git-data-ignored:
    @just step {{ recipe_name() }} sh -c 'git check-ignore -q data/statement.csv || { echo "data/ must be in .gitignore: it holds real financial data"; exit 1; }'
