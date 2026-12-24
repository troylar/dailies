# Command reference

Use these 124 commands with `dailies` or `python -m dailies`.

This reference covers Dailies 0.7.1 (released). See [assistant sessions](assistants.md), [release notes](changelog.md), [managed policies](rollouts.md), [backup and restore](recovery.md). Check `dailies --version` before using those commands.

Run `dailies COMMAND --help` for parameter details. Brackets indicate optional arguments. Replace FEATURE with a local key and TASK with the numeric task ID.

For `time` and `hook`, append `--` followed by the executable and its arguments. See [timing a test](start.md#time-a-test-and-record-its-result) and [hooks](hooks.md).

## Get started

### init

Install Dailies skills in a project. Run without arguments for guided setup.

```text
dailies init [-h] [--all] [--path PATH] [--dry-run | --check] [--json] [ASSISTANT ...]
```

### integrate

Preview native assistant hooks. Select --install to write.

```text
dailies integrate [-h] [--path PATH | --user] [--merge] [--install | --print | --check] [ASSISTANT ...]
```

### mcp

Let an assistant read and change Dailies through MCP.

```text
dailies mcp [-h] [--project NAME]
```

### environment

Compare installed assistant skills and hooks across user and project scopes.

```text
dailies environment [-h] [--path PATH] [--skill-scope {either,user,project}] [--hook-scope {either,user,project}] [--check] [--json] [ASSISTANT ...]
```

### run

Launch a local coding assistant for a feature. Append -- and CLI arguments.

```text
dailies run [-h] [--user USER] [--agent AGENT] [--from SESSION] [--handoff NOTE] FEATURE {claude,opencode,codex,kiro,copilot}
```

### changelog

Read release notes or recent changes on one feature.

```text
dailies changelog [-h] [--demo] [--limit LIMIT] [--latest] [--search SEARCH] [--json] [FEATURE]
```

### update

Check PyPI for a newer stable release or install an exact update.

```text
dailies update [-h] [--apply VERSION | --json | --skills] [--skill-path SKILL_PATH]
```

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

### now

Show what was done, what is happening now and what is next.

```text
dailies now [-h] [--project PROJECT] [--since PERIOD] [--user USER] [--json]
```

### watch

Follow progress live.

```text
dailies watch [-h] [--attention] [--project PROJECT] [--user USER] [--active] [--once] [keys ...]
```

### web

Open the local, live dashboard (read-only by default).

```text
dailies web [-h] [--edit] [--json] [--demo] [--port PORT] [--no-open] [--team-folder DIR] [--team-trust FILE] [--recipient-key FILE] [{start,status,stop}]
```

### list

Show all features.

```text
dailies list [-h] [--json] [--project PROJECT] [--user USER] [--active] [--status {open,in-progress,done,planning,ready,active,blocked,waiting,paused,stale,workflow-pending,delivery-pending,tasks-done,delivered}] [--delivery {unknown,pending,delivered}] [--sort {roadmap,priority,start,due}]
```

### rollup

Combine task progress and remaining effort for watched issues.

```text
dailies rollup [-h] [--json] [--dashboard DASHBOARD] [--revision REVISION] [--user USER] [ISSUE ...]
```

### search

Find local work and decisions.

```text
dailies search [-h] [--json] [--project PROJECT] [--page PAGE] term
```

### decision

Record, compare or withdraw issue decisions.

```text
dailies decision [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--add TEXT | --show ID | --redact ID] [--supersede ID] [--page PAGE] FEATURE
```

### thread

Read or update local issue discussions.

```text
dailies thread [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--show ID | --reply ID | --correct ID | --resolve ID | --reopen ID | --follow ID | --mute ID | --reset ID | --new TITLE] [--revision REVISION] [--reason REASON] [--text TEXT] [--request-id REQUEST_ID] [--task TASK | --file FILE] [--page PAGE] FEATURE
```

### inbox

Review personal requests and discussion replies.

```text
dailies inbox [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--read ID | --unread ID | --snooze ID] [--minutes MINUTES] [--page PAGE] [--filter {all,unread,snoozed,needs-you}]
```

### profile

Set a local name, photo, role and quiet hours.

```text
dailies profile [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--name NAME] [--role ROLE] [--zone ZONE] [--quiet QUIET] [--revision REVISION] [--reset] [--preview] [--photo FILE | --gravatar | --remove-photo]
```

### settings

Show or change how your web view looks and sorts.

```text
dailies settings [-h] [--issue KEY] [--undo | --history | --api-token | --api-off] [--preview] [--revision N] [--json] [name] [value]
```

### views

Save, inspect or reuse local dashboards.

```text
dailies views [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--save YAML | --validate YAML | --restore N | --pin N | --unpin | --share | --diff N N] [--base BASE] [--revision REVISION] [--title TITLE] [--project PROJECT | --issue ISSUE] [--page PAGE] [view_id]
```

### kit

Inspect pinned local guides and checklists.

```text
dailies kit [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--export EXPORT] [--signing-key SIGNING_KEY] [--withdrawn SHA256] [--preview SLOT] FEATURE manifest
```

### kit-review

Verify a portable passive kit without opening a workspace.

```text
dailies kit-review [-h] --project PROJECT [--preview PREVIEW] [--withdrawn SHA256] [--trust PUBLIC_KEY] [--expect SHA256] [--expect-roster SHA256] [--roster ROSTER] [--authority PUBLIC_KEY] [--checkpoint REVISION] [--json] file
```

### kit-roster

Sign a project publisher roster offline.

```text
dailies kit-roster [-h] --signing-key SIGNING_KEY --output OUTPUT [--json] file
```

### attention

List items needing attention.

```text
dailies attention [-h] [--json] [--mine] [--project PROJECT] [--user USER] [--active] [keys ...]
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
dailies milestones [-h] {show,watch,export,compare,draft,diff,apply,history} ...
```

See [project milestones](milestones.md) for a working YAML example.

#### dailies milestones show

Show approved milestones, task IDs and unassigned work.

```text
dailies milestones show [-h] [--demo] [--html FILE] [--delivery {unknown,pending,delivered}] [--remaining] [--page PAGE] [--release ID | --milestone ID] [--json] [PROJECT]
```

#### dailies milestones watch

Follow live project totals and browse milestones.

```text
dailies milestones watch [-h] [--demo] [PROJECT]
```

#### dailies milestones export

Print editable YAML for the current plan or a specific draft.

```text
dailies milestones export [-h] [--demo] [--draft vN] [--json] [PROJECT]
```

#### dailies milestones compare

Compare task progress with a YAML proposal without saving it.

```text
dailies milestones compare [-h] [--release ID] --from FILE [--json] PROJECT
```

#### dailies milestones draft

Validate and save a proposal without changing the approved plan.

```text
dailies milestones draft [-h] --from FILE [--user USER] [--agent AGENT] [--json] PROJECT
```

#### dailies milestones diff

Inspect a proposed revision and task moves.

```text
dailies milestones diff [-h] [--draft vN] [--json] PROJECT
```

#### dailies milestones apply

Approve an exact draft after review.

```text
dailies milestones apply [-h] --draft vN [--user USER] [--agent AGENT] [--json] PROJECT
```

#### dailies milestones history

Show proposal and approval timestamps.

```text
dailies milestones history [-h] [--json] PROJECT
```

### briefing

Summarize completed work, scope changes and what needs attention.

```text
dailies briefing [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--project PROJECT] [--days {1,3,7}]
```

## Plan and update

### project

List projects and link their repositories.

```text
dailies project [-h] {list,show,repo,current} ...
```

### post

Send updates as JSON from any person, assistant or tool.

```text
dailies post [-h] [--from FILE] [--json]
```

### git-hook

Record commits on the right issue through a Git hook you install.

```text
dailies git-hook [-h] [--install | --status | --remove | --print {post-commit,post-rewrite} | --commit REV | --rewritten] [--branch BRANCH] [--json]
```

### sources

Show linked Jira and GitHub items and when they were last checked.

```text
dailies sources [-h] [--offset N] [--limit N] [--json] [project]
```

### plan

Create a feature with optional issue links.

```text
dailies plan [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--config CONFIG] [--team TEAM] [--project PROJECT] [--ref REFS] [--description DESCRIPTION] FEATURE title
```

### describe

Replace the issue description without changing progress.

```text
dailies describe [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--clear] FEATURE [description]
```

### correct

Correct an issue or task title at a known issue revision.

```text
dailies correct [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--task ID] --title TITLE --reason REASON --revision EXPECTED_EVENTS FEATURE
```

### attach

List, add, save or remove local issue files.

```text
dailies attach [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--add FILE | --verify | --check FILE | --limits | --usage | --remove ID | --get ID | --pin ID | --restore ID | --compare ID ID] [--base ID] [--resolve ID] [--reason REASON] [--reserve-mib RESERVE_MIB] [--output FILE] FEATURE
```

### roadmap

Set planning dates, shared priority, rank and local custom fields.

```text
dailies roadmap [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--rank RANK] [--priority {P0,P1,P2,P3,P4}] [--start YYYY-MM-DD] [--due YYYY-MM-DD] [--field NAME=TEXT] [--clear NAME] FEATURE
```

### link

Link issue keys, URLs or other references.

```text
dailies link [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--current-branch] [--task ID] [--kind {link,issue,pr,branch,commit,build,doc}] [--label LABEL] FEATURE [refs ...]
```

### depends

Show upstream conditions and blocked issues, or change a private dependency.

```text
dailies depends [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--add REFERENCE | --remove REFERENCE | --set-tasks REFERENCE] [--task TASKS] [--whole-issue] [--condition CONDITION] [--team-folder DIR] [--team-trust FILE] [--recipient-key FILE] [--offset OFFSET] FEATURE
```

### hierarchy

Show or change the parent feature and roll up descendant issues.

```text
dailies hierarchy [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--under PARENT | --detach] [--limit LIMIT] [--offset OFFSET] FEATURE
```

### add

Add a task or group. Returns its local ID.

```text
dailies add [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--parent PARENT | --group NAME] [--test] FEATURE name
```

Use `--group` to nest tasks in a feature. `--milestone` remains an alias for `--group`. Use `milestones` to plan project outcomes.

### start

Claim or resume a task.

```text
dailies start [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--current-branch] FEATURE TASK
```

### note

Add a timeline comment.

```text
dailies note [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--markdown] [--task ID] [--check-in] FEATURE detail
```

### wait

Record a blocker.

```text
dailies wait [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--on ON] FEATURE TASK detail
```

### answer

Answer a wait that names you and end it.

```text
dailies answer [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] FEATURE TASK detail
```

### pause

Pause a feature or release one task.

```text
dailies pause [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] FEATURE [TASK] [detail]
```

### resume

Resume a paused feature and its timers.

```text
dailies resume [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] FEATURE
```

### done

Complete a task.

```text
dailies done [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] FEATURE TASK [detail]
```

### result

Pass completes a test, fail marks it failed. Use --partial for a subset.

```text
dailies result [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--partial] FEATURE TASK {pass,fail} [detail]
```

### drop

Remove a task from scope with its history intact.

```text
dailies drop [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] FEATURE TASK detail
```

### reopen

Restore a closed task.

```text
dailies reopen [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] FEATURE TASK [detail]
```

## Time a workflow

### flow

Declare the ordered steps of a workflow. Tasks are tracked separately.

```text
dailies flow [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--lane LANE] FEATURE names [names ...]
```

### begin

Start a named step timer.

```text
dailies begin [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--lane LANE] [--task TASKS] FEATURE STEP
```

### pulse

Confirm a long-running step is active.

```text
dailies pulse [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--lane LANE] FEATURE STEP
```

### end

End a timer and record the outcome.

```text
dailies end [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--lane LANE] FEATURE STEP {ok,failed,stopped} [detail]
```

### time

Time a command. Append -- followed by its arguments.

```text
dailies time [-h] [--user USER] [--agent AGENT] [--origin ORIGIN] [--lane LANE] [--task TASKS] FEATURE STEP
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
dailies session [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--model MODEL] [--skill SKILL] [--version VERSION] [--repo REPO] [--branch BRANCH] [--worktree WORKTREE] [--from SOURCE] [--note DETAIL] [--tokens TOKENS] [--cost-usd COST_USD] FEATURE {start,end,pulse,stop,handoff} ID
```

### sessions

Agent session history and handoffs.

```text
dailies sessions [-h] [--json] FEATURE
```

### handoff

Preview a local plan without notes or session details.

```text
dailies handoff [-h] [--json] [--pin PIN] [--remaining] FEATURE
```

### shift

Record a local shift request, response or acknowledgment.

```text
dailies shift [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--receipt RECEIPT] [--pin PIN] [--mode {verify,transfer}] [--to TO] [--message MESSAGE] FEATURE [{status,request,receive,accept,clarify,decline,cancel,reassign,return,ack}]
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
dailies stages [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--project-default] FEATURE [STAGE ...]
```

### stage

Confirm the next delivery stage or record a wait.

```text
dailies stage [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--wait REASON | --resume | --reopen] [--note DETAIL] FEATURE STAGE
```

### delivery

Delivery stages, evidence and elapsed times.

```text
dailies delivery [-h] [--json] FEATURE
```

### pr

Record a pull request or update its last reported state.

```text
dailies pr [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--head HEAD] [--title TITLE] [--author AUTHOR] [--note DETAIL] [--task TASKS] FEATURE ref [{draft,open,review,changes,approved,merged,closed}]
```

### prs

List tracked pull requests.

```text
dailies prs [-h] [--json] [--open] [--project PROJECT] [--user USER] [--active] [keys ...]
```

### repo-distance

Compare HEAD with a cached remote branch without fetching.

```text
dailies repo-distance [-h] --worktree WORKTREE [--remote REMOTE] [--target TARGET] [--json]
```

[Compare a local branch](repository-status.md#compare-a-local-branch)

### repo-open

List one page of open pull requests without opening the tracker.

```text
dailies repo-open [-h] (--github OWNER/REPOSITORY | --bitbucket-dc PROJECT/REPOSITORY) [--page PAGE] [--start START] [--json]
```

[Find open pull requests](repository-status.md#find-open-pull-requests)

### repo

Read or import revision-specific repository evidence.

```text
dailies repo [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--from FILE | --github OWNER/REPOSITORY#NUMBER | --bitbucket-dc PROJECT/REPOSITORY#NUMBER | --bitbucket-cloud WORKSPACE/REPOSITORY#NUMBER] FEATURE
```

[Refresh one Bitbucket Cloud pull request](repository-status.md#refresh-one-bitbucket-cloud-pull-request)

### preflight

Show or import checks required before pushing.

```text
dailies preflight [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--from FILE] [--pr PR] [--worktree PATH] [--repository HOST/OWNER/REPO] [--coverage-json FILE] [--baseline-json FILE] [--scope SCOPE] [--junit-xml FILE] FEATURE
```

### review

Report one checklist result for an exact PR commit.

```text
dailies review [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] --source {human,ci,ai} --evidence DETAIL --head HEAD FEATURE ref check {pass,fail}
```

### gate

Evaluate all required checks against the reported PR heads.

```text
dailies gate [-h] [--json] FEATURE
```

A configured gate returns 0 on a local pass and 1 when blocked. For automation inspect both JSON and stderr. [Interpret the result](agents.md#report-a-managed-review).

## Manage local data

### policy

Sign, preview and apply project rules.

```text
dailies policy [-h] {keygen,sign,preview,apply,status,history} ...
```

[Practice a rollback](policies.md) · [Run a team rollout](rollouts.md)

#### dailies policy keygen

Create a private Ed25519 key file with POSIX ownership checks and print its public key.

```text
dailies policy keygen [-h] [--json] PRIVATE_FILE
```

#### dailies policy sign

Sign one complete rollout with the maintainer's private key.

```text
dailies policy sign [-h] [--json] --config CONFIG --team TEAM --reason REASON --signing-key SIGNING_KEY --output OUTPUT --rollout ROLLOUT --expires YYYY-MM-DD [--keep DIGEST] PROJECT
```

#### dailies policy preview

Check a signed package and count affected local features without applying it.

```text
dailies policy preview [-h] [--json] [--trust PUBLIC_KEY] [--checkpoint ROLLOUT] [--baseline FILE] PROJECT PACKAGE
```

#### dailies policy apply

Install a signed policy for one local project.

```text
dailies policy apply [-h] [--json] [--trust PUBLIC_KEY] [--checkpoint ROLLOUT] [--baseline FILE] PROJECT PACKAGE
```

#### dailies policy status

Show the active rollout and its expiry.

```text
dailies policy status [-h] [--json] PROJECT
```

#### dailies policy history

List accepted rollouts for this project.

```text
dailies policy history [-h] [--json] PROJECT
```

### permissions

Simulate team approval rules without granting access.

```text
dailies permissions [-h] --proposer PROPOSER [--reviewer REVIEWER] [--json] file project change
```

### scheme

Preview workflow bindings, gates and state migrations offline.

```text
dailies scheme [-h] [--repo REPO] [--move FROM TO] [--role ROLE] [--evidence EVIDENCE] [--previous PREVIOUS] [--map OLD NEW] [--json] file project
```

### workflow

Inspect or sign an issue workflow transition.

```text
dailies workflow [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--bind CATALOG | --migrate CATALOG | --approve TO CHECK | --move TO] [--initial INITIAL] [--grants GRANTS] [--repo REPO] [--map OLD NEW] [--reference REFERENCE] [--signing-key SIGNING_KEY] [--expected EXPECTED] FEATURE
```

### sharing

Pause or review outbound publication for the local workspace.

```text
dailies sharing [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--hook NAME] {status,history,pause,resume} [ID]
```

### withdraw

List note IDs or withdraw a note from local history.

```text
dailies withdraw [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] [--status ID | --note ID] FEATURE
```

### withdrawal-checkpoint

Check local withdrawal receipts and print their recovery digest.

```text
dailies withdrawal-checkpoint [-h] [--json]
```

### retirement-checkpoint

Print a recovery digest for local publisher retirements.

```text
dailies retirement-checkpoint [-h] [--save FILE] [--json]
```

### grant-checkpoint

Print a recovery digest for local team grants and blocked recipients.

```text
dailies grant-checkpoint [-h] [--include-streams | --include-outbox] [--save-blocks FILE] [--json]
```

### backup

Back up to a new file or a .backup.vault directory for protected workspaces.

```text
dailies backup [-h] [--include-checkpoints] [--json] file
```

Read the selected database without upgrading it. Choose a new destination. [Before an upgrade](recovery.md#before-an-upgrade).

### restore

Restore a backup to an unused DAILIES_DB path.

```text
dailies restore [-h] [--backup-id ID] [--grant-checkpoint DIGEST] [--recipient-blocks FILE] [--disabled-grant FILE] [--retirement-records FILE] [--retirement-checkpoint DIGEST] [--withdrawal-checkpoint DIGEST] [--json] file
```

The argument is the backup. Set `DAILIES_DB` to a new destination before running this command. [Restore a database](recovery.md#recover-a-real-database).

### storage

Measure local database files and free space. Open only for --breakdown.

```text
dailies storage [-h] [--reserve-mib RESERVE_MIB] [--record-day | --import-day | --breakdown] [--json]
```

### storage-check

Inspect local storage without applying a migration.

```text
dailies storage-check [-h] [--json] [--backup-id ID] [--grant-checkpoint DIGEST]
```

### archive-review

Review holds on a trusted offline archive without modifying it.

```text
dailies archive-review [-h] [--checkpoint FILE] [--demo] [--sequences] [--json] [ARCHIVE]
```

### vault-create

Create a private SQLCipher workspace on macOS or Linux using the OS key service.

```text
dailies vault-create [-h] DIR.vault
```

### vault-import

Convert an offline schema 6 snapshot to a new encrypted archive.

```text
dailies vault-import [-h] [--json] snapshot DIR.backup.vault
```

## Work as a team

### sync

Share chosen projects with teammates through a synced folder.

```text
dailies sync [-h] {status,folder,on,off,run,start,stop,restart} ...
```

### server

Connect projects on a shared server and see what still has to be sent.

```text
dailies server [-h] COMMAND ...
```

## Report and integrate

### report

Write a dashboard snapshot to a new local folder.

```text
dailies report [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] --revision REVISION --output OUTPUT view_id
```

### client-board

Build an offline board from a curated YAML file.

```text
dailies client-board [-h] -o OUTPUT [--receipt PREVIOUS REQUEST | --rehearse] [--json] file
```

### client-feedback

Review offline client notes for a curated board.

```text
dailies client-feedback [-h] [--report REPORT] [--link ISSUE] [--note N] [--accept REVIEW_DIGEST] [--json] file feedback
```

### client-priority

Review or accept a downloaded client priority request.

```text
dailies client-priority [-h] [--accept REVIEW_DIGEST] [-o OUTPUT] [--json] file request
```

### publish

Write a Markdown or HTML snapshot to a local file.

```text
dailies publish [-h] --output OUTPUT [--template TEMPLATE] [--watch] [--interval SECONDS] [--demo] FEATURE
```

### share

Publish selected project summaries to a team folder.

```text
dailies share [-h] --folder FOLDER --project PROJECTS --as OWNER [--roadmap] [--exchange NAME] [--signing-key FILE] [--recipients FILE] [--json]
```

### team-keygen

Create an encrypted-folder recipient key with POSIX ownership checks.

```text
dailies team-keygen [-h] [--json] file
```

### team-checkpoint

Record verified folder revisions in this workspace.

```text
dailies team-checkpoint [-h] --team-folder DIR --team-trust FILE [--recipient-key FILE] [--json]
```

### team-notice-keygen

Create a dedicated ML-DSA-65 retirement authority with POSIX ownership checks and print its fingerprint.

```text
dailies team-notice-keygen [-h] [--json] PRIVATE_FILE
```

### team-notice

Sign a publisher retirement proposal for other receivers.

```text
dailies team-notice [-h] --exchange EXCHANGE --public-key PUBLIC_KEY (--ml-dsa-key FILE | --signing-key FILE) --expires YYYY-MM-DD --output FILE [--json]
```

### team-retire

Preview or permanently retire a publisher on this receiver.

```text
dailies team-retire [-h] --exchange EXCHANGE [--notice FILE] [--authority AUTHORITY] [--public-key PUBLIC_KEY] [--confirm CONFIRM] [--json]
```

### team-grant

Prepare and inspect grants or block a recipient on this publisher.

```text
dailies team-grant [-h] {prepare,block-recipient,inventory,check} ...
```

[Set up one stream](team-dashboard.md#set-up-one-stream)

#### dailies team-grant prepare

Write a new local YAML file for one project and one recipient. Expiry is at the start of the selected UTC date.

```text
dailies team-grant prepare [-h] --project PROJECT --exchange EXCHANGE --signing-key SIGNING_KEY --recipients RECIPIENTS --output OUTPUT [--plan-issue PLAN_ISSUE] --expires YYYY-MM-DD [--allow-pipe] [--json]
```

#### dailies team-grant block-recipient

Preview a permanent block on this publisher. Confirm only after independently verifying both IDs. Existing copies and other publishers are unaffected.

```text
dailies team-grant block-recipient [-h] --recipient-id RECIPIENT_ID [--confirm CONFIRM] [--json]
```

#### dailies team-grant inventory

Find streams for a recipient in one publishing workspace without changing grants.

```text
dailies team-grant inventory [-h] --recipient-id RECIPIENT_ID --grant GRANT [--json]
```

#### dailies team-grant check

Compare the local recipient, grant digest and stored membership without enrolling.

```text
dailies team-grant check [-h] --grant GRANT --recipient-key RECIPIENT_KEY --expect EXPECT [--json]
```

### team-plan

Preview or read a signed issue plan without importing tasks.

```text
dailies team-plan [-h] --grant GRANT [--recipient-key RECIPIENT_KEY] [--expect-pin PIN] [--expect-stream CODE] [--baseline FILE] [--json] {preview,show,compare,pickup}
```

### team-send

Queue and write an encrypted progress batch.

```text
dailies team-send [-h] --grant GRANT --signing-key SIGNING_KEY --recipients RECIPIENTS (--pipe | --folder FOLDER) (--issue ISSUE | --replay REPLAY | --plan DIGEST) [--json]
```

### team-receive

Receive an encrypted progress batch in a protected workspace.

```text
dailies team-receive [-h] --grant GRANT --recipient-key RECIPIENT_KEY [--pipe | --file FILE | --folder FOLDER] [--until CODE] [--timeout SECONDS] [--follow] [--interval INTERVAL] [--json]
```

### team-outbox

Check queued progress files in a local folder without sending.

```text
dailies team-outbox [-h] --grant GRANT --folder FOLDER [--start START] [--json]
```

[Check queued files](team-dashboard.md#check-queued-files)

### team-compare

Compare offline progress positions without sending.

```text
dailies team-compare [-h] --grant GRANT [--recipient-key RECIPIENT_KEY] [--expect CODE] [--json] {publisher,receiver}
```

[Compare offline positions](team-dashboard.md#compare-offline-positions)

### team-suspend

Preview or apply a disabled grant on one offline publisher.

```text
dailies team-suspend [-h] --previous PREVIOUS --grant GRANT [--before-first-send] [--confirm CONFIRM] [--json]
```

[Suspend an offline publisher](team-dashboard.md#suspend-an-offline-publisher)

### team-progress

Inspect latest issue counts in a received progress stream.

```text
dailies team-progress [-h] --grant GRANT --recipient-key RECIPIENT_KEY [--after AFTER | --dependency LOCAL REFERENCE STREAM KEY] [--json]
```

[Inspect received issues](team-dashboard.md#inspect-received-issues)

[Compare a team dependency](team-dashboard.md#compare-a-team-dependency)

### team-dependency

Reuse a confirmed dependency in a receiving vault.

```text
dailies team-dependency [-h] {combined,overview,save,show,forget} ...
```

[Rank dependency impact](team-dashboard.md#rank-dependency-impact)

[Check a saved dashboard](team-dashboard.md#check-a-saved-dashboard)

[Compare multiple publishers](team-dashboard.md#compare-multiple-publishers)

[Group shared dependencies](team-dashboard.md#group-shared-dependencies)

[Reuse a confirmed match](team-dashboard.md#reuse-a-confirmed-match)

#### dailies team-dependency combined

Check 1–50 local issues across 2–16 streams of one exchange. Each shared upstream issue counts once..

```text
dailies team-dependency combined [-h] --grant FILE --recipient-key FILE [--summary] [--json] [--impact] [--dashboard ID] [--revision REVISION] [--user USER] [LOCAL ...]
```

#### dailies team-dependency overview

Group saved requirements for up to 50 distinct local issues. Only fresh reports contribute to totals..

```text
dailies team-dependency overview [-h] [--impact] [--dashboard ID] [--revision REVISION] [--user USER] --grant GRANT --recipient-key RECIPIENT_KEY [--json] [LOCAL ...]
```

#### dailies team-dependency save

Save the selected issue for a private requirement.

```text
dailies team-dependency save [-h] --grant GRANT --recipient-key RECIPIENT_KEY [--json] LOCAL REFERENCE STREAM KEY
```

#### dailies team-dependency show

Read the latest progress for a saved match.

```text
dailies team-dependency show [-h] --grant GRANT --recipient-key RECIPIENT_KEY [--json] LOCAL REFERENCE
```

#### dailies team-dependency forget

Forget only the specified match.

```text
dailies team-dependency forget [-h] --grant GRANT --recipient-key RECIPIENT_KEY [--json] LOCAL REFERENCE STREAM KEY
```

### events

Stream committed events as JSON Lines.

```text
dailies events [-h] [--after AFTER] [--metadata-only] [--follow] [--limit LIMIT] [--kind KIND] [--project PROJECT] [--feature FEATURE]
```

### hook

Deliver events to a named consumer via stdin. Append -- COMMAND.

```text
dailies hook [-h] [--timeout TIMEOUT] [--attempts ATTEMPTS] [--metadata-only] [--follow] [--limit LIMIT] [--kind KIND] [--project PROJECT] [--feature FEATURE] name
```

### receipt

Inspect the last scanned sequence for a named hook.

```text
dailies receipt [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] name
```

### subscription

Manage local pull subscriptions for project changes.

```text
dailies subscription [-h] {audiences,create,list,status,counts,rollup,breakdown,read,ack,revoke-many,revoke} ...
```

[Poll a local subscription](hooks.md#poll-a-local-subscription)

### writer

Permit a trusted local tool to post progress to one issue.

```text
dailies writer [-h] {audiences,list,receipts,create,status,note,revoke} ...
```

[Post a progress note](hooks.md#post-a-progress-note)

### revoke-access

Review selected local grants before revoking them together.

```text
dailies revoke-access [-h] --audience AUDIENCES [--writer WRITER] [--subscription SUBSCRIPTION] [--confirm CONFIRM] [--json]
```

[Review selected grants](hooks.md#revoke-reads-and-writes-together)

### record

Append a namespaced plugin observation.

```text
dailies record [-h] [--json] [--user USER] [--agent AGENT] [--origin ORIGIN] FEATURE topic JSON
```

### observe

Receive one native hook on stdin for local activity.

```text
dailies observe [-h] {claude,opencode,codex,kiro,copilot} {before,after,failure}
```

### hook-status

Check observed tool calls and issue links across all projects.

```text
dailies hook-status [-h] [--hours {1,4,8,24}] [--json]
```
