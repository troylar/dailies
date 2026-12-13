# What’s new in Dailies

Read the release notes offline with `dailies changelog`. Add `--json` for the same notes in a script. Neither command opens a database.

**Before trying the preview** · Check `dailies info` and [back up your database](docs/recovery.md#before-an-upgrade). The first command that opens an older store can upgrade it.

## 0.3.0.dev0 · Preview

**One issue, five coding assistants**

### Setup

Choose Claude Code, OpenCode, Codex, Kiro or GitHub Copilot. Review the files Dailies will add before you confirm.

`dailies init`

[Connect an assistant](docs/assistants.md) · [#5](https://github.com/troylar/dailies/issues/5)

### Sessions

Start an assistant on an existing issue. Hand off to another tool without losing the plan or the test results.

`dailies run APP-42 codex`

[Hand off an issue](docs/assistants.md#switch-assistants) · [#4](https://github.com/troylar/dailies/issues/4)

### History

See who changed a feature, which checks passed and what remains. Timer heartbeats stay in the full timeline.

`dailies changelog GH-52 --demo`

[Read a work history](docs/changelog.md#what-changed-on-one-issue) · [#6](https://github.com/troylar/dailies/issues/6)

### Team policy

Preview a signed change and roll back without losing earlier decisions. A new rollout needs fresh review evidence.

`dailies policy --help`

[Try a rollback](docs/policies.md) · [#9](https://github.com/troylar/dailies/issues/9)

### Upgrade

Back up existing data before opening it with schema 5. Older clients cannot open the upgraded file.

`dailies backup before.db`

[Practice recovery](docs/recovery.md) · [#9](https://github.com/troylar/dailies/issues/9)

## 0.2.0 · Released

**Follow a milestone across issues**

### Milestones

Review a YAML plan and see the tasks behind each outcome. Track open work even when it has no milestone.

`dailies milestones watch --demo`

[Plan a milestone](docs/milestones.md) · [#10](https://github.com/troylar/dailies/issues/10)

### Review

See unresolved change requests after delivery. Inspect your database version and path before upgrading.

`dailies info`

[Check a review](docs/teams.md) · [#10](https://github.com/troylar/dailies/issues/10)

## Release verification

[How releases are tested and published](docs/releases.md) · [Git tags](https://github.com/troylar/dailies/tags) · [CI #12](https://github.com/troylar/dailies/issues/12) · [Versioning #13](https://github.com/troylar/dailies/issues/13) · [Publishing #14](https://github.com/troylar/dailies/issues/14)

## In the terminal

[![Release notes with version, status, linked issues and example commands](docs/images/release.png)](docs/images/release.png)

## What changed on one issue?

Use `dailies changelog APP-42 --limit 6` for recent work in local time. The newest entry comes first. Use `dailies timeline APP-42` for every event, including heartbeats.

Try the in-memory example. Riley started unit tests after the implementation stage was confirmed. Six tasks are complete. Four remain.

<!-- walkthrough -->
```sh
dailies changelog
dailies changelog GH-52 --demo --limit 6
```

[![Six recent changes for GH-52 from a draft PR to running tests](docs/images/changes.png)](docs/images/changes.png)
