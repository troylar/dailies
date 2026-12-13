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

Upgrading from an earlier source installation? Run `dailies info` to find the database without upgrading it. Back it up and update every client that opens it before using the new version.

[Source and handbook](https://github.com/troylar/dailies) · [MIT license](https://github.com/troylar/dailies/blob/main/LICENSE)
