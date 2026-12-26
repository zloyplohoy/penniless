# Check that git ignores the real financial data
git: _git-data-ignored

_git-data-ignored:
    @just _step git-data-ignored sh -c 'git check-ignore -q data/statement.csv || { echo "data/ must be in .gitignore: it holds real financial data"; exit 1; }'
