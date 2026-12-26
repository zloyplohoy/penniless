import '_config.just'

# Text from a bank must stay escaped, and scripts and styles must stay in files
unsafe_template := '\|\s*safe\b|autoescape|<script(?![^>]*\ssrc=)|<style|\s(on[a-z]+|hx-on[^=\s]*|style)=|\bjs:|djlint:\s*off'

# Check the HTML templates
[parallel]
html: _html-djlint-lint _html-djlint-format _html-no-unsafe

_html-djlint-lint: _sync
    @just _step {{ recipe_name() }} uv run --no-sync djlint --lint {{ web_dir }}/templates

_html-djlint-format: _sync
    @just _step {{ recipe_name() }} uv run --no-sync djlint --check {{ web_dir }}/templates

_html-no-unsafe:
    @just _step {{ recipe_name() }} sh -c {{ quote("git grep --untracked -n -i -P '" + unsafe_template + "' -- '*.html'; [ $? -eq 1 ]") }}
