"""Bundle local search data so the guide can run from file URLs without a server."""

from pathlib import Path

from mkdocs.contrib.search.search_index import SearchIndex


def on_env(env, config, files):
    index = SearchIndex(indexing="full", prebuild_index=False)
    for file in files.documentation_pages():
        if file.page and file.page.content:
            index.add_entry_from_context(file.page)
    script = "window.guideIndex=" + index.generate_search_index() + ".docs;"
    Path(config.site_dir).mkdir(parents=True, exist_ok=True)
    (Path(config.site_dir) / "lookup.js").write_text(script, encoding="utf-8")
