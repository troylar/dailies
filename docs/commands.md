# Command reference

Use these 43 commands with `dailies` or `python -m dailies`.

Run `dailies COMMAND --help` for parameter details. Brackets indicate optional arguments. Replace FEATURE with a local key and TASK with the numeric task ID.

For `time` and `hook`, append `--` followed by the executable and its arguments. See [timing a test](start.md#time-a-test-and-record-its-result) and [hooks](hooks.md).

## Find work

### demo

Explore the sample in memory.

```text
dailies demo [-h] [--attention] [--once]
```

### info

Show the local database path and version without upgrading it.

```text
dailies info [-h] [--json]
```

### watch

Follow progress live.

```text
dailies watch [-h] [--attention] [--project PROJECT] [--user USER] [--active] [--once] [keys ...]
```

### list

Show all features.

```text
dailies list [-h] [--json] [--project PROJECT] [--user USER] [--active]
```

### attention

List items needing attention.

```text
dailies attention [-h] [--json] [--project PROJECT] [--user USER] [--active] [keys ...]
```

### show

Print the feature and task tree.

```text
dailies show [-h] [--json] FEATURE
```

### users

List contributors to locally tracked features.

```text
dailies users [-h] [--json] [--project PROJECT]
```

### milestones

Plan and track project milestones across features.

```text
dailies milestones [-h] {show,watch,export,draft,diff,apply,history} ...
```

See [project milestones](milestones.md) for a working YAML example.

Show approved milestones, task IDs and unassigned work.

```text
dailies milestones show [-h] [--demo] [--json] [PROJECT]
```

Follow live project totals and browse milestones.

```text
dailies milestones watch [-h] [--demo] [PROJECT]
```

Print editable YAML for the current plan or a specific draft.

```text
dailies milestones export [-h] [--demo] [--draft vN] [--json] [PROJECT]
```

Validate and save a proposal without changing the approved plan.

```text
dailies milestones draft [-h] --from FILE [--user USER] [--agent AGENT] [--json] PROJECT
```

Inspect a proposed revision and task moves.

```text
dailies milestones diff [-h] [--draft vN] [--json] PROJECT
```

Approve an exact draft after review.

```text
dailies milestones apply [-h] --draft vN [--user USER] [--agent AGENT] [--json] PROJECT
```

Show proposal and approval timestamps.

```text
dailies milestones history [-h] [--json] PROJECT
```

## Plan and update

### plan

Create a feature with optional issue links.

```text
dailies plan [-h] [--json] [--user USER] [--agent AGENT] [--config CONFIG] [--team TEAM] [--project PROJECT] [--ref REFS] FEATURE title
```

### link

Link issue keys, URLs or other references.

```text
dailies link [-h] [--json] [--user USER] [--agent AGENT] FEATURE refs [refs ...]
```

### add

Add a task or group. Returns its local ID.

```text
dailies add [-h] [--json] [--user USER] [--agent AGENT] [--parent PARENT | --group NAME] [--test] FEATURE name
```

Use `--group` to nest tasks in a feature. `--milestone` remains an alias for `--group`. Use `milestones` to plan project outcomes.

### start

Claim or resume a task.

```text
dailies start [-h] [--json] [--user USER] [--agent AGENT] FEATURE TASK
```

### note

Add a timeline comment.

```text
dailies note [-h] [--json] [--user USER] [--agent AGENT] [--task ID] FEATURE detail
```

### wait

Record a blocker.

```text
dailies wait [-h] [--json] [--user USER] [--agent AGENT] FEATURE TASK detail
```

### pause

Pause a feature or release one task.

```text
dailies pause [-h] [--json] [--user USER] [--agent AGENT] FEATURE [TASK] [detail]
```

### resume

Resume a paused feature and its timers.

```text
dailies resume [-h] [--json] [--user USER] [--agent AGENT] FEATURE
```

### done

Complete a task.

```text
dailies done [-h] [--json] [--user USER] [--agent AGENT] FEATURE TASK [detail]
```

### result

Record a test result.

```text
dailies result [-h] [--json] [--user USER] [--agent AGENT] FEATURE TASK {pass,fail} [detail]
```

### drop

Remove a task from scope with its history intact.

```text
dailies drop [-h] [--json] [--user USER] [--agent AGENT] FEATURE TASK detail
```

### reopen

Restore a closed task.

```text
dailies reopen [-h] [--json] [--user USER] [--agent AGENT] FEATURE TASK [detail]
```

## Time a workflow

### flow

Declare the ordered steps of a workflow. Tasks are tracked separately.

```text
dailies flow [-h] [--json] [--user USER] [--agent AGENT] [--lane LANE] FEATURE names [names ...]
```

### begin

Start a named step timer.

```text
dailies begin [-h] [--json] [--user USER] [--agent AGENT] [--lane LANE] [--task TASKS] FEATURE STEP
```

### pulse

Confirm a long-running step is active.

```text
dailies pulse [-h] [--json] [--user USER] [--agent AGENT] [--lane LANE] FEATURE STEP
```

### end

End a timer and record the outcome.

```text
dailies end [-h] [--json] [--user USER] [--agent AGENT] [--lane LANE] FEATURE STEP {ok,failed,stopped} [detail]
```

### time

Time a command. Append -- followed by its arguments.

```text
dailies time [-h] [--user USER] [--agent AGENT] [--lane LANE] [--task TASKS] FEATURE STEP
```

### activity

Step timings, current work, retries and historical estimates.

```text
dailies activity [-h] [--json] FEATURE
```

## Trace the day

### today

Compare the start and end of a local calendar day.

```text
dailies today [-h] [--json] [--date YYYY-MM-DD] FEATURE
```

### timeline

Show timestamped events.

```text
dailies timeline [-h] [--json] [--user USER] FEATURE
```

### session

Track one session per user and agent on a feature.

```text
dailies session [-h] [--json] [--user USER] [--agent AGENT] [--model MODEL] [--skill SKILL] [--version VERSION] [--repo REPO] [--branch BRANCH] [--worktree WORKTREE] [--from SOURCE] [--note DETAIL] [--tokens TOKENS] [--cost-usd COST_USD] FEATURE {start,end,pulse,stop,handoff} ID
```

### sessions

Agent session history and handoffs.

```text
dailies sessions [-h] [--json] FEATURE
```

## Review and deliver

### config

Validate and display shared team profiles.

```text
dailies config [-h] [--json] [--config CONFIG] [--team TEAM]
```

### defaults

Show or update the delivery stages for future features.

```text
dailies defaults [-h] [--json] [--clear] project [STAGE ...]
```

### stages

Set an ordered delivery plan, or adopt the project default.

```text
dailies stages [-h] [--json] [--user USER] [--agent AGENT] [--project-default] FEATURE [STAGE ...]
```

### stage

Confirm the next delivery stage or record a wait.

```text
dailies stage [-h] [--json] [--user USER] [--agent AGENT] [--wait REASON | --resume | --reopen] [--note DETAIL] FEATURE STAGE
```

### delivery

Delivery stages, evidence and elapsed times.

```text
dailies delivery [-h] [--json] FEATURE
```

### pr

Record a pull request or update its last reported state.

```text
dailies pr [-h] [--json] [--user USER] [--agent AGENT] [--head HEAD] [--title TITLE] [--author AUTHOR] [--note DETAIL] [--task TASKS] FEATURE ref [{draft,open,review,changes,approved,merged,closed}]
```

### prs

List tracked pull requests.

```text
dailies prs [-h] [--json] [--open] [--project PROJECT] [--user USER] [--active] [keys ...]
```

### review

Report one checklist result for an exact PR commit.

```text
dailies review [-h] [--json] [--user USER] [--agent AGENT] --source {human,ci,ai} --evidence DETAIL --head HEAD FEATURE ref check {pass,fail}
```

### gate

Evaluate all required checks against the reported PR heads.

```text
dailies gate [-h] [--json] FEATURE
```

## Report and integrate

### publish

Write a Markdown or HTML snapshot to a local file.

```text
dailies publish [-h] --output OUTPUT [--template TEMPLATE] [--watch] [--interval SECONDS] [--demo] FEATURE
```

### events

Stream committed events as JSON Lines.

```text
dailies events [-h] [--after AFTER] [--follow] [--limit LIMIT] [--kind KIND] [--project PROJECT] [--feature FEATURE]
```

### hook

Deliver events to a named consumer via stdin. Append -- COMMAND.

```text
dailies hook [-h] [--timeout TIMEOUT] [--follow] [--limit LIMIT] [--kind KIND] [--project PROJECT] [--feature FEATURE] name
```

### record

Append a namespaced plugin observation.

```text
dailies record [-h] [--json] [--user USER] [--agent AGENT] FEATURE topic JSON
```
