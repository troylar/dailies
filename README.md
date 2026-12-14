# Dailies

**What’s done? What’s left? What’s blocked?**

Dailies is a local tracker for developers and coding agents. Follow related issues from nested plans and timed tests through PR review and delivery. See what changed today and what’s still waiting.

[![Dailies dashboard with an issue list, task progress and a timeline beside the selected issue](docs/images/web.png)](docs/web.md)

**Shown above** · The 0.4 preview tracks four tasks left on GH-52 while unit tests are running. [Follow a working day](docs/working-day.md) to record the same kind of progress on your own work.

**[What’s new](CHANGELOG.md)** · [Connect an assistant](docs/assistants.md) · **[Visual handbook](docs/index.md)** · [First feature](docs/start.md) · [All nine views](docs/tour.md) · [Command reference](docs/commands.md) · [Troubleshooting](docs/help.md)

Use the demo to compare task progress, timed activity and confirmed delivery.

Python 3.11+ on macOS or Linux. Data stays in a local SQLite file. PyYAML loads shared team profiles. No account or server is required.

## Quick start

For the **0.4 development preview**, start with the sample team. Explore the tour without creating an account, connecting an assistant or sharing data. [Install from a wheel](docs/start.md#install-from-a-checkout-or-wheel) or use this checkout.

### Install from this checkout

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
dailies info
dailies web --demo
```

Choose **Next** to follow the Portal pilot and Dispatch release, or jump to a topic. Press **Ctrl+C** in the terminal to stop. For the in-memory terminal tour use `dailies demo`.

[Build a standalone HTML demo](docs/web.md#open-the-demo-without-a-web-server) to share one offline file.

[![Dailies guided tour opening on the sample team](docs/images/web-tour.png)](docs/web.md#explore-the-demo)

The preview reports **0.4.0.dev0** and supports schema **6**. The published **0.3.0** CLI uses schema **5**. For the terminal release use `uv tool install dailies-tracker`. If you already have a database, [back it up before opening it with the preview](docs/recovery.md#before-an-upgrade).

### Track your first change

Pick a new feature key and try these commands in your own database.

```sh
dailies plan APP-42 "Invite a user" --project Portal
dailies add APP-42 "Write the email"
dailies start APP-42 1
dailies watch APP-42
```

Use the task ID printed by `add`. Press **q** when you finish watching. Once the email is ready, run `dailies done APP-42 1 "Verified the text"` and `dailies today APP-42`. To practice with a disposable database, follow [Your first feature](docs/start.md). Use `dailies --help` to find commands by purpose and `dailies info` to check which database each terminal uses.

[Feature overview](docs/features.md) · [Team guide](GUIDE.md) · [Agent instructions](SKILL.md) · [Contributing](CONTRIBUTING.md)

### Read the guide offline

Use the [local build instructions](docs/maintainers.md) to generate a searchable handbook. Open `site/index.html` after the build. The Markdown and screenshots here also work without any build step.

## Navigate the terminal

Run `dailies demo` for a live example held in memory. Press `q` to quit.

- **0** shows the filtered project list. **Tab** cycles through issues.
- **1** shows nested work and the current workflow. **2** shows step timings and attempts.
- **3** compares today’s opening and closing scope. **4** shows the full log.
- **5** shows pull requests for the focused feature. Press **0** then **5** for all PRs in your selection.
- **6** shows the attention queue across the selected projects. **7** shows delivery and review checks. **8** shows sessions and handoffs.
- **j/k** or arrow keys scroll. **g/G** jump to the start or end. **q** closes the view.

The dashboard checks for SQLite changes every half second. A wide terminal shows the task tree and burndown side by side. The chart plots open tasks over elapsed time. A plus marks added scope. The finish range covers tasks only. When piped or given `--once`, watch prints a snapshot. The demo never touches your project database.

## Share work

See [team settings, review rules, publishing and hooks](GUIDE.md). Example profiles live in [teams.yaml](examples/teams.yaml). Try `dailies demo --attention` or `dailies publish GH-52 --demo -o sample.html`.

## See the whole team

In the **0.4 development preview**, run `dailies web --demo` and choose **Team**. See which issues roll up to a shared feature, how many tasks remain and whose reports disagree. Each person keeps their own local database. [Share selected projects through a synced folder](docs/team-dashboard.md).

[![Team progress with two contributors, a nested feature and a blocker](docs/images/web-team.png)](docs/team-dashboard.md)

## Manage changes to team standards

A maintainer can sign team rules and distribute the finished file through a shared folder. Each developer previews the local impact, then applies the rollout. One project can require a common baseline while personal work stays independent.

[![A review confirmed under an earlier policy now needs a release notes check](docs/images/policy.png)](docs/policies.md)

Release is waiting on one required check. The earlier review remains in history. A rollback publishes the previous rules under a higher rollout number and requires fresh evidence. Local results rely on reported PRs and checks. Verify the actual merge and release separately.

[Practice a rollback](docs/policies.md) · [Run a team rollout](docs/rollouts.md) · [Recover a backup](docs/recovery.md)

## Plan milestones across issues

Try `dailies milestones watch --demo` for a project with three milestones, a running test and a blocked email check. Press Tab to explore the work behind each outcome.

[![Project progress with three milestones](docs/images/milestones.png)](docs/milestones.md)

[Create a plan with your coding agent](docs/milestones.md) or [start with the sample YAML](examples/milestones.yaml). Use `add --group` to organize tasks within one feature. Project milestones combine tasks across features after plan approval. Older scripts can keep using `add --milestone` as an alias for `add --group`.

## Open a dashboard

The **0.4 development preview** includes a live browser view. [Install this checkout](#install-from-this-checkout), then run `dailies web --demo` for sample projects or `dailies web` for your local database. [See launch options and shortcuts](docs/web.md).

[![Dailies browser showing work across projects and the selected issue’s task progress and timeline](docs/images/web.png)](docs/web.md)

### Terminal views

```sh
dailies watch
dailies watch GH-52 APP-312
dailies watch --project Dailies --project Dispatch
dailies watch --active
dailies watch --user Riley --active
```

Combine filters to narrow the display. Keep different selections open in separate terminal panes. Run `dailies list` for the short version. A single issue key opens its task tree directly. Multiple issues start in the portfolio. Use `--active` to show only issues with a running task or step.

## Identify people and agents

A person and a coding tool can report separately. Dailies defaults to your local login name. Set the person once in each shell, then give each concurrent tool a distinct name. Override either on one write with `--user` or `--agent`. Local labels provide attribution only. Anyone with access to the same writable database can supply them. Dailies has no built-in accounts or permissions. Team snapshots use the access controls of your chosen folder. Existing events keep their original actor and have no inferred user.

```sh
export DAILIES_USER=Riley
export DAILIES_AGENT=Codex
dailies users
dailies list --user Riley --user Sam
dailies timeline GH-52 --user Riley
```

On `list`, `watch` and `prs`, repeating `--user` includes features touched by any listed person. Add `--active` to require current work by one of those people. The timeline filter selects individual events. To hand off a running task, pause it with the same person and tool that claimed it, then have the next person start it. Use different lanes for parallel step timers.

## Create work from any agent or terminal

Choose one unique local key per feature. Use a repo prefix if two issues share a number. References are labels or URLs and never cause a network request.

```sh
export DAILIES_AGENT=builder-1
dailies plan GH-52 "Publish a client update" --project Dailies --ref 'team/web#52'
dailies link GH-52 APP-312 'API-101'
dailies flow GH-52 plan build unit-tests review --lane factory
dailies begin GH-52 plan --lane factory
dailies add GH-52 "Build editor" --group "Draft update"
dailies add GH-52 "Run unit tests" --group "Verify" --test
dailies end GH-52 plan ok --lane factory
dailies show GH-52
```

For this new example, the two group IDs are 1 and 3 and the leaves are 2 and 4. Always read back the returned IDs in real work. Append `--json` to an add to get the created leaf. Use `--parent ID` to nest under any queued task or existing group. Groups roll up all their lowest-level tasks.

```sh
dailies start GH-52 2
dailies begin GH-52 build --lane factory --task 2
# Do the work and verify the task before closing it.
dailies end GH-52 build ok --lane factory
dailies done GH-52 2 "Editor accepts a draft"
dailies start GH-52 4
# Run the project's actual command from its working directory.
if dailies time GH-52 unit-tests --lane factory --task 2 --task 4 -- python3 -m unittest; then
  dailies result GH-52 4 pass
else
  dailies result GH-52 4 fail "Inspect test output"
fi
```

The command wrapper passes through output and returns the process exit code. Only run commands you intend to execute. It stores the name, timestamps, actor, linked task IDs, exit status and outcome. Review the actual test output, including test discovery and skips. A zero exit alone does not prove coverage. A failed test stays open. Run the timer again for a retry and record the new result.

## Track pull requests

One feature can span multiple PRs and repositories. A user or agent records each observed change. The following examples assume GH-52 and tasks 2 and 4 exist in your local database.

```sh
dailies pr GH-52 'team/web#83' draft --title "Draft editor" --author Riley --task 2
dailies pr GH-52 'https://github.com/team/web/pull/83' review
dailies pr GH-52 'team/api#91' open --task 2 --task 4
dailies pr GH-52 'team/web#83' changes --note "Add a keyboard test"
dailies pr GH-52 'team/web#83' review
dailies pr GH-52 'team/web#83' approved
dailies pr GH-52 'team/web#83' merged
dailies prs GH-52
dailies prs --open --project Dailies --json
```

Use `draft`, `open`, `review`, `changes`, `approved`, `merged` or `closed`. Omitting a state keeps the current state or starts a new PR as open. A closed PR can reopen. A merge is final. The same GitHub URL and owner/repo#number identify one PR within a feature. For other providers, repeat the same reference. Repeating `--task` replaces the task links with the supplied IDs. Omitting it retains existing links. The PR author is independent of the person who reports the update.

Timing starts when changes are recorded locally. Each interval in `review` counts toward review time, even if the feature is paused. `dailies prs --json` includes the ongoing review interval. The PR view shows up to five recent state changes. `dailies timeline` keeps every report and note. No provider calls are made. A merge leaves task progress, test results and deployment status unchanged.

## Change context

```sh
dailies note GH-52 "Waiting on a client example" --task 4
dailies pause GH-52
dailies resume GH-52
dailies activity GH-52
dailies today GH-52
dailies today GH-52 --date 2026-12-13
dailies timeline GH-52
```

Pausing a feature freezes its active tasks and manual steps together for everyone using this database. Resume restores them. A command started with `dailies time` must exit first. Dailies never suspends an external process. If a test is running while you change focus, let it continue on the dashboard.

To release one task use `dailies pause KEY ID`. Use `dailies wait KEY ID "reason"` for a blocker, then `dailies start KEY ID` to resume. `dailies drop KEY ID "reason"` removes a leaf from scope. `dailies reopen KEY ID` restores a closed leaf. Changes and comments remain in the timeline.

## How timing works

- Task progress counts finished leaves equally. A parent becomes a group when it gains a child. A task can be claimed by only one person and agent pair at a time. Give each concurrent worker a different `DAILIES_AGENT` or `--agent` value. Labels are for coordination and carry no access control.
- A workflow is a separate sequence of named steps. Use a stable `--lane` or `DAILIES_LANE` for each independent workflow. A lane can have one active step per issue. Declare the order before work with `flow` or use `begin` and `end` alone. An unexpected step extends a declared flow. Repeating a name adds an attempt. Link zero or more tasks using repeated `--task` options. A step never silently completes a task.
- Manual steps end with `dailies end KEY STEP ok|failed|stopped`. After 90 minutes without an update, running time is marked stale and provisionally capped. Send `dailies pulse KEY STEP` to confirm long work. The wrapper sends pulses every five minutes. Closing a manual step confirms its elapsed time. Stop abandoned attempts so they stay out of training. A stale task can be reclaimed with `start`. Task segments cap at 90 minutes. Pause and restart long tasks at natural checkpoints.
- Daily reports use local midnight or the initial task plan on the creation day. The first task start, completion or test result captures the initial scope. Added, removed and split tasks are compared by leaf ID. The timeline preserves intermediate changes. Active time counts overlapping task and step intervals once. Waiting can overlap active work on another task. Workflow time is part of active time.
- The task estimate needs three timed completions on the feature. It uses the middle range of observed durations, subtracts work already spent on open tasks and assumes sequential work without further breaks. It pauses for blockers, parallel tasks, stale work or exhausted ranges.
- A declared workflow learns separately from other issues in the same project, lane and step name. Each previously successful issue contributes one duration, including failed attempts leading to success. Each remaining step needs three samples. Dailies sums the lower and upper historical quartile estimates, less time spent, for that lane only. Durations are descriptive and can change with scope. Never add task and workflow estimates together.

## Local data

Tools tracking one developer's work on the same computer use the same writable local SQLite file. Other developers keep their own copies of the application and their own databases. Default location is `~/.local/share/dailies/dailies.db`. Set an absolute `DAILIES_DB` to choose another path, accessible to your local tools. Keep live databases outside synced folders. Keep the database out of version control. Write commands append timestamped events in transactions. There is no automatic import, agent monitoring, or remote sync. Use `--json` with read commands for structured output in seconds and Unix timestamps. Set `NO_COLOR=1` for plain text.

Run `python3 -B -m unittest -v` in the source directory to test against temporary data. See [the agent instructions](SKILL.md) for the reporting pattern.


## Scale check

Run `python3 -B check_scale.py` to exercise 20 projects, 1,000 issues, 100,000 tasks and 281,050 events in a temporary SQLite file. The baseline assumption is 100 issues with 100 tasks each. The check uses ten times the issue count and verifies total counts, project filtering, changed rows and visible dashboard text at different scroll offsets. It measures 50 individual writes and refreshes, excluding process startup and terminal I/O. The dashboard polls every 500 ms.

Each update appends the event and updates that issue’s summary and timing samples in the same transaction. SQLite uses write-ahead logging on disk. Keep the database on local storage. The preview's `dailies backup FILE` uses SQLite's backup facility. [Rehearse a restore](docs/recovery.md#rehearse-on-a-new-path). A focused issue replays its own events. The portfolio reads summaries, then reads only changed summaries. Open a new terminal after upgrading the CLI so all writers use the same format.

## License

[MIT](LICENSE)
