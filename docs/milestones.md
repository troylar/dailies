# Project milestones

Organize work across issues by the outcomes you want to demonstrate. Keep your original task trees, timers and delivery history intact.

## Inspect a milestone plan

Use `dailies milestones diff Portal` to review changes, `dailies milestones export Portal` to print YAML or `dailies milestones watch Portal` to follow progress. From 0.5.1.dev93 these commands open an existing database read-only. They require a matching schema and leave missing databases absent.

Keep your rollback backup untouched. Use a disposable copy for inspection, especially with older clients. Saving a draft, applying a plan and publishing HTML are separate operations.

## Check issue delivery

In **Projects**, choose a project and select one or more milestones. Choose **No stages** to find issues whose delivery is unknown, **Pending** for unfinished stages or **Delivered** for completed stages. Open a row to see Delivery. Browser Back restores your selection.

```sh
dailies milestones show --demo --release profile --delivery unknown
```

![Three issues with no delivery stages in the selected milestones](images/web-release-issues.png)

Repeat `--release ID` to combine milestones. Use `--delivery pending` or `--delivery delivered` for the other lists. Add `--page 2` to move through 20 issues at a time. An empty list can mean a selected ID is missing, so check the scope first. If results shrink, the last available page opens.

Each issue appears once. Task counts include only the selected milestones, while stages cover the entire issue. Confirm release approval separately.

## Try the live view

```sh
dailies milestones watch --demo
```

[![Portal at 60 percent with three milestones. Profile ready has three of five tasks complete, a running test and a wait for an inbox.](images/milestones.png)](images/milestones.png)

**First sign-in** has all three tasks complete. **Profile ready** covers work in three features. Its remaining tasks are a test in progress and a blocked email check. **Pilot handoff** has two open tasks.

Use **Tab** or the **arrow keys** to change milestones, **j/k** to scroll and **q** to exit. In a pipe the command prints one snapshot. The demo uses a separate in-memory project. Use `dailies milestones show --demo --json` for the same data in a script.

## Follow an issue to a milestone

Run `dailies show KEY` to see how many tasks **this issue** contributes to each approved milestone. Copy the command beneath a milestone to see **all contributing issues**. Use any listed issue key with `dailies show KEY` to return to its tasks. These counts describe task completion. Check delivery separately.

Try the middle step without opening your database.

```sh
dailies milestones show --demo --milestone profile
```

Profile ready has three of five tasks complete across API-24, QA-12 and WEB-14. Omit `--milestone` for the full project. Use `--milestone unassigned` to find work outside the plan.

For scripts, `dailies show KEY --json` includes a `milestones` array when a plan is approved. Each entry has `id`, `name`, `done` and `total`. A null ID means unassigned. With `--milestone ID --json`, the project command returns `project`, `approved`, `base`, `at` and a single `milestone` object. An unknown ID returns an error. Draft changes stay private to draft review until approved.

## Ask an agent to organize your work

Give any coding agent with local CLI access this instruction. Replace Portal with your project name.

> Read the Portal backlog with `dailies milestones show Portal --json`. Export the current plan with `dailies milestones export Portal`. Propose milestones around outcomes a customer can demonstrate. Give each one a clear success condition. Keep existing IDs, map each leaf task once and flag work you cannot place. Save the YAML, run `dailies milestones draft Portal --from plan.yaml --agent planner` and show me the diff. Wait for my approval before applying that exact revision.

A tool can create tasks first with `dailies plan` and `dailies add`. The CLI stores the proposal and checks the task references. Your chosen agent writes the plan. Dailies itself makes no model calls.

## Build a plan from scratch

Run the walkthrough from the repository root in a fresh, activated shell. Work here uses a temporary database. For real projects, use your regular database and the task IDs it returns.

<!-- walkthrough -->
```sh
export DAILIES_DB="$(mktemp -d)/milestone-demo.db"
unset DAILIES_CONFIG DAILIES_TEAM
dailies plan WEB-14 "Profile editor" --project Portal
dailies add WEB-14 "Save profile" --group "Profile form"
dailies add WEB-14 "Write welcome guide"
dailies plan API-24 "Email changes" --project Portal
dailies add API-24 "Verify new email" --test
dailies milestones show Portal
```

The first feature has a local task group called **Profile form** with ID 1. Its child has ID 2. The second feature has its own ID 1. The pair of feature key and leaf ID uniquely identifies the work. Before you approve any plan all three leaves appear under **Unassigned**.

### Describe the outcomes

The included `examples/milestones.yaml` assigns two tasks from different features to the same outcome.

```yaml
version: 1
project: Portal
milestones:
  - id: profile
    name: Profile ready
    goal: A pilot customer can save a profile and verify their email.
    tasks:
      WEB-14: [2]
      API-24: [1]
  - id: handoff
    name: Pilot handoff
    goal: The pilot team has a welcome guide.
    tasks:
      WEB-14: [3]
```

Use a stable lowercase ID starting with a letter. Use letters, digits, underscores and hyphens, up to 64 characters. Give each milestone a unique name. List goals in the order you want to see them. Use `tasks: {}` to outline a future milestone with no tasks.

### Compare release plans

Preview the YAML against the approved assignments before saving anything.

<!-- walkthrough -->
```sh
dailies milestones compare Portal --from examples/milestones.yaml
dailies milestones compare Portal --from examples/milestones.yaml --release profile --json
```

Before the first approval, the example moves three unassigned tasks into
two milestones. Filter to **Profile ready** to see just the two tasks entering
that milestone. The unassigned line always covers the entire project.

**Why did progress change?** Say one of two tasks is done. Adding two tasks
that were already finished changes the display from 50% to 75%. One task
remains in either plan. Both columns use the same current task statuses.

![Three issues with no delivery stages in the selected milestones](images/web-release-issues.png)

Repeat `--release ID` to combine milestones. Without a filter the comparison
includes every named milestone, including planning buckets. New and removed
milestones stay visible. Tasks moved between selected milestones count once.
An empty group or an approved group with retired task references shows a
dash instead of a percentage. Tasks added since the export count where they
would after approval. If the approved plan changed since the export, export it again. Comparison creates no draft and grants no approval.

JSON includes `approved`, `before`, `proposed`, `entered`, `exited`, `moved`,
`milestones` and project-wide `unassigned` totals. Use `entered.done` to explain
completed work entering scope. The summary omits individual task notes.
Use the draft diff below to review exact moves, order and success conditions.

<a id="compare-a-plan-in-portfolio"></a>

### Compare a plan in Projects

Open a local project in **Projects** and choose **Compare plan** on the release roadmap.
Select milestones first to narrow the comparison, or clear the selection for all milestones.
Choose an exported YAML proposal up to 1 MiB. The local server checks its contents without saving a draft or changing assignments. This action is unavailable in demos and offline snapshots.

![The same six completed tasks with two left in the approved plan and three left in the proposal](images/web-comparison.png)

Read the remaining counts first. Here the proposal adds one unfinished task to Profile ready.
The snapshot stays fixed as work changes. Select the file again to refresh, or press Escape to close.
If the approved plan changed, export it again and reapply your proposed edits before retrying.

### Review and apply

<!-- walkthrough -->
```sh
dailies milestones draft Portal --from examples/milestones.yaml --agent planner
dailies milestones diff Portal --draft v1
```

Inspect the proposed assignments. The current view remains unchanged. To revise the proposal, export that draft with `dailies milestones export Portal --draft v1 > revision.yaml`, edit the file and draft it again. A new draft supersedes the previous one.

In the unmodified walkthrough, the first proposal is `v1`. Use the actual ID you reviewed.

<!-- walkthrough -->
```sh
dailies milestones apply Portal --draft v1
dailies done WEB-14 2 "Profile saved"
dailies wait API-24 1 "Waiting for a test inbox"
dailies milestones show Portal
dailies milestones history Portal
```

**Profile ready** now has one of two tasks complete and one blocker. The project has one of three tasks complete. Approval records your local identity and timestamp. It grants no permissions. A person or process that can write to this database can apply a draft.

Run `dailies milestones watch Portal` to see updates. In another terminal, set `DAILIES_DB` to the same absolute path. When the inbox is ready, run `dailies start API-24 1`, perform the check and record its actual result. A passing test brings **Profile ready** to 100%. The project still has the welcome guide outstanding.

## Change the plan safely

1. Export the current plan with `dailies milestones export Portal > plan.yaml`. Keep its `source` and `base` values unchanged. They identify the database, the approved plan and the point in the project's history that you started from.
2. Rename a milestone by keeping its ID and changing the name. To move a task, remove it from the old list and add it to the new one. Remove an empty feature entry. A plan replaces the whole prior plan.
3. Draft again. Check the moves, removals and unassigned work with `dailies milestones diff Portal`. Apply the exact new draft ID. Review earlier versions with `history` and `export --draft vN`.

### Approve while work continues

Assistants can keep working while you review a draft. Notes, progress, descriptions, due dates, policy changes and check-ins do not affect it. You approve the plan that you read, and `diff` shows current progress.

- **New tasks do not block approval.** `diff` lists tasks added to the plan's issues since the draft was written, and says where each one will count. After approval they count as [tasks added later](#count-tasks-added-later).
- **A changed task does.** If a task in the draft was dropped, split or renamed, `apply` refuses and names it. Run `dailies milestones export Portal --draft v2 > revision.yaml`, correct only that task and draft again.
- **So does another plan.** If someone approved a different plan first, `apply` names that plan, the person and the time. Export the current plan and draft again. A newer draft also replaces an older one.

The same rules apply between `export` and `draft`, so work that arrives while you edit the YAML does not waste your edits. The draft lists tasks added since the export.

With `--json`, `stale_draft` says whether approval is blocked and `stale_reason` says why. `changed_since_draft` lists the changed tasks and `added_since_draft` lists the new ones.

### Moving a plan between machines

Each developer has independent task IDs. A YAML export from a different database is rejected even if both projects have identical names and task numbers. Independently edited copies with different task trees or approved plans also fail the base check. Export the destination project, compare its task names with `dailies milestones show PROJECT`, then map the intended outcomes to local IDs and review the diff. Drafts saved by an earlier version follow the same rules after an upgrade. Re-export plans and redraft pending proposals created before 0.2.0. Approved history remains readable.

A handwritten starter plan like the example can omit both `source` and `base` before the first approval. Verify the actual task names in the proposed plan before applying it. Keep both fields on every exported plan.

## Count tasks added later

A milestone's percentage covers the work known today. When someone adds a task to one of its issues after the plan was written, the milestone counts it. The percentage can go down.

For example, 4 of 5 tasks are done and the milestone shows 80%. Two tasks are added to one of its issues, so it shows 57% with **2 tasks added since approval**. Finish one of them and it shows 71%. Drop the other and it leaves the total.

- A subtask counts in the same milestone as its parent task. The parts of a split task take its place.
- Another new task counts in the milestone that holds the rest of its group, or of its issue.
- When that group or issue is split between milestones, the task stays under **Unassigned**. Dailies says that it fits more than one milestone, because a guess would make both percentages wrong.
- A task you left out of the approved plan stays out, and so do its new subtasks. A new task in an issue without a milestone also stays under **Unassigned**.

The approved plan does not change. It stays the record of what was agreed. `dailies milestones export` includes the added tasks, so the next plan starts from what counts today. Remove a task from that file to leave it out. In JSON, `added` on each milestone is the number of tasks added since approval, including any that arrived while you reviewed the draft, and `unclear` is the number that fit more than one milestone.

This applies to plans you approved earlier too, so a percentage can change when you upgrade. A [local handoff draft](web.md#local-handoff-drafts) still lists each task as the approved plan assigned it.

## Read the totals

- Each current leaf counts once, including unassigned work. Moving a task affects the two milestone totals while preserving project progress.
- Dropped tasks and parents stop counting. Old references appear as retired. Reopening a leaf restores its assignment if the approved plan still references it. [Tasks added later](#count-tasks-added-later) count in the milestone of their issue.
- **Scope changed** replaces a milestone’s percentage when an approved task is dropped, or split into parts that were all dropped. Review its retired IDs, then export and approve the revised plan. Current project totals still count every live leaf once. JSON returns `percent: null` and `scope_changes` on the affected milestone. Each retired entry includes the milestone, reason and successor IDs.
- Today’s starting point is local midnight for existing features or the initial scope for a new feature. The milestone’s finished-today count follows its current membership. Active, waiting, failed and stale tasks remain visible.
- Task completion describes work done. Confirm the success condition and [delivery stages](teams.md) separately. Project totals do not predict a release date.

## Upgrading an existing installation

Schema 4 added milestone plan history. The development checkout upgrades the database to schema 6 on first ordinary open and preserves feature events and plans. Older clients refuse a newer schema, so update the tools using the same file together. [Back up the database](recovery.md#before-an-upgrade) before upgrading. The revision history is local to that database. Existing feature hooks continue to receive feature events, and `milestones history --json` provides the separate plan history.

## Follow a whole issue

In a draft, use `all` for an issue whose current tasks belong together. For example, inside one milestone you can write

```yaml
tasks:
  API-24: all
  WEB-14: [2, 6]
```

Drafting expands `all` into the current leaf task IDs. Inspect the diff before approval. Tasks added after approval [count in the same milestone](#count-tasks-added-later) while the rest of the issue is in it. A task can only contribute to one approved milestone. For overlapping views, use [Briefing watchlists](web.md#watch-a-group-of-issues).

## Release roadmap

### Inspect remaining tasks

In **Projects**, select **First sign-in** and **Profile ready** on the demo roadmap.
Choose **2 left** to see the two tasks behind the combined percentage.
The inbox check is waiting and the profile test is active. Open either row
to inspect the issue’s **Tasks** tab. The issue can also contain tasks
outside the selection.

![Two remaining tasks in the selected milestones](images/web-remaining.png)

```sh
dailies milestones show --demo --release access --release profile --remaining
```

Use `--page 2` for the next 20 tasks. Add `--json` to read
`roadmap.remaining_page` with its count, current page, total pages and items.
Each row includes a milestone, issue key, local task number, name and status.
Completing tasks can shorten the list. Recheck the first page if work changes
while you read. Review any missing or changed milestones before relying on
the count. Use `--delivery` separately for issue stages.


Open **Projects**, select a project and choose the milestones under **Release roadmap**. Choose one again to remove it. **Clear selection** resets the comparison. Open a row in **Milestones** to inspect its issues and tasks. In an ordinary workspace bookmark the page to save your choices locally. Keep the URL private. Protected workspaces keep the selection in the page.

```sh
dailies milestones show --demo --release profile
dailies milestones show Portal --release profile --release pilot --json
```

Use IDs from the approved plan. Each ID counts once. Finishing 1 of 2 tasks and 2 of 3 means 3 of 5, or 60%. Unassigned tasks and other milestones stay outside this total. The JSON field `roadmap.percent` is null for no tasks or when `missing` or `changed` lists need review. Counts then cover only known current tasks. Check release approval separately.

### Check issue delivery

Projects, Briefing, watched groups and saved dashboards show delivery separately from task progress. For example, three issues can have all tasks done while only one has finished its final stage, one still has a stage pending and one has no stages recorded. Check the issue before reporting it as shipped.

In these summaries, `delivered`, `pending_delivery` and `without_stages` add up to `issues`. The last count means delivery is unknown. In task progress, `unplanned` counts issues without tasks. Saved dashboard reports include the delivery counts without adding individual stage names or notes.


In Projects, select milestones under **Release roadmap**. The percentage measures tasks. The delivery line counts each issue with a current task in the selection once, even across milestones. It uses the stages for the whole issue. When none of the issues have stages, the roadmap shows **Delivery unknown**. An empty selection of current tasks has no issues to evaluate.

For example, finish all three tasks on two issues. Record the last stage on one and leave the other without stages. The roadmap shows **100% tasks done** and **1 of 2 issues delivered**. Reopen that stage and the delivery count drops to zero. Task progress stays at 100%.

Run `dailies milestones show --demo --release profile --release access --json`. Under `roadmap.delivery`, `issues` is the sum of `delivered` (final stage recorded), `pending` (stages left) and `unplanned` (no stages, delivery unknown). Review missing or changed scope before relying on counts. Recorded stages alone cannot confirm a deployment or release approval. Offline HTML keeps task counts only.

### Catch up on a release

Run `dailies milestones show --demo --release profile --release access` or choose those two milestones in Projects. Six of eight tasks are done. One task is active and one is blocked. Use the **1 stuck** shortcut to open the affected milestone without dropping the selection. Press Enter on the shortcut to focus the milestone heading. If the blocker clears while you are reading the heading, the dashboard keeps it visible. Scroll away and the next refresh leaves you there. In the CLI, use the ID next to the blocked milestone with `--milestone ID`.

For the selected tasks, `roadmap.finished_today` counts tasks now complete that were not complete at local midnight. A reopened task leaves that count. This uses the current assignments, so it does not measure changes in plan size. `roadmap.active` excludes overdue activity signals, counted under `roadmap.stale`. Waiting and failed tasks count as blocked. The offline snapshot keeps the totals and omits the daily activity line.

### Save a roadmap

Choose the approved milestone IDs and a **new local file**. Review the project and milestone names before sharing. The demo uses fictional data.

```sh
dailies milestones show --demo --release profile --release access --html roadmap.html
```

Open the file in a browser. The demo shows 6 of 8 tasks done (75%). It works offline and adapts to your display theme. The report includes project name, plan version, UTC capture time, selected names and task counts. Issue titles, task descriptions, people, notes and links stay out of the file. Add `--json` to print a receipt with `output`, `captured`, `approved` and the number of `milestones`.

This is a static copy. It cannot be withdrawn by pausing publication later. Save it in a trusted folder. Use a fresh filename for each capture on a filesystem that supports hard links. No existing file is replaced. Protected workspaces and paused publication block export. Review a missing or changed milestone before retrying. If the plan is reapproved or a selected issue changes while saving, review the selection again.

## Remaining task time

Select a project in **Projects** or the **Daily summary**, or run `dailies milestones show PROJECT`.
In Briefing, tab to a milestone and press Enter. Projects opens with focus on the
milestone heading. Press Tab to reach its first issue when one is available.

The project includes unassigned tasks. Each milestone counts only its current leaves.
A task can belong to only one milestone. Splitting one issue across two goals never
makes its tasks run faster in the project estimate.

For example, suppose the last three timed tasks on an issue took 2, 3 and 4 minutes.
If two goals each have one queued task from that issue, each shows 2–4 minutes.
The project shows 4–8 minutes even with full parallelism. With a second independent
issue needing 5–7 minutes, sequential work takes 9–15 minutes and the ideal parallel
case takes 5–8 minutes. Neither predicts a ship date. Reviews, future waits and
dependencies can add time.

- Each unfinished issue needs three completed leaves with valid timing in the same issue.
  Subsecond totals and intervals capped by the idle limit are excluded. The low,
  median and high samples come from the issue's historical duration distribution.
  Each remaining task gets that range less its recorded active time, floored at zero.
- **Learning** means more timed completions are needed. Record actual starts and
  finishes. **Past range** means at least one task reached the high estimate.
  Stale, paused, waiting, failed or concurrently active tasks within the same
  scope can also prevent a forecast. Review retired scope before relying on a range.
- The project withholds estimates if any issue has no tasks. An unaffected milestone
  can still show its own estimate. All-project counts stay separate from project timing.
- With `--json`, inspect `forecast` on the project, each milestone and the unassigned
  group. The `serial` and `parallel` arrays hold low, midpoint and high seconds, or
  null when unavailable. Check `gaps`, `unplanned`, `scope_changed`, `estimated`
  and `unfinished` before using a range.
