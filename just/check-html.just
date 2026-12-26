import '_config.just'

# Text from a bank must stay escaped, and scripts and styles must stay in files
unsafe_template := '\|\s*safe\b|autoescape|<script(?![^>]*\ssrc=)|<style|\s(on[a-z]+|hx-on[^=\s]*|style)=|\bjs:|djlint:\s*off'

# Check the HTML templates
[arg('verbose', long, value='true')]
[parallel]
html verbose='false': (html-djlint-lint verbose) (html-djlint-format verbose) (html-no-unsafe verbose)

[arg('verbose', long, value='true')]
[private]
html-djlint-lint verbose='false': (sync verbose)
    @just step {{ verbose }} {{ recipe_name() }} uv run --no-sync djlint --lint {{ web_dir }}/templates

[arg('verbose', long, value='true')]
[private]
html-djlint-format verbose='false': (sync verbose)
    @just step {{ verbose }} {{ recipe_name() }} uv run --no-sync djlint --check {{ web_dir }}/templates

[arg('verbose', long, value='true')]
[private]
html-no-unsafe verbose='false':
    @just step {{ verbose }} {{ recipe_name() }} sh -c {{ quote("git grep --untracked -n -i -P '" + unsafe_template + "' -- '*.html'; [ $? -eq 1 ]") }}
