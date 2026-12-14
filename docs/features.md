# Dailies features

Dailies is a local Python tracker for developers and AI coding agents. It turns updates from the people and tools doing the work into a progress report anyone can read.

[Dailies 0.3.0](changelog.md) adds [guided assistant setup](assistants.md), session launching and changelogs. The development preview adds explicit [repository refresh](repository-status.md) and the [guided web demo](web.md#explore-the-demo).

## Available today

### One feature across tools

Link multiple Jira issues to one feature. Organize multiple projects with nested tasks and tests.

### Project milestones

[Group tasks from multiple features](milestones.md) into a reviewed YAML plan. Track completion, recent changes and blockers while preserving the original task histories.

### Live terminal dashboard

Filter by project, issue, person or active work. See remaining tasks, a burndown chart and a queue of reviews, blockers and stale work.

### Daily progress and scope

Compare the morning plan with what actually changed. See tasks added, removed, reopened and finished, with timestamped notes.

### People and coding agents

Any tool that can call the CLI can create and update plans. Track sessions, handoffs and optional token and cost totals. Pause one issue and resume another.

### Step-by-step timing

Time planning, tests, builds and retries independently of the task list. Separate active work from waiting and pauses, even when activities overlap.

### Estimates from actual work

See a range for remaining tasks or workflow steps once enough timings exist. The tracker flags when blockers or limited history make an estimate unreliable.

### Pull requests and quality gates

Track PRs across repositories. Record review evidence against a specific revision. Weighted scores show progress, and required checks still have to pass.

### Shared team workflows

Choose an optional YAML profile when creating a plan. Editing its file only changes future plans. AI review feedback stays advisory.

### Reports people can open

Publish a tailored HTML or Markdown brief to a local or synced folder. Refresh it on demand, when the feature changes or at regular intervals.

### Extensions in any language

Read a versioned JSON event stream, record custom observations and use opt-in hooks to send updates to scripts or other tools.

## Managed projects in 0.3.0

| Capability | What you can do |
| --- | --- |
| [Managed projects](rollouts.md) | Pin one signing key and optional organization baseline per project. Review the local impact of a signed update. |
| [Policy rollback](policies.md) | Return to approved rules under a higher rollout number while keeping earlier evidence in history. |
| [Decision records](hooks.md#follow-managed-reviews) | Trace a gate confirmation to the rule digest, commit and locally reported checks. |
| [Recovery](recovery.md) | Back up SQLite data, restore to an unused path and reestablish the current policy. |

Developers apply signed files individually. Dailies does not identify absent devices, combine team databases or provide centralized merge enforcement.

## In the 0.4 preview

Run `dailies web --demo` to explore a sample team. The [web guide](web.md) walks through all six views, including daily briefings, active agents and workflow forecasts.

- [Team dashboard](team-dashboard.md) combines selected project summaries through a synced folder.
- [Feature hierarchy](hierarchy.md) rolls related work up through projects and nested features.
- [Preflight](preflight.md) checks test results, changed lines, repository coverage and team standards.
- [Repository evidence](repository-status.md) supports explicit GitHub and Bitbucket Data Center refreshes and file import for Bitbucket Cloud.
- [Review and delivery](teams.md) shows the score and the checks still missing on each tracked pull request.

## Planned capabilities

Automatic updates from issue trackers, Git and build systems. Release rules per service. Saved browser views. A public API. Forecasts that account for dependencies and parallel work.

[Try the demo](start.md) · [Set up a team profile](teams.md)
