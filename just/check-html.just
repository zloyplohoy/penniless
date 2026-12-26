import '_config.just'

# Text from a bank must stay escaped, and scripts and styles must stay in files
unsafe_template := '\|\s*safe\b|autoescape|<script(?![^>]*\ssrc=)|<style|\s(on[a-z]+|hx-on[^=\s]*|style)=|\bjs:|djlint:\s*off'

# Check the HTML templates
[parallel]
html: html-djlint-lint html-djlint-format html-no-unsafe

[private]
html-djlint-lint: sync
    @just step {{ recipe_name() }} uv run --no-sync djlint --lint {{ web_dir }}/templates

[private]
html-djlint-format: sync
    @just step {{ recipe_name() }} uv run --no-sync djlint --check {{ web_dir }}/templates

[private]
html-no-unsafe:
    @just step {{ recipe_name() }} sh -c {{ quote("git grep --untracked -n -i -P '" + unsafe_template + "' -- '*.html'; [ $? -eq 1 ]") }}
