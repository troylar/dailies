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

## Check coverage

Use Python 3.13 for the coverage job. The application and ordinary unit tests still support Python 3.9. The optional test dependency stays out of the runtime install.

```sh
python -m pip install '.[test]'
python -m coverage erase
python -B -m coverage run -m unittest -v
python -m coverage report --fail-under=100
python -m coverage html
```

Open `htmlcov/index.html` for individual lines and missing branches. The report includes all modules in `dailies/` and Python subprocesses launched by the tests. Examples, tests and documentation tooling are outside that package. CI checks the combined statement and branch result on Ubuntu with Python 3.13. A covered line still needs an assertion about observable behavior.

Use a disposable Store for each test. Supply a clock to `Store` or pass `now` for individual events. Exercise navigation with `display.navigate` and `milestone_view.navigate`. For subprocess failures, supply `spawn` to `cli.timed` or `run` and `sleep` to `hooks.dispatch`. Keep the real terminal, SQLite and installed CLI tests as a second check.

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
