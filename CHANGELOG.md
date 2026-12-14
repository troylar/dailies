# What’s new in Dailies

Read the release notes offline with `dailies changelog`. Add `--json` for the same notes in a script. Neither command opens a database.

**Before upgrading** · Check `dailies info` and [back up your database](docs/recovery.md#before-an-upgrade). The first command that opens an older store can upgrade it.

## 0.4.0 · Released

**A live view of your work**

### Demo tour

Follow a Portal pilot and a Dispatch release from planning to delivery. Export a standalone HTML demo that opens offline.

`dailies web --demo`

[Walk through the sample team](docs/web.md#explore-the-demo) · [#5](https://github.com/troylar/dailies/issues/5) · [#53](https://github.com/troylar/dailies/issues/53)

### Assistant skill

Guide an assistant through nested work, local checks, repository observations and handoffs. Ctrl+C preserves the assistant’s exit status.

`dailies init --all --dry-run`

[Verify your assistant setup](docs/assistants.md) · [#4](https://github.com/troylar/dailies/issues/4) · [#17](https://github.com/troylar/dailies/issues/17)

### Visual handbook

Follow a working day from a fresh plan through timed tests, review evidence and handoff. Compare the preview and published features.

`dailies web --demo`

[Follow a working day](docs/working-day.md) · [#51](https://github.com/troylar/dailies/issues/51)

### Python support

Use Python 3.11 or later. If your virtual environment uses an older Python, create a new one before installing.

`python3 --version`

[Install Dailies](docs/start.md#install-dailies) · [#50](https://github.com/troylar/dailies/issues/50) · [#55](https://github.com/troylar/dailies/issues/55)

### Web view

Search projects and follow an issue’s progress, tasks and timeline in your browser.

`dailies web --demo`

[Launch the web view](docs/web.md) · [#28](https://github.com/troylar/dailies/issues/28)

### Portfolio and briefing

Explore approved milestones and nested tasks across issues. Copy the day’s progress in light or dark mode.

`dailies web --demo`

[Explore your projects](docs/web.md#explore-the-demo) · [#30](https://github.com/troylar/dailies/issues/30)

### Agent activity

Compare reported workflow timings across issues and inspect individual attempts.

`dailies web --demo`

[Read workflow timings](docs/web.md#follow-agent-activity) · [#32](https://github.com/troylar/dailies/issues/32)

### Workflow forecast

See remaining active workflow effort from ten comparable runs, with the evidence and reasons to withhold.

`dailies web --demo`

[Read remaining effort](docs/web.md#estimate-remaining-effort) · [#34](https://github.com/troylar/dailies/issues/34)

### Repository evidence

Import revision-specific pull request, review, and check observations from a local file.

`dailies web --demo`

[Import repository observations](docs/repository-status.md) · [#36](https://github.com/troylar/dailies/issues/36)

### GitHub refresh

Read one GitHub pull request and record its source, target and check runs locally.

`dailies repo APP-42 --github 'example/portal#14'`

[Refresh a GitHub change](docs/repository-status.md#refresh-one-github-pull-request) · [#38](https://github.com/troylar/dailies/issues/38)

### Bitbucket Data Center refresh

Read a Data Center pull request from a configured HTTPS instance and record its state and revisions.

`dailies repo APP-42 --bitbucket-dc 'PROJ/portal#14'`

[Refresh a Data Center change](docs/repository-status.md#refresh-one-bitbucket-data-center-pull-request) · [#41](https://github.com/troylar/dailies/issues/41)

### Preflight

See the team’s required checks before pushing, including changed line coverage, repository coverage and test results.

`dailies preflight APP-42 --json`

[Check a branch before pushing](docs/preflight.md) · [#43](https://github.com/troylar/dailies/issues/43)

### Feature hierarchy

Group issues and subfeatures across projects. Roll up completed and remaining tasks into a local or tracker-linked feature.

`dailies hierarchy APP-42 --under FEATURE-1`

[Organize linked issues](docs/hierarchy.md) · [#45](https://github.com/troylar/dailies/issues/45)

### Team dashboard

Publish selected projects to a synced folder and follow combined feature progress, contributors and blockers.

`dailies web --demo`

[Share work with your team](docs/team-dashboard.md) · [#46](https://github.com/troylar/dailies/issues/46)

## 0.3.0 · Released

**One issue, five coding assistants**

### Setup

Choose Claude Code, OpenCode, Codex, Kiro or GitHub Copilot. Review the files Dailies will add before you confirm.

`dailies init`

[Connect an assistant](docs/assistants.md) · [#5](https://github.com/troylar/dailies/issues/5)

### Sessions

Assistants can handle Ctrl+C and keep running. Retry the same handoff if the assistant fails to start.

`dailies run APP-42 codex`

[Hand off an issue](docs/assistants.md#switch-assistants) · [#4](https://github.com/troylar/dailies/issues/4) · [#17](https://github.com/troylar/dailies/issues/17) · [#19](https://github.com/troylar/dailies/issues/19)

### History

Task IDs distinguish checks with the same name in the terminal and JSON history.

`dailies changelog GH-52 --demo`

[Read a work history](docs/changelog.md#what-changed-on-one-issue) · [#6](https://github.com/troylar/dailies/issues/6) · [#22](https://github.com/troylar/dailies/issues/22)

### Team policy

See the active rollout in delivery defaults. Missing workflows stay on hold when rules are reissued.

`dailies policy --help`

[Try a rollback](docs/policies.md) · [#9](https://github.com/troylar/dailies/issues/9) · [#18](https://github.com/troylar/dailies/issues/18) · [#23](https://github.com/troylar/dailies/issues/23)

### Upgrade

Back up before upgrading to schema 5. Restore rebuilds summaries and requires fresh review evidence for managed work.

`dailies backup before.db`

[Practice recovery](docs/recovery.md) · [#9](https://github.com/troylar/dailies/issues/9) · [#16](https://github.com/troylar/dailies/issues/16)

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

Release checks [compare archive file lists](https://github.com/troylar/dailies/issues/20) and [recognize explicit issue references](https://github.com/troylar/dailies/issues/21). The [generated guide](https://github.com/troylar/dailies/issues/24) follows the release status.

[How releases are tested and published](docs/releases.md) · [Git tags](https://github.com/troylar/dailies/tags) · [CI #12](https://github.com/troylar/dailies/issues/12) · [Versioning #13](https://github.com/troylar/dailies/issues/13) · [Publishing #14](https://github.com/troylar/dailies/issues/14)

## In the terminal

[![Release notes with version, status, linked issues and example commands](docs/images/release.png)](docs/images/release.png)

## What changed on one issue?

Use `dailies changelog APP-42 --limit 6` for recent work in local time. Task events include the task number and expose it as `task_id` in JSON. The newest entry comes first. Use `dailies timeline APP-42` for every event, including heartbeats.

Try the in-memory example. Riley started unit tests after the implementation stage was confirmed. Six tasks are complete. Four remain.

<!-- walkthrough -->
```sh
dailies changelog
dailies changelog GH-52 --demo --limit 6
```

[![Six recent changes for GH-52 from a draft PR to running tests](docs/images/changes.png)](docs/images/changes.png)
