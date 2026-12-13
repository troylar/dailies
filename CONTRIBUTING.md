# Contributing to Dailies

Dailies tracks local work for people and coding agents. Keep the default path usable offline with a terminal and a local SQLite file.

## Run the project

Use Python 3.9 or later on macOS or Linux. Run the following commands from the repository root.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e . ruff
python -m dailies demo
python -B -m unittest -v
ruff check .
ruff format --check .
```

The demo uses memory and the tests use disposable data. When experimenting with writes, set `DAILIES_DB` to a temporary path so the command uses a separate database.

## Where changes belong

- `dailies/tracker.py` handles transitions and time accounting. Test both live updates and replay of stored histories.
- `dailies/storage.py` handles transactions and rebuildable summaries. Test upgrades against older data and run `python -B check_scale.py` for storage or dashboard performance changes.
- `dailies/policy.py` validates team settings and evaluates evidence. Keep existing plans reproducible when configuration changes.
- `dailies/reports.py` supplies shared data for the terminal, JSON and published reports.
- `dailies/hooks.py` streams committed events. Use the [hook example](examples/summary.py) to try an external integration. Consumers should handle repeated deliveries.

## Submit a change

Describe the workflow that motivated the change, include a reproducible example and list the checks you ran. Add a regression test for a bug fix. Document new commands, configuration keys and changes to output formats. Use fictional data in examples, screenshots and issue reports. Leave local databases, personal reports and credentials out of contributions.

## Update documentation

Follow the [documentation checks](docs/maintainers.md) for dashboard, demo, CLI and report changes. Update screenshots using the built-in fixture. Include relevant documentation in the same pull request as the behavior it describes.
