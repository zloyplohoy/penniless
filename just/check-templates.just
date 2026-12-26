# Text from a bank must stay escaped, and scripts and styles must stay in files
unsafe_template := '\|\s*safe\b|autoescape|<script(?![^>]*\ssrc=)|<style|\s(on[a-z]+|hx-on[^=\s]*|style)=|\bjs:|djlint:\s*off'

# Check the style and the safety of the web templates
[parallel]
templates: _templates-djlint-lint _templates-djlint-format _templates-no-unsafe

_templates-djlint-lint: _sync
    @just _step templates-djlint-lint uv run --no-sync djlint --lint {{ web }}/templates

_templates-djlint-format: _sync
    @just _step templates-djlint-format uv run --no-sync djlint --check {{ web }}/templates

_templates-no-unsafe:
    @just _step templates-no-unsafe sh -c {{ quote("git grep --untracked -n -i -P '" + unsafe_template + "' -- '*.html'; [ $? -eq 1 ]") }}
