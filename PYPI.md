# Dailies

**What's done? What's left? What's blocked?**

Dailies is a local Python tracker for developers and coding agents. Group related issues into a feature, break the work into nested tasks, and follow progress from the first task through delivery.

## Install and explore

Dailies supports Python 3.9 or newer on macOS and Linux. Install the CLI in an isolated environment.

```sh
uv tool install dailies-tracker
dailies demo
```

You can also use `pipx install dailies-tracker` or install with `python -m pip install dailies-tracker` in a virtual environment. The installed command is `dailies`. The demo uses sample data in memory. Press **q** to leave it.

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

Use `dailies --version` to identify your installation. The 0.3 development preview adds signed project policies and recovery commands. Version 0.2.0 supports optional profiles. The preview's `policy`, `backup` and `restore` commands require that newer build.

Run `dailies info` to locate the database without upgrading it. Before switching to the preview, stop older writers, use the preview's `dailies backup before.db` with an unused destination and update every client that opens the file. The preview upgrades it to schema 5 on the first ordinary open. Each developer keeps a separate local database. Shared reports and signed policy files can travel through a synced folder.

[Source and handbook](https://github.com/troylar/dailies) · [MIT license](https://github.com/troylar/dailies/blob/main/LICENSE)
