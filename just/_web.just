import '_config.just'

# Make the stylesheet of the web pages from the classes in the templates
[private]
css verbose='true':
    @just _step {{ verbose }} {{ recipe_name() }} uv run tailwindcss --input {{ web_dir }}/app.css --output {{ web_dir }}/static/app.css --minify
