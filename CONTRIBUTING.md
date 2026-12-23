# Contributing to Dailies

Read the [shared build and review standards](AGENTS.md) before starting. They apply to human and assistant contributions alike.

Dailies tracks local work for people and coding agents. Keep the default path usable offline with a terminal and a local SQLite file.

## Link every commit to an issue

Search [Dailies issues](https://github.com/troylar/dailies/issues) before working. Open one for each new bug, feature or maintenance task. Record the expected outcome and how to verify it. Reuse the existing issue for work on the same change. Keep private logs and customer data out of the public tracker.

Include `Refs #7` or `Refs troylar/dailies#7` in the subject or body of **each** commit, replacing 7 with the actual issue. Include the reference on merge, squash, fixup and revert commits too. Use `Refs #7, #12 and #13` for a list. Closing keywords such as `Fixes #7` and fully qualified `troylar/dailies#7` also count. Unrelated numbers in prose and PR numbers alone do not count. Keep the issue open until its acceptance criteria are met.

With GitHub CLI available, check a message file using `python3 -m tools.issues --message path/to/message`. Check a branch with `python3 -m tools.issues --base "$(git rev-parse origin/main)" --head "$(git rev-parse HEAD)"` after updating the base. Offline developers can write a known issue number and validate later.

The Commit references workflow checks pushed branches and PR commit ranges using read-only GitHub access. Commits already on origin/main are never checked on a branch or PR. A new branch, or a force push whose previous tip is missing or no longer an ancestor, is compared with origin/main. A PR or merge queue run passes `--pull-request`, so its target stays excluded even after the target and the branch diverge. A push to main still checks its new commits: the workflow passes `--main-push` for it, while the same base and head pair on a topic push checks nothing that main already holds. Without a local `origin/main`, an explicit ancestor base still bounds the range; otherwise the check asks you to fetch it. The historical commits on PR #3 are mapped to [issue #10](https://github.com/troylar/dailies/issues/10). The original release and merged work in PRs #1 and #2 are indexed in [issue #11](https://github.com/troylar/dailies/issues/11). See `tools/issues.py` for the immutable commit IDs. The workflow reports failures after a push. Maintainers can make the issues job a required check in repository rules and include issue references in the final merge message.

## CI and releases

See [Release Dailies](docs/releases.md) for the required checks, version policy, annotated tags, trusted publisher setup and recovery steps. Only the tag workflow can publish. Keep the distribution, runtime and changelog versions in sync. A checkpoint changes them, never a feature PR.

The Ubuntu 24.04 native tests use `tools/ci-keyring.sh` to install a missing GNOME keyring daemon from the runner's Ubuntu sources only. If that file is missing or an Ubuntu update fails, the job stops. Run `bash tests/ci-keyring.sh` to check setup and failure handling locally without installing packages.

## Run the project

Use Python 3.11 or later on macOS or Linux. Run the following commands from the repository root.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[photos]' ruff -r docs-requirements.txt
python -m dailies demo
python -B -m unittest discover -s tests -t . -v
ruff check .
ruff format --check .
```

`docs-requirements.txt` supplies the handbook's Markdown renderer, which the change fragment check and its tests use to find link sections. The `photos` extra supplies Pillow, which the screenshot guard and its tests use to decode PNGs. The demo uses memory and the tests in `tests/` use disposable data. When experimenting with writes, set `DAILIES_DB` to a temporary path so the command uses a separate database.

## Exercise assistant integrations

With the installed CLI and Node.js 22 or later on PATH, run `python -m tools.assistant_walkthrough`. Five local stand-ins exercise the launcher and generated callbacks, including both OpenCode plugin interfaces. This offline check uses temporary profiles and needs no model account. Verify actual client discovery separately.

## Check coverage

Use Python 3.13 for the coverage job. The optional test dependency stays out of the runtime install.

```sh
python -m pip install '.[test]'
python -m coverage erase
python -B -m coverage run -m unittest discover -s tests -t . -v
python -m coverage report --fail-under=100
python -m coverage report --fail-under=100 tools/checkpoint.py tools/issues.py tools/release.py tools/soak.py tools/updates.py tools/verify_publication.py
python -m coverage html
```

Open `htmlcov/index.html` to inspect missing lines and branches. The first report covers the entire `dailies/` package and the six tools listed in `source_pkgs` in `pyproject.toml`. Coverage follows Python subprocesses launched by the tests. The second report names the files explicitly so a tool that was never imported still fails the check. Ubuntu CI requires both reports to reach 100% statements and branches on Python 3.13.

These six tools check change fragments and checkpoints, commit references, release artifacts, recovery, changelog rendering and public file digests. The tests use a temporary database and simulated registry responses. Exercising the clock checks in a test does not qualify a real 72-hour run. Other tooling, tests, examples and browser code are outside these two reports.

Use a disposable Store for each test. Supply a clock to `Store` or pass `now` for individual events. Exercise navigation with `display.navigate` and `milestone_view.navigate`. For subprocess failures, supply `spawn` to `cli.timed` or `run` and `sleep` to `hooks.dispatch`. Keep the real terminal, SQLite and installed CLI tests as a second check.

## Where changes belong

- `dailies/tracker.py` handles transitions and time accounting. Test both live updates and replay of stored histories.
- `dailies/storage.py` handles transactions and rebuildable summaries. Test upgrades against older data and run `python -B check_scale.py` for storage or dashboard performance changes.
- `dailies/projects.py` handles project records, linked repositories and permanent IDs. Its tables are created on the first write.
- `dailies/policy.py` validates team settings and evaluates evidence. Keep existing plans reproducible when configuration changes.
- `dailies/rollouts.py` handles signed project updates and impact previews. `dailies/policy_cli.py` exposes administration commands. `dailies/recovery.py` snapshots local data and restores to an unused destination.
- `tests/test_rollouts.py` exercises disconnected clients, rollback, holds, key and baseline checks, recovery and concurrent writes. Run `python -B -m unittest -v tests.test_rollouts` for a focused check. Use temporary keys, synthetic evidence and disposable files.
- `dailies/reports.py` supplies shared data for the terminal, JSON and published reports.
- `dailies/mcp.py` lets an assistant use the same functions as the command line. `dailies/issue_report.py` describes one issue for both. Keep rules and calculations out of the MCP tools. Every setting in `dailies/settings.py` must work through them.
- `dailies/sync.py` holds the team sync commands. `dailies/sync_format.py` defines and checks the shared files, `dailies/sync_publish.py` writes them and `dailies/sync_receive.py` builds read-only copies of teammates' work. `dailies/sync_background.py` starts and stops the background process. Treat everything in the shared folder as untrusted. Run `python -m tools.sync_scale` for performance changes.
- `dailies/server/` holds the shared server. `roles.py` alone decides what a role may do, and `access.py` checks and records every request. `store.py` is the storage contract. `settings.py` defines every setting once, and `docs/server-settings.md` comes from it. `web.py` holds requests and no rules. `sqlite_projects.py` is the only way to a project's work: add new requests there, name the action they need and list them in `tests/test_server_projects.py`. Only these two `sqlite_` modules may contain SQL, and another access database must pass `StoreContract` in `tests/test_server_store.py`. Run `python -m tools.server_scale` for performance changes.
- `dailies/hooks.py` streams committed events. Use the [hook example](examples/summary.py) to try an external integration. Consumers should handle repeated deliveries.

## Add a change fragment

Every pull request adds exactly one small file under `changes/` and leaves the generated release files alone. Copy `changes/TEMPLATE.toml` to `changes/<issue>.toml`. Say what the person using Dailies can now do, with a label, a command and a link to the guide section. A new label's link must point to a page under `docs/` and a heading on it, which your pull request may add. The fragment must cover every issue your commits cite, through a change, `fixes` or an internal fragment's `issues`. Use `internal = true` with a reason for CI, process and test-only work. The [fragment guide](changes/README.md) lists every key.

Do not change these in a feature pull request:

- Version strings in `pyproject.toml`, `dailies/__init__.py`, `SKILL.md` and `dailies/SKILL.md`, and the packaged plugin `dailies/opencode.ts`.
- The digest maps in `dailies/assistants.py` and `dailies/integrations.py`.
- `RELEASES` in `dailies/changelog.py`, the link table in `tools/updates.py`, `CHANGELOG.md`, `docs/changelog.md` and `dailies/static/releases.json`.
- `docs/commands.md`, the guide build marker in `docs/features.md`, `tools/screens.json` and `docs/images/*.png`.

You may edit the prose of `SKILL.md`, the plugin source in the root `opencode.ts` and any code, tests and prose docs. The checkpoint copies both into the package. Until the next checkpoint, `python -m tools.reference --check` and `python -m tools.screens` report stale generated files as pending and still fail on generation errors. Attach screenshots of UI changes to the pull request.

Check the rule locally with `python -m tools.checkpoint check-pr --base "$(git rev-parse origin/main)" --head "$(git rev-parse HEAD)"`. Exit code 0 passes, 1 is a rule violation and 2 is a usage or git error. The check decodes changed screenshots with Pillow (`python -m pip install Pillow`), and CI installs it. CI runs the same check on each pull request. Maintainers create the release with `python -m tools.checkpoint apply`, described in [Release Dailies](docs/releases.md#checkpoint-pending-changes).

## Submit a change

Describe the workflow that motivated the change, include a reproducible example and list the checks you ran. Add a regression test for a bug fix. Document new commands, configuration keys and changes to output formats. Use fictional data in examples, screenshots and issue reports. Leave local databases, personal reports and credentials out of contributions.

## Update documentation

Follow the [documentation checks](docs/maintainers.md) for dashboard, demo, CLI and report changes. Update screenshots using the built-in fixture. Include relevant documentation in the same pull request as the behavior it describes.
