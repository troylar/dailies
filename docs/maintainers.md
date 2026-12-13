# Keep this guide current

Run the documentation checks from the repository root whenever commands, demo data, terminal layouts or report templates change.

## Read locally

Use a separate Python 3.13 environment for the documentation tools.

```sh
python3.13 -m venv .venv-docs
source .venv-docs/bin/activate
python -m pip install . -r docs-requirements.txt
python -m tools.reference --check
python -m tools.screens
python -m tools.walkthroughs
mkdocs build --strict
```

Open `site/index.html` in a browser or use `mkdocs serve` for live previews. The generated site is disposable. Edit Markdown in `docs/` and keep screenshots in `docs/images/`. Register each page in `mkdocs.yml`.

## Refresh terminal and browser captures

```sh
python -m pip install playwright==1.57.0
python -m playwright install chromium
python -m tools.screens --refresh
python -m tools.screens
```

The capture script uses the built-in demo, a fixed UTC clock, an in-memory store and the dashboard’s own ANSI output. Chromium renders the terminal cells and the default HTML report. Review all eleven images for clipping and readability. Commit the changed images and `tools/screens.json` together.

The normal check compares both the rendered source and the image bytes with the manifest. It needs no browser. A new dashboard layout, different demo text or a changed report invalidates the matching snapshot. Visual review still matters for font rendering and layout.

## Update the reference and examples

Run `python -m tools.reference` after changing the parser. Review the resulting `docs/commands.md`. Mark a runnable shell block with `<!-- walkthrough -->` immediately before its fence to exercise it in CI. The walkthrough runner executes trusted repository examples in temporary working directories. It checks selected outcomes as well as exit codes. Keep network calls and real work data out of these examples.

Review the [dashboard tour](tour.md) and [first feature](start.md) and the six shortcut labels and captions in `docs/guide.js` when editing the demo. A changed percentage or task name can affect the surrounding explanation even if a screenshot has been refreshed.
