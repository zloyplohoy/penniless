# Text from a bank must stay escaped, and scripts and styles must stay in files
unsafe_template := '\|\s*safe\b|autoescape|<script(?![^>]*\ssrc=)|<style|\s(on[a-z]+|hx-on[^=\s]*|style)=|\bjs:|djlint:\s*off'

# Check the style and the safety of the web templates
[parallel]
html: _html-djlint-lint _html-djlint-format _html-no-unsafe

_html-djlint-lint: _sync
    @just _step html-djlint-lint uv run --no-sync djlint --lint {{ web }}/templates

_html-djlint-format: _sync
    @just _step html-djlint-format uv run --no-sync djlint --check {{ web }}/templates

_html-no-unsafe:
    @just _step html-no-unsafe sh -c {{ quote("git grep --untracked -n -i -P '" + unsafe_template + "' -- '*.html'; [ $? -eq 1 ]") }}
