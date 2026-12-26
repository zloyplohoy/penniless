import '_config.just'

[private]
css:
    @just step {{ recipe_name() }} uv run tailwindcss --input {{ web_dir }}/app.css --output {{ web_dir }}/static/app.css --minify
