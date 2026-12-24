# Dailies

**What's done? What's left? What's blocked?**

Dailies is a local Python tracker for developers and coding agents. Group related issues into a feature, break the work into nested tasks, and follow progress from the first task through delivery.

## Install and explore

Dailies supports Python 3.11 or newer on macOS, Linux and Windows. Install the CLI in an isolated environment.

```sh
uv tool install dailies-tracker
dailies web --demo
```

You can also use `pipx install dailies-tracker` or install with `python -m pip install dailies-tracker` in a virtual environment. The installed command is `dailies`. The web demo uses an isolated sample workspace with 15 interactive chapters. Press **Ctrl+C** in the terminal to stop it. For the terminal dashboard run `dailies demo` and press **q** to quit.

On Windows, run `python -m pip install dailies-tracker` in a virtual environment and keep the window with `dailies web` open. [Windows setup and differences](https://github.com/troylar/dailies/blob/main/docs/start.md#use-dailies-on-windows).

## Track your first feature

```sh
dailies plan APP-42 "Invite a user" --project Portal
dailies add APP-42 "Write the invitation email"
dailies start APP-42 1
dailies watch APP-42
```

Use the task ID printed by `add`. When the work is complete, run `dailies done APP-42 1` and `dailies today APP-42` to see what changed.

Dailies tracks nested work, project milestones, timed workflow steps, PR review and delivery. Team profiles use YAML. Hooks can consume a versioned JSON Lines event stream, and Markdown and HTML reports can be written to a shared folder. Feature history stays in a local SQLite file.

## Team updates and local data

The dashboard includes team snapshots, nested features, revision-specific Preflight and read-only GitHub and Bitbucket Data Center PR refresh. Open **What’s new** or use `dailies changelog --latest`. Automatic PyPI checks are off until you turn them on. Start with `DAILIES_UPDATE_CHECK=1 dailies web` to enable daily checks. Run `dailies update` to check manually.

Run `dailies info` to locate the database without upgrading it. Before upgrading, stop older writers and [back up your tracker](https://github.com/troylar/dailies/blob/main/docs/recovery.md#before-an-upgrade). Update every client that opens the file. Versions 0.4 to 0.7 use schema 6. Each developer keeps a separate local database. Shared reports and signed policy files can travel through a synced folder.

[Source and handbook](https://github.com/troylar/dailies) · [MIT license](https://github.com/troylar/dailies/blob/main/LICENSE)

Copyright © 2026 Calvinware, LLC
