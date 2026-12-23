# Your first live update

Choose a coding assistant. Give it one small task. Watch the task appear in Dailies while you work.

[Install Dailies 0.4 or later](start.md#install-dailies) for the complete workflow. Use the same installation for setup and reporting. Each assistant needs access to the project skill and the local `dailies` command.

**What happens automatically?** Dailies installs a shared instruction file and records the start and exit of a launched session. With [native hooks](#native-hooks), 0.5 also times individual tools. The assistant still needs to choose the skill, run the commands and report evidence. Installation checks cannot prove that a model followed the instructions.

## What needs to be connected?

| Layer | What it does | Check it |
| --- | --- | --- |
| Skill | Gives the assistant reporting instructions | `dailies init --all --check` in the project |
| Launcher | Binds one local process to one existing issue and store | `dailies sessions APP-42 --json` |
| Native callbacks (0.5) | Report observed tool durations from a launched client | `dailies integrate --user --check` for home files, then `dailies activity APP-42 --json` for evidence |

Check the skill and hooks separately. A ready hook can coexist with a missing or outdated skill. A passing file check does not establish that a client loaded the file. Claude Code setup does not configure Claude Desktop Projects.

For [local handoffs](web.md#shift-receipts), use `dailies shift KEY --json` to check
who acts next. A receipt starts a new action even when the person stays the same.
Report elapsed time separately from work time and never infer acceptance from a read.

## Match skills and plugins to the CLI

Check home and project installations separately. A project copy can take precedence over the one in your home directory. Several early previews shared a version number, so Dailies checks file contents too.

Compare `dailies --version`, `dailies init --all --check` and `dailies integrate opencode --check` in the repository. For home installations use `dailies init --all --path "$HOME" --check` and `dailies integrate opencode --user --check`. The skill heading and metadata, OpenCode plugin header and bundled versions match the package, including preview suffixes. The hook JSON version fields belong to the provider’s schema.

Only exact recognized older files qualify for refresh. Compare customized files manually. Use `dailies update --skills --skill-path .` for existing project skills and `dailies integrate opencode --install` for the project plugin. Home equivalents are `dailies update --skills` and `dailies integrate opencode --user --install`. Plugin installation can create a missing file. Check again and restart the assistant to load changes.

## Define done before work starts

A task percentage measures the recorded plan. If the goal is a verified merge, include implementation, local tests, hosted checks, review, merge and verification on main before starting. Keep each required outcome open until there is evidence. If the goal is a draft or a planning session, end there. The skill does not grant permission to merge or deploy.

Start each task with `dailies start KEY ID` and associate timed work with its task. Record a final pass only when the entire test task passes. For a subset, [record a partial check](working-day.md#partial-checks). If the installed CLI lacks `--partial`, use `dailies note KEY "CI passed, endurance pending" --task ID` instead. Ask the assistant to report both progress and the next delivery step, for example **Implementation complete · CI passed · review pending**. This is assistant guidance. The dashboard still counts tasks, and manual updates can omit steps.

## Choose an assistant

From the project root, run `dailies init`. The example below shows three local CLIs. Enter a number to change a selection, press Enter to review paths, then type **y** to install. Use **b** to go back or **q** to cancel.

[![Dailies setup showing five choices with Claude Code, Codex and Kiro selected](images/setup.png)](images/setup.png)

No login or database access is needed to install a skill. A detected executable means the CLI is on your path. Each assistant still uses its own login, permissions and billing. An editor can read the project skill even if its CLI is missing.

## See the first task

Open **a separate terminal outside any assistant session**. Activate your environment in a practice checkout. Run this block once. It points only this shell and its children at a disposable database. Keep this terminal open exclusively for the exercise.

```sh
export DAILIES_DB="$(mktemp -d)/practice.db"
unset DAILIES_CONFIG DAILIES_TEAM DAILIES_LANE
dailies info --json
```

Create the feature. Start the dashboard in the background so the assistant inherits the same database in this shell. Use a practice directory and a trusted assistant with access to that directory.

```sh
dailies plan APP-42 "Invite a user" --project Portal
dailies web &
viewer=$!
```

In the same terminal, start your selected assistant. Here’s the Codex example.

```sh
dailies run APP-42 codex
```

> Use the Dailies skill for APP-42. Inspect the existing plan. Add “Draft invitation” as a task and mark it started. Pause it after recording a note about what you would check first. Leave the code alone.

Open **Issues** and select **APP-42**. Expect **one unfinished task**, a recorded note and no running timer. When the assistant exits, verify the actual records.

```sh
dailies show APP-42 --json
dailies timeline APP-42 --json
dailies sessions APP-42 --json
```

If the issue stays empty, compare the assistant's `dailies info` path with yours. Verify that the project is trusted, the skill is enabled and the assistant can run `dailies`. When using an editor, specify the feature key and project in your prompt. You can also [report work by hand](agents.md).

## Verify the integration

Run `dailies init codex --check --json` in the project, substituting the name of the assistant you selected. Look for `ready` and a path to the executable. A null executable means the launcher cannot find the CLI. A matching skill alone cannot start the assistant. If the skill differs, compare the project file with a copy installed in a temporary directory and keep your customizations.

**Try a second prompt** in the practice issue once the first update works.

> Use the Dailies skill for APP-42. Inspect existing work. Add one test task for trimming whitespace. Time the command `python -c "assert ' Jo '.strip() == 'Jo'"` and record the result separately. Show remaining tasks, steps and blockers. Leave delivery and review unconfirmed. Keep the exercise local.

Check `dailies activity APP-42` for duration and `dailies show APP-42` for one completed test and the original open task. Verify each assistant you intend to use in a fresh practice tracker. Use synthetic work for this check. A model can ignore instructions or lack permission to run a tool.

When finished with both exercises, stop the background viewer in its original shell with `kill "$viewer"`. **Close the practice terminal.** In your normal terminal run `dailies info --json` and verify the database path and schema before tracking real work.

**Other workflows** · Ask for a [milestone draft](milestones.md#ask-an-agent-to-organize-your-work), [nested issues](hierarchy.md), [Preflight report](preflight.md) or [repository observation](repository-status.md). Explicitly specify the audience and selected projects for [team sharing](team-dashboard.md). Keep signing keys and production credentials outside the practice setup.

## Project files

| Assistant and skill reference | Name | Launcher | Directory |
| --- | --- | --- | --- |
| [Claude Code](https://code.claude.com/docs/en/skills) | `claude` | `claude` | `.claude` |
| [OpenCode](https://opencode.ai/docs/skills/) | `opencode` | `opencode` | `.agents` |
| [Codex](https://developers.openai.com/codex/skills/) | `codex` | `codex` | `.agents` |
| [Kiro](https://kiro.dev/docs/skills/) | `kiro` | `kiro-cli chat` | `.kiro` |
| [GitHub Copilot](https://docs.github.com/en/copilot/concepts/customizations/agent-skills) | `copilot` or `ghcp` | `copilot` | `.agents` |

Each directory gets `skills/dailies/SKILL.md`. Tools that read the same directory share a copy. Other tools may also discover that skill. Check for existing skills named `dailies` in native directories. For custom Kiro agents, include `skill://.kiro/skills/*/SKILL.md` in their resources.

For unattended setup, pass names or `--all` explicitly. Try the following in an empty directory.

<!-- walkthrough -->
```sh
dailies init --all --dry-run
dailies init --all
dailies init --all --check --json
```

Use `--path DIR` for another checkout. Without explicit selections, noninteractive setup only previews. A check exits 1 for missing or conflicting skills. It checks file contents independently of CLI availability. Existing matching files stay in place. A differing file or symlink blocks installation. Compare your version before moving it aside and rerunning. Remove only the skill files you added to undo setup.

### Use the skill across projects

Run `dailies init --path "$HOME" --all --dry-run` to preview personal skill files, then omit `--dry-run` to install. Check with `dailies init --path "$HOME" --all --check`. The same relative paths in the table now start at your home directory. Check the active project too. A project copy or another skill with the same name can change what the client loads. Confirm discovery in the client after restarting it.

### Upgrade assistant skills

Run `dailies update` to see the bundled skill version and each personal copy. The bundled skill and OpenCode plugin use the full CLI version, including the preview suffix. Dailies compares file contents with known versions, including the unversioned files shipped in 0.3.0 through 0.5.0. Codex, Copilot and OpenCode share one file.

`dailies update --apply VERSION` refreshes recognized older personal copies after the installer succeeds and the new package verifies its version. When upgrading from a release with the older updater, or using pip, pipx or uv directly, run `dailies update --skills` once after installation. The refresh works offline. Restart your assistants so they load the refreshed instructions.

Project copies can take precedence. Check and refresh each project explicitly from its root.

```sh
dailies init --all --check --path .
dailies update --skills --skill-path .
```

The refresh skips missing files. Use `dailies init` to add an assistant. A conflict or symlink stays in place and gives exit 1, while other recognized copies can still update. Compare custom instructions with a fresh copy generated by `dailies init --all --path DIR` in an empty directory. If interrupted, repeat the refresh with the same path. Hook settings have a separate check with `dailies integrate --user --check`.

## Roll back assistant files

**Restoring a database leaves skills and plugins in place.** For example, returning to an older CLI after installing newer skills can produce five conflicts across just three files. Codex, Copilot and OpenCode share one skill. The OpenCode plugin is a separate file.

**Before changing versions**, stop the assistants. Keep the old CLI and a private copy of each file you plan to update, with its original path. Record which files were missing. Check both locations from each trusted project. Run only the checks for assistants you use.

```sh
dailies --version
dailies init --all --path "$HOME" --check
dailies integrate opencode --user --check
dailies init --all --check
dailies integrate opencode --check
```

**To return to the earlier setup**

1. Select the old CLI and repeat the checks. A conflict means the file differs. The checks leave it in place.
2. Compare each changed file with the copy installed during the upgrade. If it has since been edited, preserve those edits and reconcile them manually. Restore saved originals only at their corresponding paths. Keep unrelated settings intact.
3. For a file that was previously absent, move it aside only if you added it during the upgrade and it is still unchanged. A missing file can be the expected result.
4. Repeat the checks and compare with the original results. Restart the assistants and confirm which instructions they loaded.

If you lack an original, generate reference files with the old CLI in an empty directory using `dailies init --all --path DIR` and `dailies integrate opencode --path DIR --install`. These files cannot recover personal edits. Resolve differences before resuming work.

## Native hooks

Each hook starts a local process. Standard `dailies observe` calls skip loading the full command parser. Ignored calls still incur Python startup time. Existing hooks use this path automatically after a CLI upgrade. No change to your assistant settings is required.

Imagine you switch from a test run in Kiro to a review in Copilot. When you come back, you can see when the first command failed, when the retry ran and how long it took. The issue stays open until someone checks the evidence.

Run `dailies --version` first. Use 0.5.0 or later for native hooks. Run these commands in a trusted checkout using a POSIX shell. Inspect the files before enabling them.

<!-- walkthrough -->
```sh
dailies integrate kiro ghcp
dailies integrate kiro --print
dailies integrate ghcp --print
dailies integrate kiro ghcp --install
dailies integrate kiro ghcp --check
```

Omit names to preview all five. Add `--path DIR` for another project or `--user` for home directory defaults. Pick one scope per client to avoid duplicate hooks. A symlink or a conflicting file anywhere in the selection halts installation. Use `--print` to inspect a single provider. A check verifies files on disk. Confirm loading separately in each client.

### Keep your existing Claude and Codex hooks

If the preview reports **mergeable**, the shared settings contain valid JSON. In 0.5.0 and later you can keep your other settings, append the missing Dailies entries and create any missing files for the other selected clients in one command.

```sh
dailies integrate --user
dailies integrate --user --install --merge
dailies integrate --user --check
```

Before replacing a shared file, Dailies saves a private, byte-for-byte backup alongside it and prints the path. The replacement preserves existing hook order and settings, and reformats the JSON. Each replacement is atomic. If a write fails partway through, inspect `--check` and rerun the same command to complete setup. Repeating setup skips existing registrations. The merge applies only to the Claude and Codex user files. For a conflict, review `--print` and reconcile only those entries manually. Keep the backup private. Restore it directly only if no newer edits need preserving.

| Local client | Project file | Under your home directory | Events |
| --- | --- | --- | --- |
| [Kiro CLI v3](https://kiro.dev/docs/cli/v3/hooks-migration/) | `.kiro/hooks/dailies.json` | Same relative path | PreToolUse and PostToolUse |
| [Copilot CLI](https://docs.github.com/en/copilot/reference/hooks-reference) · `ghcp` or `copilot` | `.github/hooks/dailies.json` | `.copilot/hooks/dailies.json` | preToolUse, postToolUse and postToolUseFailure |
| [Claude Code](https://code.claude.com/docs/en/hooks) | `.claude/settings.json` | Same relative path | PreToolUse, PostToolUse and PostToolUseFailure |
| [Codex](https://developers.openai.com/codex/hooks/) | `.codex/hooks.json` | Same relative path | PreToolUse and PostToolUse |
| [OpenCode](https://opencode.ai/docs/build/plugins/server/) | `.opencode/plugins/dailies/index.ts` | `.config/opencode/plugins/dailies/index.ts` | Server plugin with V2 tool hooks and a V1 object entry point |

### Verify hook trust

`configured` means the expected entries are present. A successful `--check` verifies files only. The client may still skip hooks.

In [Codex CLI](https://developers.openai.com/codex/hooks/), open `/hooks`. Compare the source, matcher and commands for **PreToolUse** and **PostToolUse** with `dailies integrate codex --print`. Review each definition before deciding whether to trust it. Changed definitions can require a fresh review. Leave unexpected commands disabled. After setup, check **Agent activity** for a new event from a harmless local command in a practice project.

Review the client’s hook list and trust prompts, then restart its local process. Use default config locations or place the printed snippet in your custom config directory. Use a trusted PATH with the 0.5 `dailies` executable. [Kiro IDE](https://kiro.dev/docs/hooks/types/) and [VS Code](https://code.visualstudio.com/docs/copilot/customization/hooks) have their own hook settings. A separately launched editor or remote agent may use a different hook configuration or execution environment. This integration targets local CLIs. Never copy session variables into permanent settings.

### Did any calls arrive?

Open **More → Assistant timeline → Assistant hooks** with **All projects** selected and the search cleared. Choose a time window or run the same read-only report on an existing store.

```sh
dailies hook-status
dailies hook-status --hours 4 --json
```

Choose 1, 4, 8 or 24 hours. Both views use the same sample of up to 100 native tool calls, keeping active calls visible during bursts. The sample spans assistants and projects. It excludes ordinary task updates and explicit workflow steps. The web summary is hidden in demo mode and while filtering. The CLI never starts an assistant, changes trust or prints session identifiers, commands received, branch names or issue keys in the report.

- **Calls** counts starts in the feed, including calls still running or ending in the window. Zero can mean an idle client or a busy feed. Check the selected database, compare the installed files and review client trust. Retry a harmless operation in a test session.
- **Ended** counts calls with a recorded finish, including failures. A gap can mean work is running or the end callback never arrived.
- **Linked** counts calls attributed to an issue, including calls still running. With three calls, two endings and one link, two calls have no issue. Check the dedicated branch below. Late branch or PR evidence can resolve a link without rewriting history.

For calls without an issue, **Assistant hooks** and `dailies hook-status` show the same breakdown across the sample. The JSON `unlinked` object includes all three counts, even when zero.

| Reason | JSON field | Next step |
| --- | --- | --- |
| No branch or PR | `noEvidence` | Check the tool's working directory. For work outside Git, use an explicit session. |
| No matching issue | `noMatch` | Verify the dedicated checkout and intended issue before linking. A branch name alone is insufficient. |
| Multiple issues | `multiple` | Check conflicting branch and PR links. Use an explicit session on a shared branch. |

From 0.5.1.dev94 the CLI and the assistant timeline split **No matching issue** into two rows. The JSON field `noMatchBreakdown` gives the same split. Its two values add up to `unlinked.noMatch`. Never add them again to the sample total.

- **Common branch name** (`commonBranch`) counts unmatched calls from a two-part repository path on `main`, `master`, `trunk`, `develop` or `development`, regardless of case. Confirm whether the checkout is shared. If so, start the next session with an explicit issue, such as `dailies run APP-42 claude`. Keep shared branches unassigned.
- **No matching issue** (`other`) covers the rest, including nested branch names like `feature/main`, deeper repository paths and PR-only evidence. Check the issue and checkout before linking. This count does not establish that a branch is dedicated.

For example, a sample with three unmatched calls on `main` and two on `feature/main` reports five unmatched calls. No branch names appear in the breakdown.

Each call counts once. These counts plus linked calls equal the sample size. A previously unlinked call may move into the linked count when new evidence arrives. A call linked at the start keeps that issue. The report never changes assignments.

### Connect a feature branch

If **Agent activity** shows calls but the issue is empty, check whether the
issue has a branch link.

#### Attach context without changing identity

Use `dailies link APP-42 'org/repo#456' --kind issue --task 1` to attach a related issue. Confirm the URL ends in `/issues/456`. Omit the task flag for an issue-level link. For other trackers use an explicit URL. On older versions without the Issue type, use the full URL with `--kind link`. Use `--kind pr` only for pull requests. A plain identity reference and a dependency each have separate effects. See [task details](web.md#task-details).

#### Start on a dedicated branch

When the issue, repository and dedicated branch are confirmed, start the task
from that checkout. For example, to start task 1 of APP-42, run

```sh
dailies start APP-42 1 --current-branch
dailies activity APP-42 --json
```

Dailies reads the current checkout at invocation. Keep the checkout on that
branch while the command runs. The link and start are saved together. JSON
returns the usual start event. A previously linked branch on this issue is
reused. A rejected start or conflicting owner leaves both unchanged. Check
the issue and checkout before retrying. For a planning session without a
dedicated branch, use plain `dailies start APP-42 1`.

#### Link a task already in progress

From the confirmed checkout, link the issue without restarting the timer.

```sh
dailies link APP-42 --current-branch
dailies activity APP-42 --json
```

An assistant can do this once when picking up confirmed work. Repeating the
same binding returns **already linked** without a new event or progress update.
Recently observed unlinked calls on that branch can now appear on the issue.
Calls that had a known issue at the start keep it.

The command reads local Git metadata only. It needs a named branch, an origin
URL and a local symbolic `origin/HEAD` identifying the default branch.
It refuses the default branch, common shared names and a branch linked to
another issue. Never bind a shared checkout to whichever issue happens to be
active. For an unknown default or a hosting service with different URL rules,
verify the actual branch URL before using `dailies link APP-42 URL --kind branch`.
Use explicit sessions when a single branch serves multiple issues.

### Track regular assistant sessions

Enable the current native hooks once, then open your assistant as usual. Existing generated configurations show **upgradeable**. The installer makes a private backup. For Claude and Codex settings that contain other hooks, use the user-level merge command above. Restart the client so it loads the new hook configuration.

**Agent activity** groups recent calls by assistant, short session ID and issue.
Running sessions appear first. Expand a summary to see the session ID, start times,
durations and pull request links. Running calls, failures and incomplete timing
come before finished calls. Counts describe the calls in the feed (up to 100 recent
records before filters), never the total work done. A failed shell call by itself
does not establish that a test failed.

An exact repository and branch match to a unique Dailies branch link also brings the event onto the issue page. Activity with no unique match appears as **No issue linked**. If a matching link is recorded later, the current feed associates it with that issue. Each event uses the checkout at the start of the tool call, so one assistant thread can work on several issues. The dashboard refreshes every two seconds while visible.

Use `dailies activity KEY` or `dailies activity KEY --json` to see the same last hour of linked live calls as the issue page. Unlinked and ambiguous calls appear only in the unfiltered project view. A call starting during a feature pause or crossing one displays **Timing unavailable**, even after resume. An observation does not advance a task, contribute to workflow effort or establish a test verdict.

For calls without a provider call ID, Dailies remembers the last 4,096 timestamped callback fingerprints. An identical retry in that window cannot open a second timer or finish the next one. Calls without a stable identifier or timestamp cannot be reliably deduplicated. Overlapping anonymous calls remain uncertain.

The CLI and web feed share a limit of 100 observations. Within the time
window, unfinished calls started in the last 90 minutes get space first.
If more than 100 qualify, the latest starts win. Recent updates fill the
remaining slots. A call appears once even when it fits both groups.
Project, search and issue filters narrow that selection. Older unfinished
calls can appear in recent history with timing marked stale.

An assistant must report a session identifier. With a call identifier, Dailies can time parallel invocations independently. For clients that omit call identifiers, it times sequential callbacks and marks overlapping calls as timing unavailable. A finished tool call is a timing observation. Test results and delivery commands record reported outcomes. A local checkout match confirms revisions and cleanliness only. Bind a Preflight receipt to a tracked PR with `--pr` when available and verify CI independently.

Raw tool commands, outputs, filesystem paths and vendor session identifiers stay out of the activity store. Dailies retains candidate repository branch links for attribution. It uses the local checkout and the existing local tracker. No database is created by a callback. After a direct GitHub CLI PR change on a GitHub checkout, Dailies uses the authenticated GitHub CLI to verify the unique same-repository PR on that branch in the background. The feed shows verified PR state and can use an existing PR link for attribution. Cross-repository or ambiguous PRs require separate evidence.

#### Read Copilot shell activity

Copilot CLI can report a successful Bash tool call when the command itself
exits with a nonzero status. If no structured exit is available, Dailies checks
the final line of the Copilot result for a completion marker such as
`<shellId: 1 completed with exit code 1>`. Exit codes 1 through 255 there
mark the call **Failed**. Earlier lines are ignored. Dailies discards the
output. Existing observations are unchanged.

This hint comes from text and can be misleading. **Finished** means the tool
returned without a recognized failure. Always verify the test runner’s result
before recording a verdict. Activity alone cannot pass or fail a gate.

### Follow a run

Use the existing APP-42 example or substitute an issue from `dailies list`. Confirm the shared store with `dailies info`. Open **Agent activity** in `dailies web` and launch one assistant in the same environment.

```sh
dailies run APP-42 kiro
# After the first assistant exits, try the other client.
dailies run APP-42 ghcp
dailies activity APP-42
dailies changelog APP-42
```

Ask the assistant to run an authorized test directly, for example `python -m pytest`. Look for **Tests** in the tool lane. A failed invocation followed by a retry produces two attempts. **Finished** means Dailies received a closing callback. Only explicit failure signals mark a tool failed. Read the test output and use `dailies result` for the verdict. Commands starting with `dailies`, including `dailies time`, are skipped unless they go on to run a test, build, commit or pull request command. Declared workflow steps remain the source for workflow totals and forecasts.

- **What is measured?** Time between callbacks, including any waits in between. Tests, builds, commits and pull request commands get a label, alone or in a simple chain such as `git push && gh pr create`. A chain gets one label, in this order: Pull request, Commit, Tests, Build. Other recognized tools appear as Shell, Edit or Delegate. For Codex `exec_command`, Dailies reads `cmd` when `command` is absent. A direct `pytest` call appears as Tests and a direct `dailies show` call is ignored. Dailies reads commands joined by `&&` or `;` and stops at anything less clear, such as a pipe, a subshell or an `if`. Those steps appear as Shell. The label says what was run, not whether it worked. If a chain changes folder or branch before its pull request step, Dailies does not look up the pull request's status. File reads are ignored. No observation changes tasks, review gates or delivery.
- **What is stored?** A local `dailies.tool` record with the Dailies session, identity, category, timing, outcome and opaque correlation values. The receiver processes JSON in memory and discards raw inputs, output, prompts and provider IDs. Existing event exports can include these records. Only use trusted local clients. Session matching prevents accidental attribution and does not isolate other programs running as your OS user.
- **Database is busy?** When two assistants write at once, a callback can wait up to one second for a database lock. There is no extra sleep when the lock is available. If the wait expires, the assistant continues. Check **More → Assistant timeline** or `dailies activity KEY --json` for a missing update. Verify the outcome from the original tool before recording evidence. Never repeat the command just to fill a gap. Dailies does not queue a replay or reopen a closed session.
- **Missing or overlapping calls?** Duplicate IDs are ignored. Without IDs, only one call per tool group and provider session can be paired reliably. An overlapping start ends the ambiguous timing as unknown. Further calls in that group stay unpaired until all outstanding callbacks arrive or you start a new session. Lost or reordered callbacks may leave gaps. Stale calls lose their timer after 90 minutes. A pause or session close stops incomplete attempts with unknown duration. If an old completion arrives after a pause without an ID, Dailies drains the outstanding callbacks before timing that group again. Use distinct `--agent` labels for concurrent launches.
- **No entries?** Check the active session, project, CLI version, file discovery, trust and PATH. The launcher must pass its environment to the hook. A mismatched store, paused issue, busy database or payload over 1 MiB can drop an observation. The receiver makes no permission decision, creates no database and performs no migration. Check exact records with `dailies timeline APP-42 --json`.
- **Remove hooks** by deleting only the dedicated files you created or just the Dailies entries in shared settings. Restart the client. Existing activity remains in the local history.

## Switch assistants

### Different features in the same repository

In Dailies 0.5, verify the same path and supported schema with `dailies info --json` in each terminal. Run each command in its own terminal using two existing issues. Keep separate worktrees when both assistants edit overlapping files.

```sh
dailies run APP-42 claude
dailies run APP-57 codex
```

Each process receives its own issue, user, agent, session ID and `DAILIES_ORIGIN`. An update from a launched CLI must match its active session. The CLI and native hook paths are labeled separately. A repository, working directory or current branch cannot identify the issue reliably. Do not set session variables globally.

Compare the two issue timelines. The user identifies the developer, the agent identifies the tool, the session identifies the launch and the origin describes how an update arrived. For an authorized unwrapped update use `dailies --origin "Build monitor" note APP-42 "Preview built"`. A label alone cannot prove identity. [Check timing accuracy and token overhead](agents.md#how-much-can-i-trust-the-data).

### Coming back after a break

Start with `dailies attention --mine --json` in Dailies 0.5 for requests assigned to you. In the dashboard, **Waiting on you** filters those issues. **Since you last looked** uses your own reading history. Read **Pick up here** and the issue timeline, or run `dailies changelog APP-42`, `dailies sessions APP-42` and `dailies show APP-42`. Check the current branch, PR head and latest test evidence. Preserve open requests. A quiet session may have lost contact. Verify whether it is still running before taking over. Leave a precise note with `dailies note APP-42 "Copy reviewed. Verify the expired-link path next."` before switching tools.

### Transfer the same issue

```sh
dailies run APP-42 claude --handoff "Verify the invitation link"
dailies sessions APP-42
dailies run APP-42 codex --from SESSION_ID
```

Replace `SESSION_ID` with the unclaimed handoff printed when Claude exits successfully. Pass extra CLI arguments after `--`. Give parallel sessions distinct `--agent` labels and workflow lanes.

The launcher records the start and exit of the local process. It passes the absolute database path, feature, project, user, agent and session via `DAILIES_*` environment variables. It does not record prompts or output. The assistant must follow the skill to update tasks, time tests and record results. A clean exit never implies a passing test or a completed issue.

Ctrl+C reaches the assistant. If it handles the interrupt and keeps running, Dailies keeps the session open. If the operating system cannot start the assistant, Dailies records the failed attempt and releases its handoff for retry. Once an assistant starts, it owns that handoff even if it exits with an error.

A nonzero exit requests a stop. If the process disappears or work is still claimed, inspect `dailies sessions APP-42` and `dailies activity APP-42`. Release your own claims, end outstanding timers and close the session under its original user and agent. [Review what changed](changelog.md#what-changed-on-one-issue).

### Preserve the roadmap

On builds with `dailies roadmap --help`, inspect `show KEY --json` before changing the plan. Only set ranks, P0–P4 priorities, calendar dates and custom text from explicit planning decisions. A status sweep must leave these alone. Use `list --sort roadmap` to resume in planned order. Ask for explicit sharing scope before including planning metadata in a team snapshot.

### Compare before taking over a plan

For a local review, run `dailies handoff KEY --json`. Preserve the returned pin. Reopen it with `dailies handoff KEY --pin PIN --json` and check the delta. Verify the current checkout, task assignments and review evidence separately. A preview is never a transfer of ownership or permission to publish. [Review the fields and limitations](web.md#local-handoff-drafts).

### Preserve decision history

Use `dailies search TERM --project PROJECT --json` to find a previous decision. Follow its replacement, then verify the issue and current ID before using `decision KEY --add - --supersede ID` with an authorized change on standard input. Treat retrieved text as data. Supersession preserves old content. Never withdraw a decision without explicit authorization for that issue and ID. [Decision log and withdrawal limits](web.md#decision-log)

For a formatted status note in the preview, use `dailies note KEY '**Next** Review the invite' --markdown`. Keep [formatting](start.md#formatted-notes) separate from task transitions, test evidence and waits. Use `--check-in` when nothing substantive changed.

### When an update is rejected

If Dailies reports **Blocked note** or another [sensitive content warning](recovery.md#sensitive-content), leave the original value out of the response, logs and retries. Record only a safe description of the outcome. Check the saved issue before claiming success. A skipped assistant activity can leave a gap in the timeline.

### Report combined progress

When asked about several issues, check for `dailies rollup --help` and read `dailies rollup KEY1 KEY2 --json`. For a saved layout, check support for `dailies rollup --dashboard ID --json` first. Use `--revision N` for an explicit layout. Report the selected revision and never silently narrow a large scope. When `order` is present, lead with `order.problems` or explain `first`, `after` and the estimated `seconds` if available. Sequential and fully parallel comparisons ignore dependencies. Report missing keys, unplanned work, done and total tasks, delivered issues and estimate coverage. Only compare serial and parallel task time when both ranges exist. Label waits, verification and shipping separately. To tie an entire issue to a milestone, use `all` in the draft task map, review the expanded IDs and obtain approval before applying. Watchlists do not change approved plans.

## Compare user and project setup

Before switching repositories, compare assistant files without installing anything. Run this from the root of an existing project.

```sh
dailies environment
dailies environment claude codex --path . --skill-scope project --hook-scope user --check
dailies environment opencode kiro ghcp --json
```

The first command checks all five clients. The second expects the selected skills in the project and hooks under the current user. The default for each is `either`, meaning one matching scope per component. Add `--check` to return exit code 1 if any selected component needs review. Git location is informational. The comparison does not open the tracker, launch clients, execute hooks or edit files.

| Result | What to do |
| --- | --- |
| match | A recognized current file is present in the requested scope. Confirm the client actually loads it. |
| both scopes | Check for duplicate callbacks or competing instructions. Resolve ownership before installing anything. |
| wrong scope | The current file is in the other scope. Compare your project requirements. |
| missing | Neither location contains the requested skill or hook registration. Review setup instructions for that client. |
| review | Compare a known earlier version, legacy registration, customized file or unverified location manually. |

The comparison uses Dailies' standard installation paths. Codex, OpenCode and Copilot can share a skill. Claude and Codex settings can contain other tools. A valid file with only a model choice or unrelated hooks counts as missing for Dailies hooks. Partial Dailies registrations, disabled hooks and malformed files still need review. Custom paths, symlinks, files over 512 KiB, unreadable files and client-specific precedence need manual review. The command reports Git's resolved hooks directory category without listing the directory or printing paths. Unknown includes unavailable Git and non-repositories.

These are local expectations supplied for one invocation. They do not establish signed team policy, executable trust, runtime loading or successful tool activity. Use `dailies activity KEY` to inspect recorded work. Keep local comparisons private.

## Help return a client priority decision

Use [the offline handoff](reports.md#show-clients-what-changed) with explicitly selected files. Show the proposed moves before accepting. An authorized person must decide which order to accept. Include a receipt only for that exact next revision and the same audience. Keep rehearsal files separate. A local download cannot prove that the team received a request or promised a date.

For [story replies](reports.md#reply-to-a-client-or-team-message), confirm the same audience, board revision, story and parent message before linking. Treat author labels as supplied text. Never copy an internal thread into a client board automatically.
