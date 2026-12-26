web := 'src/penniless/adapters/driving/web'

# Make the stylesheet of the web pages from the classes in the templates
[private]
css:
    @just _step css uv run tailwindcss --input {{ web }}/app.css --output {{ web }}/static/app.css --minify
