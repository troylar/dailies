# Follow work in a browser

[Install Dailies 0.4 or later](start.md#install-dailies). No account, agent or real project is required for this tour.

```sh
dailies web --demo
```

In Projects, select milestones and [check issue delivery](milestones.md#check-issue-delivery) to see which issues still need evidence.

## Read task status

Every list and every issue shows the same status, in words beside a shape. In the demo, open **GH-52**, choose **Full** and open **Repositories** to compare the source and target labels in either theme.

Open an issue to read its **Tasks**. Each row shows its status in words beside the task name. Choose **Full** at the top, then **Delivery steps** under **More about this issue**, to read the result next to each step or check. Screen readers can skip the decorative icons in these rows. A completed task can still have a pending delivery check.

## Background dashboard

On macOS and Linux, start the dashboard once and close the terminal. The web address stays on this machine.

```sh
dailies web start
dailies web status
dailies web stop
```

**Start** opens a browser with a read-only view on a free loopback port. Repeat the command to reopen it. Use `--no-open` to print just the launch information, or `--json` on any of the three commands for scripts. For a fixed port, use `dailies web start --port 8765`. If that port is already in use, choose a different port or omit `--port`. For other startup errors, use `dailies web --no-open` in the foreground to see details.

**Status** reports the managed instance for your local user and current database path. Keep the same `DAILIES_DB` when managing it from another shell. A demo also occupies this slot. Separate workspace paths can run independently. Only start with `--edit` if you want supported local edits to remain available until shutdown. As in the foreground, personal read positions and priority choices can be recorded in read-only mode. A loopback address does not authenticate other local users. Use a trusted single-user machine.

**Stop** asks the matching worker to finish requests and exit. It never kills a process by port or PID. Stop before changing launch options, replacing a database, upgrading or leaving a shared device. Repeat the same team-folder launch to reopen it. Stop first to switch to another folder or change editing settings. Use an existing trusted local state directory outside synced folders. The private controls live under `~/.local/state/dailies/web/`. Do not sync or edit them. There is no automatic restart at login. Session policies may end background processes at logout.

`dailies web` still runs in the foreground. Use Ctrl+C in that terminal to stop it. The background commands leave foreground servers alone. Windows service management is not supported.

## Watch an issue on Windows

In PowerShell, run `dailies web` and leave that terminal open. The dashboard opens in your browser. For a terminal without a default browser, use `dailies web --no-open` and open the printed address. Keep both terminals on the same machine, user account and database.

1. Open an issue, choose **Full**, then choose **Pinned** under **Do something**. That preference survives a restart and leaves issue history unchanged.
2. Record task progress as usual in a second terminal. The open issue refreshes automatically. If the tab was in the background, return to it to see the latest counts.
3. Select **Start** on a task. In the default view, the dialog offers **Copy command**. To start timers directly in the browser, stop the foreground server with Ctrl+C, run `dailies web --edit` and use the new address. Select **Start** and confirm **Start timer**. Check the active task with `dailies show KEY`, substituting your issue key.

Use Ctrl+C to stop the foreground server when finished. This is a local workflow on a trusted single-user machine. The Windows browser check uses Edge and a temporary workspace.

## Explore the demo

Start on the **Team report** with two sample contributors. The demo keeps time fixed at launch so the same attempts remain visible. Run `dailies web` without `--demo` for live tracking. Use **Next** and **Back**, or open the chapter selector to jump straight to a feature. **Terminal examples** explains what a developer or agent would run. Copy a command into your terminal when you want to use it. Replace sample issue keys, repository names and paths with your own. The tour uses fictional data and leaves all commands as text. Select **End tour** to close the guide. **Take tour** brings it back.

[![Guided demo with contributor filters and a shared issue](images/web-tour.png)](images/web-tour.png)

| Stops | Try this |
| --- | --- |
| 1–4 · Plan | Compare Riley and Sam, scan the projects, inspect an [approved milestone](milestones.md) and open a [nested feature](hierarchy.md). |
| 5–8 · Build | Read the new scope on GH-52, inspect two [agent attempts](agents.md), compare active and paused time, and try a forecast scenario. |
| 9–12 · Verify | Switch between failing, passing and missing [Preflight](preflight.md) reports. Compare a recorded PR with [repository evidence](repository-status.md). See why a 90% review is still pending. |
| 13–15 · Deliver | Find a release waiting for QA, preview a standup and explore [reports](reports.md), [events and hooks](hooks.md). |

**Try the review decision.** On **Scored review gates**, UI-92 has a completed task plan. The required accessibility check still needs a human. An AI suggestion cannot supply that decision. See [how to define a team checklist](teams.md#verify-a-specific-revision).

[![The completed UI-92 task still has a pending human check](images/web-review.png)](images/web-review.png)

### Open the demo without a web server

To make a copy for another machine, build the standalone demo from the repository root with Dailies installed.

```sh
python -m tools.demo_html Dailies-Demo.html
```

Open **More → Daily summary** in the standalone demo and select **Portal**. The three-day window
includes an extra verification task for the profile recovery rollout. The seven-day
window also includes the browser verification that finished earlier in the week.
The billing guide received a check-in and stays out of the recap.

Copy only `Dailies-Demo.html` and open it in a current browser. The file embeds the demo stories, every page and the full tour. The sample clock stays fixed. No Python, local server, database or network connection is needed on the receiving machine.

### Explore freely

Select **End tour** for the full page. Open **More → Appearance** to try dark mode or follow your operating system.

Open **Projects** to see a ring for every project, with one mark for each issue. Select **Portal**, choose **Full** and expand **Profile ready** to see its outstanding tasks across API-24, QA-12 and WEB-14. A project’s **Full** detail also lists what it finished since 6 PM yesterday, with the time and count for each issue. From an issue, select the project name above its title to go back to the project. Under **Milestones · tasks in this issue**, each link counts only the current tasks from that issue. Select **Profile ready** on **API-24** to open the milestone with that issue expanded. A task outside an approved plan appears under **Unassigned**. If the project has no approved plan, use the project link to see unassigned work.

Choose **All milestones** to return to the release list and **All projects** to move up another level. **Next issues** and **Previous issues** move through large milestones in groups of 12. Opening an issue from a milestone shows its full scope.

Expand **API-24** to see its milestone tasks and their parent groups in place. Only tasks assigned to this milestone appear. Choose **Open issue** for the complete task tree and timeline. Larger milestone task lists load 20 leaves at a time. Task completion and confirmed delivery have separate counts.

[![Portal milestones with Profile ready expanded](images/web-milestones.png)](images/web-milestones.png)

Open **More → Daily summary** for all projects or use the project selector to narrow it. The opening
count uses local midnight for existing issues and the initial plan for issues created
during the selected window. The summary reports completed, added, reopened and removed
open tasks. The page leaves out a count of zero, and the copied standup keeps every count. What needs a look comes first, with overall progress under it. When you return after time away, choose **Last 3 calendar days** or
**Last 7 calendar days**. Both include today, show work by its last substantive update and
keep current blockers in **Needs a look**. Routine check-ins stay in the issue's
timeline. The overall progress and milestone cards continue to show current totals.

Use **Preview text** or **Copy standup** for a shareable update. If clipboard access is
blocked, Dailies selects the text for you to copy. Use the same window in the CLI with
`dailies briefing --days 7 --project Portal`. Current task completion and delivered issues appear separately from changes during the selected days.
For a project with work, the summary also shows remaining task time or the reason an estimate is unavailable.
An approved plan lists each milestone and any unassigned tasks. Omit `--project` for overall counts across projects.
Add `--json` for `overall` and, when a project has work, `goals` and `forecast`.

[![Daily summary with changes and issues needing attention](images/web-briefing.png)](images/web-briefing.png)

## View a team

**People** draws everyone with recent work, people first and assistants after them. A ring has one mark for each issue somebody is on, and **Who’s on what** shows their last five hours. Select a name to see their issues, their hours and what got done.

Open **More → Team report** in the demo to see two contributors working on the same feature. Select a person to focus on their published work. Expand **Verify session expiry** to inspect two reports that count once in the feature total. [Connect your team through a synced folder](team-dashboard.md)

## Follow an issue

[![Dailies web view showing GH-52 in full detail, with its tasks, its facts, its progress and timestamped work](images/web.png)](images/web.png)

Open **Projects**, then **Dailies**, then **Publish a client update**. The bar under the title says what is happening now, or what the issue is stuck on or waiting for. Six of ten tasks are complete. **Simple** puts the tasks on a clock: who did each one, when, for how long and what stopped it. The latest activity is beside them. Choose **Full** for everything else Dailies knows about the issue. Under **Task progress**, the dashed line shows how one extra task changed the total. The solid line shows each completion. The range estimates the remaining task time from completed work. It excludes downstream review and deployment.

- Press **/** or choose **Find** on any page to look for work by issue key, title, linked reference, project or contributor.
- Expand a task group to see its children. **Delivery steps** shows workflow durations and the stages still ahead. **Pull requests** shows recorded review states.
- Read the latest events under **What happened**. **Show earlier activity** expands the timeline up to 1,000 events. For the entire history, use `dailies timeline FEATURE`.
- On a narrow screen, **What happened** follows the tasks. The menu stays at the top of the page.

[![Dailies on a phone in dark mode shows an issue, its status and its tasks](images/web-mobile.png){ .phone-capture }](images/web-mobile.png)

## Open your projects

Stop the demo with **Ctrl+C** in its terminal. Start the viewer in the same environment as your CLI or assistant.

```sh
dailies info
dailies web
```

The browser opens automatically. Keep the terminal running. The page checks for changes to your work every two seconds while visible. Time-based status changes refresh within 30 seconds. A refresh redraws only what changed, so the row under your pointer, an open list and your place on the page stay as they are. When you move between pages, the page before stays on screen until the next one is ready. If that takes longer than 0.4 seconds, you see **Loading your work**. Try adding a note to an existing issue in another terminal.

```sh
dailies note APP-42 "Review ready"
```

Replace `APP-42` with your own issue key. If the list is empty, check that both terminals use the same `DAILIES_DB`. A missing database stays empty until you [create your first plan](start.md#track-a-real-change). If a page asks you to upgrade your data, [follow those steps](recovery.md#if-dailies-asks-you-to-upgrade). The viewer opens existing databases read-only by default.

### Review a large backlog

**Projects**, one project, **Issues** and **People** group their rows by status, with **Needs you** first. A group shows its first rows, and a button opens the rest. In a longer list, **Waiting** and **Next up** start closed, so what needs you stays near the top. The buttons at the top carry the count for each status, and choosing one shows only that group. Your place, your open groups and your scroll position stay put when new work arrives.

**Needs a look** in the daily summary and in a project’s **Full** detail shows up to 12 issues with one reason each. Higher priority alerts appear first. Within a priority, older alerts come first, with ties broken by issue key. Paused work can fill remaining places.

A quiet planning or ready issue becomes idle after 24 hours without a substantive change. A routine check-in leaves that clock alone. To see all alerts, including multiple reasons for one issue, run `dailies attention --project Portal --json` with your own project name.

## Filter issues by status

Open **More → Issues** to see every open issue. The buttons under the search box show one status each, with its count. These are the same statuses as on **Now**.

Choose **Filter** for the recorded statuses behind them. **Delivered** shows finished releases. If the checklist is complete and the release has yet to happen, look under **Tasks done** or **Delivery pending**. Combine statuses, such as Stuck and Paused, or choose **All except delivered** to keep the open backlog visible. Apply the selection to the whole list, including later pages. Project, text search and sorting still apply. Select the filter’s own button to clear status and delivery together. Switching pages clears the selection. The address of the Issues page keeps applied choices on reload.

```sh
dailies list --status in-progress
dailies list --project Portal --status blocked --status paused --json
dailies list --status open
```

A status filter changes only what you see. It cannot finish a task or approve a release. The existing `--active` switch specifically selects running work.

### Filter issues by delivery

A release can show all tasks done while shipment remains unknown. In
**Issues → Filter**, choose **Tasks done** and set **Delivery** to **No stages**.
Select **Apply filters**. Leave the status boxes empty to check every issue.
Cancel or press Escape to discard edits. Reopening immediately shows the last applied selection.
The result includes only issues matching both filters.

![Delivery filter with Tasks done and No stages selected](images/web-delivery-filter.png)

| Delivery | What appears | CLI |
| --- | --- | --- |
| Any delivery | All matching statuses | Omit the delivery option |
| No stages | Delivery is unknown | `--delivery unknown` |
| Pending | Stages exist and the issue has yet to reach Delivered | `--delivery pending` |
| Delivered | Issues recorded as delivered | `--delivery delivered` |

```sh
dailies list --project Portal --status tasks-done --delivery unknown --json
dailies list --project Portal --delivery pending
```

**Pending** includes issues still being built. The **Delivery pending**
status is narrower. It describes work waiting on delivery after other
work has finished. Selecting **Done** and **No stages** together returns
no matches. Clear the filters to start over.

Use **Delivery steps** on the issue to check its history. For issues without
stages, review [the team's delivery plan](teams.md) first. Filtering
does not adopt defaults or confirm any stage.

## Find recent work

On **Issues**, choose **All projects** beside the search box to narrow the list. Use the arrow keys and Enter to choose, or Escape to dismiss the menu. Select **All projects** again to clear the filter. Browsers with customizable selects use a checkmark and match the dashboard theme. Other browsers use their native menu.

[![Project filter open on the Issues page in dark mode](images/web-picker.png)](images/web-picker.png)

**Find** searches the whole workspace from any page. The search box on a list narrows that list in place. **More → Inbox** shows notifications. **Needs you** counts issues needing your response. Select **Normal order**, **Pinned** or **Later** on an issue to change its position in supported orders.

Within each status, issues start with **Recent changes** across all projects. Each issue shows its project. A routine check-in or heartbeat leaves its position alone. Opening an issue never changes its position. An issue has one status at a time, and every page counts it under that one. The most urgent wins, in this order: **Needs you**, **Stuck**, **Waiting**, **Working**. If a task runs while another waits for you, the issue shows **Needs you**. On **People**, **Has stuck work** lists those with a failure on an issue that is stuck.

Choose **Oldest first** to look for quiet work, or **By project** for alphabetical project groups with recent updates first in each. The browser remembers your choice when local storage is available. Search, project and status filters still apply.

## Decision log

Choose **Find** or press **Ctrl+K** (**⌘K** on Mac). Search issue keys, titles, projects, contributors, references, PR titles and decision text. Exact issue keys and decision IDs sort first. Set a project to limit results. From the team report this opens a local search across your projects. Search does not inspect other people's shared files.

On an issue in **Full** detail, choose **Decision log**. Open a result to get a local link in the address bar. **Earlier decision** and **Replacement decision** follow the chain. A superseded entry stays readable until explicitly withdrawn.

![An earlier decision with a link to the replacement](images/decision-log.png)

```sh
dailies decision APP-42 --add "Expire invitations after 48 hours" --json
dailies decision APP-42
dailies search "invitations" --project Portal
dailies decision APP-42 --show "$ID"
dailies decision APP-42 --add "Expire invitations after 24 hours" --supersede "$ID"
```

Use the returned decision ID for `ID`. Append the returned fragment to the same workspace's current dashboard URL. Use `--page 2` for the next 30 results. Pass `--add -` to read a single line from standard input instead of putting the text in shell history. The limit is 2,000 printable characters.

**Withdrawal is irreversible in the current store.** Inspect the exact issue and decision first. Only when authorized, run `dailies decision APP-42 --redact "$ID"`. The stable reference and attribution remain. The text is removed from the active decision table and search. An open finder refreshes every two seconds while visible. The generic event trail and handoff previews never include the decision body.

This is logical withdrawal. It cannot erase older database copies, SQLite storage remnants, clipboard contents, command histories or prior exports. For new redactions, [local receipts](recovery.md#withdraw-a-note) let the same account reapply the withdrawal during restore. Verify the original ID shows **Withdrawn** and the replacement link still works. Without the receipt, an older backup can restore the text. Follow your organization's incident process for sensitive material. Never enter credentials.

## Resume summary

Open a local issue to see the next action and the last recorded result. In the terminal, substitute an existing issue key.

```sh
dailies show APP-7
dailies web
dailies attention --mine
```

![The oldest direct request beside the last recorded test result](images/resume-summary.png)

On **Now**, **Projects** or **Issues**, **Needs you** comes first and shows the oldest direct request per issue. The viewer is `DAILIES_USER` or your OS username. Opening an issue never acknowledges a request. The summary prioritizes direct requests, a project pause, then unresolved attention items. It suggests the first unfinished task in recorded order when no active work or higher-priority action takes precedence.

**Last change** skips routine check-ins and pulses. **Last recorded result** means the latest reported test outcome, workflow exit or review decision. A workflow exit says only how that step ended. Verify the recorded PR revision against the current checkout and review outstanding checks before resuming. Task completion alone never confirms delivery.

Use `dailies show KEY --json` to read the `resume` object. Expand **Recorded PR revisions** for the heads on file. Long updates expand in place. The summary does not change your issue history or mark a request complete.

Set `DAILIES_CONTINUITY=0` before launching the CLI or dashboard for the earlier compact view. Set it to `1` for the explicit handoff preview instead of **Copy handoff**. Restart a running dashboard after changing this setting. The demo keeps its compact layout by default.

## Local handoff drafts

![Local draft with a pin and recorded task states](images/handoff-preview.png)

With [Resume summary](#resume-summary) enabled, select **Preview handoff** on an issue. Save its local pin. After work changes, paste that pin into the same issue and choose **Compare pin**. The plan below the comparison remains the old version. **Use current plan** starts a fresh preview.

Choose **Remaining work** to see unfinished tasks at that pin. Switch to **Full plan** to check completed tasks without losing your place. For example, a test that passed after the handoff still appears unfinished on the saved plan. Check the change warning and compare with the current plan before resuming.

![Remaining work at the saved pin with the changed test under its parent group](images/handoff-remaining.png)

Only unfinished tasks count toward the number left. Groups explain where they belong. Failed tests and waits appear first for review. A task can still have dependencies. Zero left does not confirm delivery. With no planned tasks the view says **No tasks planned**. These views read local drafts only. They do not receive protected team plans, send messages or change ownership.

```sh
dailies handoff APP-7
dailies handoff APP-7 --pin "$SAVED_PIN" --json
dailies handoff APP-7 --pin "$SAVED_PIN" --remaining --json
```

The CLI works without the preview flag. A pin identifies the local issue, event count, approved milestone revision and a digest of the selected content. The same history must still exist. The pin cannot restore deleted data or grant access. Other devices with independent trackers cannot resolve it.

- **Included** · Issue key and title, task names and hierarchy, recorded states, task counts, milestone IDs, public planning fields, recorded PR references or numbered placeholders, heads and delivery confirmation.
- **Omitted** · Notes, reasons, session details, raw results, file attachments, arbitrary URLs and custom fields. Review the visible names before sharing anything. They may contain sensitive information.
- **Changes** · Compare leaf IDs added, removed or changed. A task becoming a group leaves the leaf count. Milestone revisions are project-wide. A note alone leaves the plan comparison unchanged. Recheck current heads and checks before relying on an earlier approval.

Drafts are read-only. They never send a message, accept ownership, start a timer or confirm delivery. Run the comparison again for fresh results.

## Browse with the keyboard

Press `/` on any page to open **Find**. Tab and Shift+Tab move through the visible controls. Press Enter on a project, a person or an issue to open it. The new page starts at its heading. Escape closes a dialog and returns focus to the control that opened it. In a search box, Escape clears what you typed.

## Check parallel work

An issue can be **Stuck** while a test runs. **Working** pairs each task or workflow step with its owner and tracked time. The lane identifies the workflow. Expand the list after three entries. A running task and its linked test can overlap, so avoid adding their timers together.

**Check status** shows the last report for a quiet step or when a task timer expired. A task's original start stays visible after a restart. Check that the process is alive before sending a pulse. A note, PR link or new test result on another task does not renew a timer.

Run `dailies show KEY` to inspect each lane. In JSON, read `working`, `steps` and `blocked` together. A stale timer cannot tell you whether a test passed. [Check an interrupted command](help.md#a-timed-command-was-interrupted) before starting it again.

## Roadmap order

In **Issues**, choose **Roadmap order** to see the planned sequence. Choose **Priority** for urgency, **Start date** for planned starts or **Due date** for deadlines. Issues stay grouped by status, and the order applies within each group. These four orders ignore personal pins and recent activity. Missing values come last and ties use the issue key.

```sh
dailies roadmap APP-7 --rank 100 --priority P1 --start 2027-02-01 --due 2027-02-12
dailies roadmap APP-7 --field release=0.6 --field squad=mobile
dailies list --sort roadmap
dailies show APP-7
dailies roadmap APP-7 --clear due --clear squad
```

Use existing issues. Leave gaps between ranks so 150 can follow 100 and precede 200. Ranks range from 1 to 1,000,000,000. P0 comes first and P4 last. Calendar dates use YYYY-MM-DD and never start a timer. The due date cannot precede the start. Omitted values stay unchanged.

Custom fields are text in this preview. Use up to 16 names starting with a lowercase letter and containing lowercase letters, digits, underscores or hyphens (32 characters max). Values allow 1–128 printable characters. Changes remain in event history even after clearing. Custom values can appear in local views, JSON and event exports. Keep sensitive data out. [Team roadmap sharing](team-dashboard.md#share-roadmap-order) excludes custom fields.

<a id="sidebar-priority"></a>

## Pin an issue or leave it for later

Open an issue or feature, choose **Full** and pick its place under **Do something**. For recent, oldest and project orders, **Pinned** keeps it above the other issues with the same status. **Normal order** follows the order you chose. **Later** keeps it below them, even after an update. The status still comes first, so a pinned issue never pushes down one that needs you. A real update can show **New** in any group. The command line and stored data keep the names `sidebar-priority` and `deprioritized`.

Your choice is private to your local Dailies profile and database. It persists across ports and restarts, including in the read-only dashboard. It leaves the issue history and teammates' views alone. Demo priorities last for the current page.

You can also [set it without the browser](#change-settings-without-the-browser), for example to have an assistant pin what you need to look at:

```sh
dailies settings sidebar-priority pinned --issue APP-7
```

If you ask an assistant to update several workstreams, ask it to record only changes it can verify. When you want a receipt for a review that found no changes, tell it to use:

```sh
dailies note APP-42 "Reviewed the PR and checked the test status" --check-in
```

A check-in appears in the timeline with its source and timestamp. It does not raise the issue, add a **New** badge or replace the last handoff note.

## See what is done, now and next

Run `dailies web`. It opens on **Now**, the first page in the header. **Simple** shows today's lanes and draws the rest of your work as pictures. **Full** writes out every detail. Press the title of a picture to read it in words. **Projects** and **Pull requests** write their facts out in place, and **Show the picture** brings it back. The other titles open the same facts under **Full**, where **Simple** takes you back. This browser remembers your choice.

**Simple** has these pictures:

- **Questions for you** come first, the oldest one largest. **Yes** and **No** fill in the answer, and nothing is saved before you choose **Save answer**. The headline and the button under the questions count all of them. **Show all** lists them, 50 at a time.
- **Projects** draws one ring for each project and one mark for each issue. The key under the rings names only the marks in use. A thick gold mark is delivered, a hollow gold mark has all its tasks finished with delivery not recorded, a thin gold mark is being worked on, and a wide cream mark needs an answer or is stuck. The words under a ring count every question, even when one issue asks several. With more than six projects, the ones that need a look come first and the last ring opens the rest.
- **What’s happening** lists the newest updates, one entry for each issue. It starts with 3, and **Show more** adds the rest. An entry says what is happening now, then what each person finished, each with its own time. Tool calls that no issue claims share one entry.
- **Today** shows each person and assistant in [a lane of their own](#read-todays-lanes).
- **What got finished** counts finished tasks by hour or by day.
- **Pull requests** counts open ones by stage, and the ones that merged in the time you chose. A pull request linked from several issues counts once.
- **Milestones** fills an arc with the share of tasks that are done.

Press anything in a picture to see what is behind it. A project, an issue, a person, a stage of the pull requests, a bar and a milestone each open a page with more pictures. The link above the title takes you back. **Who’s on what** and **Pull requests** write their facts out in place there too, where a page has them.

A project's own page lists each issue on one row, with its name, person and status, its finished tasks left of the yellow line and what's left to the right. On the other pages, an issue is a strip with one block for each task. A solid rust block is done, a gold one is going now, and the key under the strips names the others. A task without news for a while says so. An issue with more than 36 tasks shares its blocks, and a failed task always keeps one.

**Finished**, **Detail** and **Choose pictures** stand under the questions. **Choose pictures** hides the ones you do not need on **Now**, in this browser only.

**Full** answers three questions for every project, or for the one you select:

- **Now** gives each issue with current activity a word and a shape. **Needs you** is a request that waits for you, and it always comes first. **Stuck** has a failed task or workflow step. **Waiting** depends on someone else, a delivery step or a pull request. **Working** has a running task, workflow step, session or assistant tool. **Quiet** was started, but nothing has been reported for a while.
- **Done** lists finished tasks, commits, merged pull requests, confirmed delivery steps and Jira or GitHub status changes, grouped by issue. A task that was reopened is left out. A commit counts when it was made, even if it was reported later.
- **Next** shows each approved milestone with its progress, then open issues nobody is on. The line under the title counts the milestone tasks that are done, across all approved milestones. If a plan lost or split tasks after its approval, it says that it needs a review. Overdue issues and issues due within 14 days come first. Milestones have no dates yet, so each one says **No date set**.

Choose **Since 6 PM yesterday**, **Last 5 hours**, **Today** or **Last 7 days**. **Since your last visit** appears after the page has been closed for 30 minutes. **Full** has issue keys, who reported each update and every listed change. Open or close one issue with its update count without changing the rest.

With a lot going on, **Full** shows eight cards, with everything that needs you first. The buttons below them show the rest, one line each. Finished work hops once as it arrives. If your system asks for less motion, nothing on the page moves.

**Could be missing** says what the page could not know, such as an old Jira check or commits that match no issue. An empty list means nothing was reported. It does not prove that nothing happened. Finished tasks never count as delivered.

The terminal prints the same report. An assistant can read it as JSON:

```sh
dailies now
dailies now --since 5h --project Portal
dailies now --since 2026-01-15T18:00 --json
```

Long lists are shortened, but their totals cover everything. To choose which project a commit belongs to, see [Automatic updates](updates.md).

### Read today's lanes

**Now** and each project show today as lanes, one for each person or assistant on each issue. What needs you comes first, then stuck work with **See where**, then the rest grouped by issue.

With more than 8 rows, **Now** folds. Stuck work leads with three rows open, and **Waiting on someone else**, **Working** and **Quiet** are one line each with a count. Press a line to open it. Stuck work heard in the last hour is never folded. What you open stays open while the page updates itself. With 8 rows or fewer, everything shows. The yellow line is now. Left of it is what happened, and right of it is what's next.

- A solid bar is work Dailies heard about. Where nothing was heard for longer than the step's allowance, or 90 minutes for a task, the bar fades. No bar reaches now when a lane has been silent for 10 minutes, unless a timed step is still inside its allowance.
- An end that was worked out, such as when somebody else closed the task, fades too.
- Waiting has its own stripes and never counts as work.
- A dot is a commit, at the time it was made. A ring is a pull request, at the time Dailies was told about it, marked **reported**.
- Time ahead is a range from finished tasks on the same issue. Without enough of them it says **No estimate**.

The shape beside a name says where the lane stands. Press a name to see the status in words, what was written down and when. Press an issue to fold its lanes. With more than ten issues, those where everyone is quiet or done are folded into one row that says how many. **Everyone**, **Needs you**, **Quiet** and **Agents** filter them. A long day starts with 50 lanes, and a button loads more. **What got finished** starts at the first hour with work. When Dailies stops answering, the line turns dashed and the tag says how old the page is.

### If a page fails

- **Can’t reach Dailies** means that the server gave no answer. Run `dailies web start`.
- **Dailies is running, but this page failed** names the place that failed, for example `KeyError, live_board.py line 235`. Your work is safe. Include that text when you [report it](https://github.com/troylar/dailies/issues). It contains nothing from your issues.

## Ask your assistant

Every page ends with the same dark bar. Type a question and choose **Copy**, then paste it into your assistant. The copied text tells the assistant to use the Dailies skill and to run `dailies now --json` for the current facts. Dailies never sends your question anywhere.

## Link your other tools

Dailies, Sightline and Flightdeck are separate tools that share one look. If you use more than one, a small switcher in the top corner takes you between them. Each square has the color and mark of its tool, and the outlined one is where you are. Until you link a tool there is no switcher, so someone who uses only Dailies never sees it.

Open **More → Your other tools**. Add a web address, or the full path of the HTML file. The terminal does the same:

```sh
dailies settings sightline-link ~/Documents/sightline.html
dailies settings flightdeck-link https://flightdeck.example.com
dailies settings sightline-link none
```

A web address opens in a new tab. A browser does not let a page open a file on your computer, so Dailies opens a linked file itself in your default browser. The demo and protected workspaces have no switcher. To link back to Dailies from another tool, start it on a fixed port with `dailies web --port 8765` and use `http://127.0.0.1:8765/now`.

## Words on each page

The web view uses the same words as its sister tools. The command line, JSON and stored data keep their own names, so scripts keep working.

| On the page | In the command line and JSON |
| --- | --- |
| Working | `active` or `running` |
| Stuck | `blocked` |
| Not started | `todo` |
| Needs you | A wait for you, as in `dailies attention --mine` |
| Needs a look | `dailies attention` |
| Projects | `view=portfolio` in a link |

## Since you last looked

Open an issue and keep it in the foreground for a moment. That first visit sets your starting point. When a person, assistant or integration reports new work, the issue gets a **New** badge. Open it to see how many updates arrived, when you last checked, and up to five highlights with their sources.

[![A summary of updates from Claude and Codex on the same issue](images/web-catchup.png)](images/web-catchup.png)

Use **See what happened** to read the individual entries. Repeated updates in one category share a highlight. Counts include each recorded change, even when a task later reopens. Timer heartbeats are excluded. **Mark seen** clears the updates you have on screen. New work arriving after that snapshot stays unread. An open request still appears in **Needs you** until someone resolves it.

Reading positions are local to the computer, OS account, Dailies viewer and database. Each position is a small file under `~/.local/state/dailies/seen/` containing an event number, timestamp and fingerprint. This works with the default read-only dashboard across tabs, port changes and restarts. It leaves the work database, list order, hooks and team reports unchanged. Changing database paths starts a new history of visits. If a restore removes the saved event, review the issue and use **Start here** to reset the position.

**Try it in the demo.** Open **GH-52**, expand **Since you last looked** and choose **Mark seen**. Reload to restore the example. The demo keeps this choice in memory.

## Task details

In **Full** detail, use **Add a link** under **Do something**, or **Link** on a task. For a related ticket, select **Issue** and enter `org/repo#123` or a full tracker URL. Choose **Pull request** for a PR. Attachment shorthand still opens a pull request unless you choose **Issue**. Use a full HTTP(S) URL for a branch, commit, build, document or other site.

A related issue link adds context. It does not identify this issue for team rollups or create a dependency. To identify the current issue, use a plain reference without a task, label or type. To record a blocker, use [dependencies](hierarchy.md). Older clients can attach a full issue URL with `--kind link`. Leave out private tokens. A link stays in the issue history and may appear in exports. Recording a PR with `dailies pr` and `--task` also makes it clickable on the task. A link alone supplies no review or delivery evidence.

```sh
dailies link APP-42 https://example.org/tree/invite --kind branch --task 1 --label "Invitations"
dailies link APP-42 'org/repo#123' --kind pr
dailies link APP-42 'org/repo#456' --kind issue --task 1
dailies link APP-42 https://jira.example.org/browse/OPS-41 --kind issue --label 'Release checklist'
dailies web --edit
```

The default browser shows commands you can copy. It saves only [answers to your own requests](#answer-a-request). With **--edit**, use **Start**, **Pause**, **Resume**, **Wait** and **Link** to save updates locally as the reporting user. If another writer updates the issue while a form is open, close the form, review the latest state and retry. Use this option only on a trusted machine. Local processes able to reach this port can submit changes. Stop it with **Ctrl+C**. The demo always stays read-only.

A task shows its first recorded start, current pause or finish, and accumulated active time. A spinner means work is running. Reduced motion keeps the indicator still. A missing start remains unknown. Dates reflect when Dailies recorded the change. An active task clock caps each uninterrupted span at 90 minutes without an update. Check a stale task before restarting it.

<a id="waiting-on-you"></a>

## Needs you

Choose **Wait**, name the person who can unblock the task and describe the decision. Clear the name for an unassigned blocker. **Needs you** counts issues across all local projects with an open request for the viewer (`DAILIES_USER` or the OS username, ignoring case). They come first on every page. **Needs a look** also covers blockers with no named recipient. An open PR alone never assigns you a decision.

```sh
dailies wait APP-42 1 "Approve the invitation copy" --on me
dailies attention --mine
dailies activity APP-42
dailies pause APP-42 1
```

Here `me` means the reporting human. To request a teammate’s input on this store, use their name instead. This local queue sends no notification. **End wait** returns a task to the queue. Starting, completing or reassigning the task also closes that interval. **Wait history** shows when each wait began and ended, who it was assigned to, and the reason. The current wait and total waiting time appear separately from active work time. **Task waits** in the assistant timeline counts overlapping waits once in the displayed window. A weekend counts as elapsed waiting time. Active effort, tool timings and waiting time may overlap across tasks and should never be added together.

### Answer a request

Choose **Answer** on a card in **Now**, at the top of an issue or beside the task. Type what you decided and choose **Save answer**. The answer is saved on the issue, the wait ends and the task goes back to **Not started**, because nobody has picked it up yet. Until someone does, the issue says **Answered, ready to resume**. **Next question** opens the next request.

An assistant finds the answer the next time it reads the issue. Dailies cannot wake an assistant that has stopped. Choose **Copy message** and paste it into the assistant to get it going now. A person who asked sees the answer in **Following** in their [Inbox](#personal-inbox).

```sh
dailies answer APP-42 1 "Use the shared test inbox"
```

An answer is one paragraph of up to 2,000 characters. Line breaks become spaces. You can only answer a wait that names you. If the question changed or somebody answered it in another window, nothing is saved and your text stays in the box.

Answering works in the default view, without **--edit**. Any process on your computer that can reach the dashboard's port can answer for you, but it cannot change anything else. The demo shows a command to copy instead. So does a protected workspace, unless you start it with **--edit**.

## Update sources

Open **Pick up here** in an issue’s **Full** detail to see the latest note, task change, workflow result and PR update, plus open sessions and pending handoffs. A quiet session has no recent heartbeat. Verify its state before continuing. Updates show the reported outcome, timestamp and source next to each task or pull request. Pull request updates also show the recorded commit, linked tasks and evidence when available. Use **Read full update** for longer notes. In the default view, **Copy handoff** includes the full text, including notes. The opt-in resume view replaces it with **Preview handoff**, which excludes notes. It neither transfers a claim nor sends data to another tool. [Switch assistants](assistants.md#switch-assistants) for explicit ownership transfer.

Entries under **What happened** show the reporting user, agent and source. Older records can show **Source unknown**. Use `dailies --origin "Release pipeline" note APP-42 "Build queued"` or set `DAILIES_ORIGIN` for a custom integration. The event field is `origin`. It describes the reporting path, separate from review authority and session ancestry. Labels are self-reported. Verify the linked revision and evidence independently.

## Follow agent activity

Open **More → Assistant timeline** to see reported workflow attempts from the past hour. Choose a wider window, select a project, or search by issue, link, or contributor. Select a lane to see its attempts, their results, and who reported them. **Open issue** opens the associated task tree and timeline.

[![Overlapping workflow lanes and a failed unit-test retry](images/web-activity.png)](images/web-activity.png)

The chart uses the existing workflow timers. **Reported step time** includes all workflow intervals in the selected window on the current page, including omitted history. **Elapsed with activity** counts overlapping intervals once. A pause or missing heartbeat can leave a gap. Workflow results and task completion are tracked separately.

Use `dailies begin`, `dailies pulse`, and `dailies end`, or wrap a command with `dailies time`. The chart displays up to eight recent issues per page, four lanes per issue, and up to twelve attempts per lane. Running work gets priority. [Native assistant hooks](assistants.md#native-hooks) report tool time separately. The tool total counts overlapping intervals once. The issue timeline has the remaining history. The agent activity view is the first piece of the 0.5 design in this development build.

## Estimate remaining effort

Open an issue, choose **Full** and select **Time so far**. In the demo, open **Launch checks**, then **REL-17**, then choose **Suppose the hold clears**. The scenario reads the same local records and makes no changes to the issue.

[![A forecast based on ten completed sample runs, conditional on the test environment recovering](images/web-forecast.png)](images/web-forecast.png)

The view checks up to 60 recent issue summaries in the same project. A sample must use the same declared lane and step sequence, the same recorded policy digest, and the same outstanding task and test counts at the checkpoint. Each completed issue supplies at most one sample. Pauses and time without a recorded step do not add to active effort. Recorded retries contribute to effort. Incomplete or stopped histories are excluded.

The estimate uses ten qualifying samples. P50 is the fifth shortest remaining duration, and P80 is the eighth. Open **Estimate evidence** to see the sample issues. If work is paused, stale, running in parallel, or lacks comparable history, the view explains why it cannot show a range. The delivery section stays separate from active workflow effort. The existing per-issue CLI estimates keep their original method.

## Trace an issue to its parent feature

In the demo, open **Platform**, then **PORTAL-200**. Choose **Full**, then **Related issues**. Open **Authentication and recovery** to follow its child issues, including **SEC-18** from the Security project. The total includes tasks on the selected feature and every descendant. [Organize linked issues](hierarchy.md)

## Check a branch before pushing

In the demo, open **Platform**, then **API-142**. Choose **Full**, then **Release checks**. Dailies calls these checks Preflight. The team requires 95% coverage on changed executable lines and a passing unit suite. Open **Inspect reported uncovered lines** to see where coverage is missing. Switch to **WEB-87** to see a passing report or **DATA-33** to see what the dashboard looks like before anyone submits evidence.

[Set team standards and import results](preflight.md)

## Inspect repository evidence

Open **Repositories** in an issue’s **Full** detail to compare reported source and target revisions, review evidence, and checks. In the demo, **GH-52** has two reported changes. One source is offline, so its last available observation is labeled with its timestamp. [Import an observation](repository-status.md)

## Change appearance

Open **More → Appearance** and choose **System**, **Light** or **Dark**. System follows your device setting. Your choice applies to every browser you use with this workspace. In the demo and in protected workspaces, only the current browser remembers it.

## Change settings without the browser

The appearance, the order of the issue list and an issue's [place in your lists](#sidebar-priority) can also be set from a terminal, a script or an assistant. An open page follows within a few seconds and keeps your place.

```sh
dailies settings
dailies settings issue-order due
dailies settings appearance dark --preview
dailies settings issue-order --undo
dailies settings issue-order --history
dailies settings sidebar-priority pinned --issue APP-7
dailies settings sidebar-priority
dailies settings sightline-link https://plan.example.com
```

`dailies settings` lists each setting with its current and allowed values. `--undo` returns to the value before the last change, so running it twice brings the change back. The history shows who changed a setting, when, and whether it came from the screen, the command line, the API or [an assistant through MCP](mcp.md#what-an-assistant-can-do). The last 500 changes to each setting are kept. Add `--json` for output a script can read.

`sidebar-priority` has a value for each issue, so name one with `--issue` to change it. Without `--issue`, Dailies lists every issue that is pinned or deprioritized.

Settings are yours alone. They stay on this computer and are not part of a [backup](recovery.md) or team sync.

### Use the local API

A script can read and change the same settings while the web view is running. Start it on a fixed port, such as `dailies web --port 8765`. The API is off until you create its token:

```sh
token=$(dailies settings --api-token)
curl -H "Authorization: Bearer $token" http://127.0.0.1:8765/api/settings
curl -H "Authorization: Bearer $token" -H "Content-Type: application/json" \
  -d '{"name": "issue-order", "value": "due"}' http://127.0.0.1:8765/api/settings
```

| Request | Result |
| --- | --- |
| `GET /api/settings` | Every setting with its value, allowed values and revision. |
| `GET /api/settings?history=issue-order` | Changes to one setting, newest first. For `sidebar-priority`, add `&issue=APP-7` for one issue. |
| `POST /api/settings` with `name` and `value` | Changes it. Sending the same value again changes nothing. |
| `POST /api/settings` with `name`, `"undo": true` and `revision` | Returns to the value before the last change. |
| Either change with `"name": "sidebar-priority"` and `issue` | Applies to that issue. |

Add `"preview": true` to see the result without saving. Add the `revision` you last read to avoid overwriting a newer change. If somebody changed the setting first, the answer is 409 and includes the current value. An unknown name or value gets 400, and a missing or wrong token gets 401.

The API answers only on this computer and refuses requests from other websites. Keep the token private. `dailies settings --api-off` deletes it and turns the API off.

[![Portal milestones in dark mode](images/web-dark.png)](images/web-dark.png)

## What's new

Select **What’s new** in the header (the megaphone on smaller screens) or click the version in the footer. **Updated** is the date recorded for that build. The check time inside the dialog tells you when Dailies last reached PyPI.

[![Searchable Dailies release history with version dates, issue links and commands](images/web-changelog.png)](images/web-changelog.png)

Search for `wait`, `#60` or a version. Select a command to copy it, or an issue number to open its GitHub discussion. Escape clears a populated search in Chromium. Press it again to return to work. The installed history and [standalone demo](#open-the-demo-without-a-web-server) work offline.

Automatic PyPI requests are off by default. To opt in, run `DAILIES_UPDATE_CHECK=1 dailies web`. While visible, the dashboard then checks at most once per day per local profile. A dot on **What’s new** signals an update. **Check for updates** refreshes on demand. Only the terminal can [apply a chosen version](start.md#check-for-updates).

The server requests the public `dailies-tracker` metadata from PyPI. No work, project, user or database fields are sent. It caches the result and check time in `~/.cache/dailies/pypi.json` for 24 hours, including failed attempts. On 0.5.0, automatic checks are on by default. To disable them, start with `DAILIES_UPDATE_CHECK=0 dailies web`. Manual checks remain available. The server demo skips automatic checks and the standalone file omits network checks entirely.

## Choose a port

```sh
dailies web --no-open --port 8765
```

Open the printed URL on this computer. Omit `--port` to choose an available port. Dailies binds to `127.0.0.1` and serves the page and its assets locally. Anyone with local access to that port can read the displayed work. Stop the server with **Ctrl+C** when you finish. The demo uses an isolated temporary database.

## Local identity

The preview adds `workspace_id`, `issue_id` and a `task_id` on each task in `dailies show KEY --json` and the live work view’s issue response. Continue using the short issue key and numeric task ID in commands. One local store represents one personal workspace across repositories. Projects organize work inside it and share the same access boundary.

Independent stores give identical keys different IDs. Each new issue gets a random `issue_id` when it is created, so two copies of one database give different IDs to issues added after the copy. Issues created by an earlier version keep the ID they already had. `dailies project list --json` returns a permanent `id` for each project in the same way. IDs appear only in JSON.

A backup or restore keeps the workspace, project, issue and task identities, including the existing event feed source and sequence. Divergent copies can still reuse event sequences and share a `workspace_id`. Never combine writers or treat these IDs as permission to sync. Demo responses omit private identifiers. The local database still uses schema 6.

## Web performance

Each status group sends its first 10 rows. **Show all** asks for the rest of that group, 50 at a time. Unchanged requests return an empty 304 response. The milestone view reuses the latest project’s task projection and replays only changed issues during the same local day.

Run `python -B check_scale.py` from the checkout. The fixture exercises 1,000 issues, 100,000 tasks and more than 280,000 events. It verifies live changes, page and payload limits for the fixture, and reports cold response times and the 95th percentile of update times, including workflow lanes. These measurements cover the local API.

The project detail and daily summary views read the current SQLite snapshot on each changed request. Portfolio totals use the original scan order. When two issues changed at the same instant, the later substantive event wins the tie. Paused work in the focus list and the CLI briefing follows that same rule. Routine check-ins keep their timeline timestamps without moving an issue ahead. Search, alternative ordering and project-specific briefings still use the database for paging. Timers, waits and reading positions refresh independently of the stored issue text.

The server keeps a single index of unchanged summaries from the latest scan. It admits up to 12,288 summaries, each at most 4,096 characters, with a combined limit of 8 MiB of UTF-8 source text. Decoded Python objects and concurrent requests use additional memory. Larger rows and overflow are decoded on demand. An identical revision with different text is always decoded again.

Projects tallies tasks and statuses together for each project. Projects and the daily summary read titles directly from issues that need attention. Refreshes still check current summary content and recalculate time-sensitive states, even when only the clock changes.

The scale exercise also checks 10,000 synthetic summaries in a separate database with one real issue receiving updates. It compares the first and last warm responses with fresh reads, verifies unchanged requests and reports latency across 20 warm updates.

For a comparison, run the same fixture on both revisions with the same Python version on an idle machine. Alternate revisions for three pairs of runs. For portfolio, project, milestone tasks, briefing and activity, each run reports the median and range of five requests with fresh application caches, then median and p95 over 50 updates with shared caches. SQLite and OS file caches may stay warm. The first and last updates must match a fresh read. Fixture responses must stay under 64 KiB.

Aim for warm p95 below 100 ms per view. Record the median of the three p95 values and any outliers. Keep timing advisory until repeat runs on a dedicated runner establish its variability. Correctness and payload checks run in CI. See [scale report and team limits](maintainers.md#read-the-scale-report) for peak memory, sample counts and nearest-rank p95.

### Withdrawing a note

Use the [local note withdrawal command](recovery.md#withdraw-a-note) to replace the body of a specific issue or task note. Refresh the timeline and **Pick up here** to confirm the marker. Review earlier handoffs separately.

Under **What happened**, find **Note withdrawn** and choose **Check delivery**. This read-only window refreshes every five seconds while open. It shows the first recorded attempt to send the original note to each named hook. A failed refresh clears the last result. Press **Escape** to return to the issue.

![Withdrawal delivery showing a pending hook, a filtered subscription and an accepted withdrawal](images/web-withdrawal.png)

**Unconfirmed** means the hook advanced without a receipt for this withdrawal. Check with the recipient, especially for older deliveries. **Filtered** needs follow-up even if the hook has processed more recent work. **Hook accepted** means the process reported success. Confirm deletion separately with the recipient. See [how the delivery report works](hooks.md#check-withdrawal-delivery) for limitations and the matching CLI command.

### Publication paused

A notice above your local work shows how many publication pauses remain. Run `dailies sharing status` against the same database to inspect each ID. The dashboard remains available for local review. The team report reads existing snapshots independently. [Review publication before resuming](recovery.md#pause-publication).

## Watch a group of issues

Open **More → Daily summary**. The top bar shows completed tasks divided by current leaf tasks. Delivery is counted separately. Choose a project to see its approved milestones, today's finishes, blocked task counts and unassigned work. Select a milestone to open its issues and tasks in the project. Review indicates an approved task has left scope.

Open **Choose issues to watch** and use **+ Watch** beside an issue. Combine up to 25 issues, even across projects. The project filter changes the list and the daily summary. They leave the watchlist intact. In an ordinary workspace, bookmark the page to keep a view. Give each bookmark a name. The URL contains the issue keys and belongs on this machine. Keep it private. Protected workspaces keep the selection in the current page only.

```sh
dailies rollup API-24 WEB-14 QA-12
dailies rollup API-24 WEB-14 QA-12 --json
```

Duplicate keys count once. A 1/1 issue and a 1/9 issue together show 2/10 or 20%. Unplanned issues have no tasks to count. Missing keys are flagged. **Clear watchlist** returns to the overall view. The standup text still covers the daily project scope.

**Time remaining** uses each unfinished issue’s own timed tasks. Sequential adds their ranges. Fully parallel takes the longest remaining range at each endpoint. These are scenarios assuming uninterrupted work. Neither predicts review, future waits or release dates. If any unfinished issue lacks a usable range, inspect its status and timing reason. No combined estimate is shown for partial evidence.

**With dependencies** models one worker per issue. Independent issues can run together. By default, an issue starts when its prerequisites finish. Expand **See task order** to find the first issues and what follows each one. For example, if API and design each take two minutes and the web change needs both plus one minute of work, the group needs three minutes with dependencies. The five-minute sequential and two-minute fully parallel comparisons ignore the links.

![A five-issue watchlist with API and UI first, followed by web and verification work](images/web-order.png)

In this five-issue example, the checklist can run alongside the web change. The longest chain runs from API-24 through WEB-14 to QA-12. Plan for 31–37 minutes of uninterrupted task work if those independent issues have people available.

Dailies looks only at remaining tasks and the current local workspace. Completed tasks cost zero additional time. Confirm the actual acceptance conditions and delivery separately. Under **Check dependencies**, inspect the affected issues with `dailies depends KEY`. Add missing prerequisites to the watchlist, plan unplanned issues or resolve ambiguous references and cycles before relying on the order. Unknown timings can still show the order.

Expand **Dependency impact** to see which prerequisite affects the most
unfinished issues in this selection. In the example above, API-24 affects
WEB-14 and DOC-4 directly, plus QA-12 through WEB-14. Each affected issue
counts once, even when several paths reach it. Ties have equal reach.
Review any cycles first. A cycle prevents a task order estimate. Missing
or ambiguous links can hide additional impact. Check the acceptance
conditions before calling any of these issues blocked.

The CLI shows the same counts and keys. In JSON, `order.impact.ranking`
lists prerequisite keys, direct dependents and all affected issues.
`order.impact.cycles` lists members of all detected cycles. A prerequisite
never counts itself. To include received reports, use the separate
[team comparison](team-dashboard.md#rank-dependency-impact).

In `rollup --json`, `order` is null when no unfinished issue records dependencies. Otherwise `first` lists issues with no remaining task prerequisites, `after` lists each subsequent `key` and its `needs` in dependency order and `seconds` gives low, midpoint and high estimates or null. A nonempty `problems` map withholds the order. The result never includes private condition text.

### Overlap part of an issue

Suppose API has two minutes left. WEB has three one-minute tasks. Only task 4, the error screen, needs the new API. [Select that task on the requirement](hierarchy.md#link-tasks-to-a-requirement), then run `dailies rollup API WEB` or open **See task order** in Briefing or a saved dashboard.

| When | API | WEB |
| --- | --- | --- |
| First two minutes | Finish the API | Work on two independent tasks |
| Third minute | No tasks left | Check the error screen |

That is **three minutes with dependencies**, compared with five minutes if the whole issue waits. This assumes each worker picks up available tasks on their issue. A task with two prerequisites waits for both and counts once. The order covers task work only. Check actual waits and confirm delivery separately.

![Watchlist showing two WEB tasks in parallel with API work and one after it](images/web-overlap.png)

In `--json`, each `order.after` entry still has the prerequisites for finishing the issue. When tasks can start at different points, `groups` lists each count (`tasks`) and its prerequisite keys (`needs`). An empty list means there is no remaining prerequisite in this model. Groups describe requirements, not a fixed sequence. If timing evidence is incomplete, the groups still appear without a duration.

A finished task stops adding time to its link. Reopening it restores the constraint. If a selected task becomes a group or leaves scope, review the selection in **Hierarchy** and update it before relying on the estimate.

## Issue context

Put the purpose under the title so someone returning after a few days can understand the work before reading its history. Explain who benefits and what will count as success.

```sh
dailies plan SHIFT-1 "Two-shift continuity" --description "Let Manila verify a fix while New York keeps ownership."
dailies describe SHIFT-1 "Manila checks the exact revision New York sent. Both shifts can see when New York acknowledges the results."
dailies show SHIFT-1 --json
```

Choose **+ Description** or **Edit description**. The default browser copies a terminal command. With `dailies web --edit`, saving checks that the issue hasn't changed. Use up to 2,000 characters across 32 lines. Keep short-lived progress in notes. Description revisions are routine issue notes, so they do not promote an issue in the work list. A legacy issue note starting with `Issue context · ` also supplies context.

Clear the field or run `dailies describe SHIFT-1 --clear` to remove it from the heading. Earlier text stays in history and may appear in event exports or backups. Withdraw sensitive notes individually. Keep private data out of descriptions.

## Local attachments

Save a screenshot, test report or design file alongside the issue. Inspect its contents and filename first. Dailies stores a copy inside the database. It does not inspect binary files for personal data or remove image metadata.

```sh
dailies attach SHIFT-1 --add screenshot.png
dailies attach SHIFT-1 --json
dailies attach SHIFT-1 --get ID --output review.png
dailies attach SHIFT-1 --remove ID
```

Use the ID from **Local files** below the issue title or the CLI list. Each copy gets a new ID. Save to a new path in a private local folder. Protected workspaces disable file export. The web view lists metadata only. No uploaded code runs. Files are excluded from event streams and team reports. Local backups include them. Removal deletes the current copy and leaves an audit event. Older backups and exported files can still contain the bytes.

### Export a local revision

Choose the exact revision ID and a new destination. Dailies writes a temporary
copy in the destination folder, then creates the requested name with a hard
link. If another program saves there first, its file stays intact. If the
filesystem cannot create hard links, choose another private local folder.

After an abrupt exit, check the destination before retrying. A complete export
may already exist. An interrupted process can also leave a temporary directory
containing a partial or complete copy named `output`. Keep the directory private.
Review its contents and ownership before removing anything. Avoid synced folders.


By default keep up to 50 file copies per issue, including earlier revisions, each between 1 byte and 10 MiB. Deleting files can free database space for reuse without shrinking the database file.

## Shift receipts

**Action open** in the inbox starts at the latest receipt. **Handoff elapsed** in
the local shift history starts at the original request. For example, if Sam asks
at noon and Maya records receipt at 1 pm, at 1:15 pm Maya has had 15 minutes to
decide and the handoff has taken 1 hour 15 minutes. Reassignment starts a new
action. Reading and snoozing leave both clocks alone.

Reopen the view for a fresh snapshot. These are elapsed times, never measured
effort. After acknowledgment, decline or cancellation only the final total
remains. A future start shows as unknown until the clock catches up.
`dailies shift APP-7 --json` adds `elapsed_seconds`, `action_seconds`,
`next_actor` and `prompt` when a receipt exists. A closed shift has a null actor
and action age. Inbox handoff rows include only the action age in whole seconds
alongside the existing metadata.


**Inbox → Needs you** shows who needs to act on a local handoff. For example, if Sam asks Maya to verify a fix, Maya sees the request. If Maya asks a question or returns a result, Sam sees the next action. Reassigning replaces the request. Declining, cancelling or acknowledging closes it. Participant labels must match exactly, including case. They are self-reported.

Run `dailies inbox --filter needs-you --user Maya` to check Maya’s local view. In JSON, a handoff has `shift: true` and no task number. Run `dailies shift APP-7` for the current receipt. Reading or snoozing an alert only changes the inbox. It never accepts work, transfers ownership or snoozes a subsequent step.

With the handoff preview enabled, open the alert to compare the sent plan with the current one. **Use current plan** shows the latest scope. **Review sent plan** returns to the latest request or returned result. If the plan changed, ask for a refreshed request or result before proceeding. Without the preview the link opens the issue. Old links always resolve against current local history. The link contains only the view, issue key and handoff flag.

Rehearse handing work from one shift to the next on **one local database**. With `DAILIES_CONTINUITY=1 dailies web`, open **Preview handoff → Current local shift history** after the first request. The history shows the latest 20 receipts. The shareable plan text omits the local journal.

Suppose Sam needs Maya to verify a fix. Use a disposable issue created with `--user Sam`. Review the plan first. Replace PIN with the reviewed pin and R1, R2 and so on with the latest receipt printed by the previous command.

```sh
dailies handoff APP-7
dailies shift APP-7 request --mode verify --to Maya --user Sam --pin PIN --message "Check the empty cart"
dailies shift APP-7 receive --user Maya --receipt R1
dailies handoff APP-7 --pin PIN
dailies shift APP-7 accept --user Maya --receipt R2 --pin PIN
dailies shift APP-7 return --user Maya --receipt R3 --pin PIN --message "Empty cart verified"
dailies shift APP-7 ack --user Sam --receipt R4 --pin PIN
dailies shift APP-7
```

Verification keeps Sam accountable. A request using `--mode transfer` changes ownership on acceptance. The original sender acknowledges the results. Neither operation starts a timer. Participants are self-reported labels. This sends no message and grants no permission. Avoid sensitive content. The local journal persists in the database and backups.

Before acceptance the sender can cancel or reassign, and the recipient can decline or request clarification after receipt. If the reviewed plan changed, the sender must review a fresh pin and reassign with `--to`, `--message`, `--receipt` and `--pin`. After a change to returned work, repeat the return with the current reviewed pin. A competing action using an old receipt fails. Read the latest state before deciding how to proceed.

## File history

Open **Local files** under an issue title to see which copy is current, the source and date of edits, and outstanding candidates. Read the full revision IDs with `dailies attach SHIFT-1 --json`. An ID always refers to one copy, even if you use the same filename again.

| Goal | Command |
| --- | --- |
| Retain the exact copy reviewed | `dailies attach SHIFT-1 --pin ORIGINAL --reason "Review of build 38"` |
| Save a change based on that copy | `dailies attach SHIFT-1 --add report.txt --base ORIGINAL` |
| Compare two revisions | `dailies attach SHIFT-1 --compare CURRENT CANDIDATE` |
| Accept a combined edit | `dailies attach SHIFT-1 --add merged.txt --base CURRENT --resolve CANDIDATE --reason "Keep both fixes"` |
| Choose the candidate unchanged | `dailies attach SHIFT-1 --restore CANDIDATE --base CURRENT --resolve CANDIDATE --reason "Keep the updated screenshot"` |
| Restore an earlier copy | `dailies attach SHIFT-1 --restore ORIGINAL --base CURRENT --reason "Return to the reviewed design"` |

Replace the uppercase IDs with the ones from your local issue. Adding without a base starts an independent file. When someone has already updated your base, your change becomes a **candidate**. Compare it with the current copy before resolving. Resolution requires the current ID and keeps both parents. If another change arrives, review again. A restore makes a new revision. The original pin stays with the original copy and grants no approval.

The CLI shows a unified diff for printable UTF-8 files up to 16 KiB and 300 lines each. Binary files, larger files and protected workspaces show metadata only.

For an explicit local comparison, a separate Python process receives two verified bodies through a pipe. The CLI supplies the revision labels after the worker finishes. The worker receives no database connection, project name or file path. It compares literal text without resolving URLs or interpreting markup. The five-second timeout or an unavailable worker leaves the result at **Metadata only**. In JSON, a null `diff` means no preview, an empty string means identical content, and **Line endings differ.** flags a newline-only change. Protected workspaces skip the worker and never read file bodies for comparison.

This process runs as the same OS user. Python isolated mode and a reduced environment do not provide an operating system sandbox. The comparison is for local evidence only. Team file receipt stays disabled.

Add `--reserve-mib 500` to an add or restore to request a 500 MiB free-space floor. The local check budgets twice the file size plus 1 MiB before writing. Other applications can still use space during a save. Check the destination before saving a copy. A pin or version history prevents ordinary removal. The default 50 slots include all revisions, with one reserved per open candidate for resolution. Each revision has an independent ID. Identical new copies on the same issue reuse storage. This preview has no automatic purge, managed retention or cross-device exchange. Use the matching preview for every writer. Older clients do not understand retention or revision metadata.

## Evidence storage

Run `dailies attach SHIFT-1 --usage` or open **Local files**. Each new attachment has its own ID and history. Dailies compares exact content on the same issue before saving a second copy. Ten identical 10 MiB images use 10 MiB of file content, plus database overhead. A changed image requires another copy. Identical files on different issues or workspaces stay separate.

Logical bytes count every revision. Stored bytes count each shared payload once plus any older inline files. Saved bytes are the difference. These figures exclude database pages, indexes, journals and backups. Use `dailies storage` for physical database allocation. An older inline file remains readable and keeps its original space. Deleting one reference leaves the other references intact. Removing the last eligible reference frees its content for database reuse. Pinned and versioned files remain protected against ordinary deletion.

Run `dailies attach SHIFT-1 --verify` to read each revision and check its bytes against its recorded SHA-256 digest. This command also counts unreferenced shared payloads. It returns 1 when a discrepancy needs investigation. Missing content appears as **Unavailable** and contributes no bytes to the issue totals. Save a backup for investigation and compare against a trusted prior copy. Verification never deletes or repairs data and cannot authenticate an author or detect coordinated replacement of both the bytes and their recorded digest.

## Attachment limits

Use `dailies attach SHIFT-1 --limits` to see the source, count and space budgets. Before you save a new file, run `dailies attach SHIFT-1 --check screenshot.png`. It reads the proposed file locally and estimates additional file bytes without creating a revision. Check again if another writer saves something. The actual save checks available space and the current limits inside the database transaction.

For a team profile, add the optional `attachments` mapping alongside `stages`. This example uses the defaults.

```yaml
version: 1
teams:
  studio:
    revision: '1'
    stages: [build, review, release]
    attachments:
      enabled: true
      max_file_mib: 10
      max_revisions: 50
      max_issue_mib: 500
      reserve_mib: 0
      warn_percent: 80
```

Save as `studio.yaml`. Start a local plan with `dailies plan ST-1 "Review the prototype" --config studio.yaml --team studio`. Local plans retain their selected profile. For existing managed projects include the mapping in the [signed rollout](rollouts.md) alongside the required review rules. A changed policy needs a new revision. Current storage rules apply even when earlier delivery checks are retained.

| Limit | Meaning |
| --- | --- |
| enabled | Set to false to pause new copies and restores. Existing content remains readable. |
| max_file_mib | 1–64 MiB per file. Link a larger build to its exact external revision. |
| max_revisions | 1–200 copies per issue. Each unresolved candidate also reserves one slot for its resolution. |
| max_issue_mib | 1–12,800 MiB of file contents per issue. Duplicate content reuses bytes but still counts toward revisions. |
| reserve_mib | Minimum free space to leave on the volume. A higher CLI reserve takes precedence. |
| warn_percent | 1–100. Show a warning when either reserved and used revision slots or file bytes reach this percentage. |

Lowering a limit never deletes existing evidence. A project above budget may require a reviewed policy change before resolving a conflict. This check covers issue attachments on this device. Other programs, backups, journals, provider quotas and remote devices can consume additional space.

### Project attachment budgets

Suppose a project has 30 issues. A 500 MiB limit on each one still allows nearly 15 GiB of local files. To cap the whole project at 2 GiB on this device, add `max_project_mib: 2048` under `attachments` in the team YAML above. Omit it for no project cap. Use a positive whole number of MiB up to 4,294,967,296.

Use a [managed rollout](rollouts.md) to cover **every issue** in that project, including older plans. A standalone profile only checks writes made under that profile. Both count the retained attachments of **all** issues in the same project in this database. A managed baseline can prevent the cap from being removed or increased.

1. Open **Local files → Check project budget** on an issue with a cap. The result is a point-in-time measurement. Choose **Recheck project budget** after another writer saves.
2. In a terminal, run `dailies attach ST-1 --limits --json`. Under `project_usage`, inspect `stored_bytes`, `limit_bytes`, `remaining_bytes`, `over_bytes` and `warning`. This section is absent without a cap.
3. Run `dailies attach ST-1 --check screenshot.png` before adding a file. This does not reserve bytes. Dailies checks the current budget again inside the save transaction.

Dailies checks the project in each file owner's issue summary against its original plan. A missing summary or a different project makes the total unreliable. In either case, budget checks and capped saves stop across this workspace. Keep the original database and [restore a verified backup](recovery.md) into a new workspace to rebuild summaries. Confirm your latest changes are present and recheck the budget before retrying.

Each retained version counts. Identical pooled content within one issue counts once. A second issue storing the same file consumes its own bytes. Older inline copies count individually. At the limit you can reuse an existing payload if revision slots remain. Above the limit new saves and restores pause until usage or policy changes. Existing files remain available. Respect pins and retention rules.

This budget covers local file contents only. Database overhead, profile photos, cloud quotas and copies on teammates’ devices are separate. Two disconnected devices can each use the full budget.

## Corrections

Use **Correct title** beside an issue or task to fix its wording. Explain
the change so a teammate can follow it in the timeline. In read-only mode,
copy the command to run locally. With `dailies web --edit`, save directly.

Read `event_count` from `dailies show APP-7 --json`. If it is 12, for example,
the following corrects task 2. Omit `--task 2` to change the issue title.

```sh
dailies correct APP-7 --task 2 --title 'Verify the handoff' --reason 'The receiving shift verifies the fix' --revision 12
```

Use the issue event count, not the team policy revision. If another update
arrives, review it and read the count again. Each correction records the
old and new titles, reason, time, actor and source. To undo one, submit
another correction. Earlier handoffs keep the original wording and flag
the change on comparison.

Corrections leave task IDs, timing, status, test results, external records
and approvals alone. Original text stays in history. For sensitive content,
stop sharing and use the withdrawal process where supported. A title correction
cannot erase exposed data.

## Discussions

Select **Discussions** on a local issue, **Discuss** on a task, or **Discuss
revision** beside an attachment. Start the server with `dailies web --edit`
to post. A discussion on an older file continues to reference that exact
revision. You cannot remove a cited file through ordinary cleanup.

```sh
dailies thread APP-7 --new 'Shift handoff' --task 2 --text 'Which revision did you check?' --request-id handoff-7
dailies thread APP-7 --json
```

The discussion editor supports paragraphs. In the CLI, quote text that contains line breaks. Messages support up to 2,000 printable characters, including line breaks in the limit.

Use the returned message ID in place of ID below. For files, replace
`--task 2` above with `--file REVISION_ID`. Use a unique request ID for
each new message and reuse it on identical retries only.

```sh
dailies thread APP-7 --reply ID --text 'I verified revision 3.'
dailies thread APP-7 --show ID
dailies thread APP-7 --resolve ID
```

**Copy local link** opens the page containing the selected reply on the same
local server. Use **In reply to** to see the parent. Read up to 20 entries
per page with `--page 2` and reply up to eight levels deep. Use `--reopen`
before replying to a resolved thread. Subject and body limits are 150 and
2,000 printable characters on one line, respectively.

Messages live in the local database and its backups. Only the operation
and reference enter the event feed. Treat user labels as self-reported.
Follow, mute and reset save local preferences for each viewer. They do
not send notifications or share the thread. Keep sensitive material out
of messages.

To fix a message, choose **Correct message** and explain why. In the CLI,
read its current revision with `dailies thread APP-7 --show ID --json`,
then use `dailies thread APP-7 --correct ID --revision 1 --text 'I checked revision 4.' --reason 'Wrong version number'`
if the message is still at version 1. A concurrent correction stops the
save. The link stays the same. Original and intermediate versions remain
in the database. Anyone with local edit access can correct a message.

## Personal inbox

Open **More → Inbox**. **Needs you** lists current waits
addressed to your local user, even for deferred issues. **Following** shows
one entry per discussion you started, replied to or explicitly followed. It
also lists answers to your own requests until the task moves on.
Open the subject to focus the exact task or latest reply from someone else.
Opening an item leaves its read status alone.

- **Mark read** clears that alert. The request stays visible under All and
  Needs you until the task stops waiting on you. Only an
  [answer](#answer-a-request), **End wait** or a separate task change can end the wait.
- **Snooze 1 hour** silences one item. Use **Snoozed** to wake it earlier.
  A new reply gets its own unread status and replaces the earlier digest.
- **Mute** in a discussion hides it from Following. **Reset** returns to
  automatic participation. Muting a discussion cannot hide a direct wait.
- The page checks periodically while visible. Choose **Refresh** inside
  the inbox to update its contents. The server must be running with
  `dailies web --edit` to save changes.

### Set local quiet hours

Expand **Profile** in the inbox. Set a display name, optional role, time
zone and quiet hours. The default is UTC with no quiet hours. A schedule
from 22:00 to 07:00 silences the badge from 10 pm until 7 am in that zone,
including daylight-saving changes. Inbox timestamps show the UTC offset for each event in your chosen zone. The inbox stays available. On return,
one count covers outstanding unread items. There are no desktop alerts,
email deliveries, remote photo requests or cross-device notifications.

```sh
dailies profile
dailies profile --name 'Sam Kim' --role 'Reviewer' --zone Asia/Manila --quiet 22:00-07:00 --revision 0
dailies inbox --filter needs-you
dailies inbox --filter unread --page 1 --json
```

Use the revision reported by the first command. An untouched profile is
version 0. To turn quiet hours off, supply `--quiet ''` and the current
revision. Use `--reset --revision N` to restore all profile defaults.
Use the full item ID from the inbox in these examples.

```sh
dailies inbox --read ID
dailies inbox --unread ID
dailies inbox --snooze ID --minutes 30
dailies inbox --filter snoozed
```

Names and initials are local display preferences. Roles do not grant
permissions. The CLI and browser use the same local user label by default.
Use `DAILIES_USER` consistently to keep the same viewer when switching tools.
Profiles and receipts are kept separately from issue events in the same
database and its backups. Anyone with direct database access can read them.

## Saved dashboards

Open **More → Dashboards**. With
`dailies web --edit`, choose **New dashboard**. Give the layout a short
ID such as `handoff` and a title. The editor starts with your current
watchlist or selected project. Choose **Projects** or **Issues** and
enter one exact name or key per line. Check the sections you want and
move them with the arrows. Save to see live progress.

- **Task progress** combines planned tasks once per issue. An issue with
  no tasks contributes to the unplanned count. Delivery is separate.
- **Issue status** counts the matching work in each current state.
- **Needs you** lists the first 25 current waits directed to your user.
  Open the inbox for a longer list.
- **Work list** opens issues in the chosen order, 25 per page. Recent
  uses substantive changes. Roadmap, priority, start and due use planning
  fields, with missing values last.

An open dashboard refreshes every 15 seconds while visible. Automatic
updates pause when focus is inside the results. Use **Refresh** to check
immediately. Review any partial scope warning before reporting progress.
A renamed or missing project can leave an unmatched selection.

### Remaining work on a saved dashboard

Open **More → Dashboards**, choose a layout and select **Remaining work**. The snapshot shows task counts, delivery and the same [dependency timing as the daily summary](#watch-a-group-of-issues). Expand **See task order** for prerequisites or **Time by issue** for individual estimates and gaps. Your watchlist stays unchanged.

Use **Update estimate** to recalculate after work changes. Check the timestamp. The snapshot stays fixed while the dashboard sections below it refresh. The main **Refresh** button reloads the layout and closes the snapshot.

```sh
dailies rollup --dashboard handoff
dailies rollup --dashboard handoff --revision 2 --json
```

The CLI uses the pinned layout or the latest revision when there is no pin. Select **Earlier layout** or **Later layout** in the dashboard to estimate that specific revision. Layouts select current tasks, even for older revisions. JSON adds `dashboard.id`, `dashboard.revision` and `dashboard.captured` (Unix seconds). Use `--user` for a different local dashboard label. These labels are preferences, not access controls.

For an issue layout, missing keys are flagged and prevent a combined estimate. For a project layout, all selected projects must match and their combined membership must fit within 25 issues. Narrow a larger scope with a separate dashboard. The estimate reads the whole selection independently of pagination and widget choices. It never changes shared templates or published reports.

### Reuse a layout from the CLI

Save the following as `shift.yaml`. Replace the sample projects with your own.

```yaml
version: 1
title: Shift handoff
scope:
  projects: [Day, Night]
order: due
widgets: [progress, requests, states, issues]
```

Use `issues: [APP-7, APP-9]` instead of `projects` to track specific issues.
Choose 1–25 distinct selectors, up to 10,000 matching issues and up to
100 dashboards per local viewer. The five orders are `recent`, `roadmap`,
`priority`, `start` and `due`.

```sh
dailies views --validate shift.yaml
dailies views handoff --save shift.yaml --base 0
dailies views
dailies views handoff --json
```

Edit the YAML and save against the latest revision. A competing edit stops
the save. Keep your draft and compare it to the latest version before retrying.

```sh
dailies views handoff --save shift.yaml --base 1
dailies views handoff --diff 1 2
dailies views handoff --pin 1 --base 2
dailies views handoff --revision 2
dailies views handoff --unpin --base 2
dailies views handoff --restore 1 --base 2
```

Pinning keeps a layout, with live data. Earlier and later layouts remain
available. Restoring creates a new revision. A pin stays in effect until
you unpin it. Open a saved dashboard directly with the local URL fragment
`#view=work&dashboard=handoff`.

### Share a template

Expand **Share layout** or print the portable YAML with the CLI. It includes
only the schema version, order and section names. Check the template before
sharing it through an approved channel. No message is sent. A recipient
chooses a local ID, title and scope.

```sh
dailies views handoff --share > layout.yaml
dailies views review --save layout.yaml --title 'Release review' --project Day --base 0
```

Sharing templates is disabled for protected workspaces. Personal layouts
live in your local database and backups. Viewer labels and filters are
conveniences for a trusted local user. They do not enforce team permissions
or grant access to another device. Imported team snapshots are excluded.

## Dashboard reports

Open **Dashboards**, choose a saved view and select **Timing & reports**.
The preview shows a snapshot and the command for your layout revision.
To keep a copy, choose a new directory under an existing private folder.

```sh
dailies report launch --revision 1 --output ./launch-review
```

Open `launch-review/report.html` offline or read `report.md`. Both files
carry the same snapshot ID and UTC capture time. The revision pins the layout.
The command reads live work at export time, so a later export can differ from
the preview. Keep both files if you need the exact record.

Every report includes delivery and timing across the selected scope.
The work list includes issue titles across all pages when enabled. Requests
include task titles when enabled. Review those titles before sharing. Notes,
wait reasons and the underlying event log stay out of the report.
Resolve missing selections first. A publication hold blocks export and a
protected workspace disables reports. Existing directories are never reused.

The median uses measured active time. Subsecond and idle-capped samples
are excluded. The report counts missing measurements and skips whole issues
when their history would exceed the remaining 100,000-event budget.
The historical backtest estimates each measured task from the median of
the last 3–10 comparable tasks completed before its start on the same issue.
Test tasks have their own history. Mean absolute error measures the average
distance between these retrospective estimates and observed times.
It cannot tell you what forecast someone actually saw.

## Local kits

Keep a guide and checklist together on a dedicated issue. Use **Local files**
to review revision IDs. The preview CLI checks a pinned YAML manifest against
the same issue in one local snapshot. The YAML references local IDs. Use a portable kit bundle to share the reviewed text with a developer on another machine.

1. Add a small UTF-8 `.md` or `.txt` file with `dailies attach KIT-1 --add guide.md`.
2. Run `dailies attach KIT-1 --json`. Copy the revision's `id` and `sha256`.
   Pin the exact revision with `dailies attach KIT-1 --pin ID --reason "Review candidate"`.
   Pinned evidence cannot be removed through ordinary attachment removal.
3. Create `kit.yaml` with the actual project name, expiry date and copied values.

```yaml
version: 1
project: Store
expires: 2028-01-01
resources:
  onboarding:
    type: guide
    revision: "REPLACE_WITH_REVISION_ID"
    sha256: "REPLACE_WITH_DIGEST"
```

4. Attach and pin the manifest itself. Use its attachment ID for MANIFEST.

```sh
dailies kit KIT-1 MANIFEST
dailies kit KIT-1 MANIFEST --preview onboarding
dailies kit KIT-1 MANIFEST --json
dailies kit KIT-1 MANIFEST --withdrawn SHA256
```

The default output is metadata. An explicit preview quotes untrusted text.
Treat it as reading material. The command never installs files or runs code.
It accepts 1–16 named guides or checklists, each up to 32 KiB, with the same
size limit for the manifest. The unquoted date expires at midnight UTC.
A previous pinned revision remains selectable by its exact ID. Two revisions
of the same document cannot occupy different slots in one kit.

Repeat `--withdrawn` for known withdrawn digests, including a manifest digest.
These exclusions apply to that invocation only. A restored workspace blocks
inspection until publication holds are reviewed. A match says nothing about
the publisher or whether a newer withdrawal exists. Keep executable kits
disabled. Inspect assistant files separately with `dailies environment`.

### Review a portable kit

After attaching and pinning the manifest and its guides, export a new JSON file. Send the digest separately through the team's established channel.

```sh
dailies kit KIT-1 MANIFEST --export review-kit.json
dailies kit-review review-kit.json --project Store --expect SHA256
dailies kit-review review-kit.json --project Store --preview onboarding --expect SHA256
```

Replace `SHA256` with the bundle digest from the first command. The bundle carries the pinned text, original content digests, manifest digest, project and expiry. It excludes issue-local revision IDs and paths. Review compares the exact bundle digest when provided, verifies each resource and enforces the UTC expiry. Use `--withdrawn` to reject a known withdrawn bundle, manifest or resource digest. The receiver can review it without creating or opening a Dailies database. Only guides and checklists are supported, and nothing is installed.

### Sign a passive kit

On a system with POSIX private-file permissions, create a dedicated Ed25519 key in an owner-only directory. Give reviewers the public key through a trusted channel and identify the project it is allowed to sign for.

```sh
dailies policy keygen ./kit-publisher.key
dailies kit KIT-1 MANIFEST --export signed-kit.json --signing-key ./kit-publisher.key
dailies kit-review signed-kit.json --project Store --trust PUBLIC_KEY
```

Use the public key printed by key generation. Review requires that exact key on signed bundles. If you expect a signed kit, always pass `--trust`. An unsigned replacement is then rejected. The signature covers the project, expiry, manifest digest and every resource. For a known revoked signing key, pass its printed **Signing key SHA-256** value to `--withdrawn`. Keep the private key outside the shared folder. Team key assignment, rotation and up-to-date withdrawals come from your team's trusted channel. The verifier uses [the existing Ed25519 library](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/).

### Review against a signed publisher roster

A project can authorize multiple kit publishers with one signed roster. The team
authority uses a dedicated signing key and sends its public key and current roster
revision to recipients through a trusted channel. Keep the authority and publisher
private keys outside shared storage.

Save a roster as YAML. Replace `PUBLISHER_KEY` with a kit publisher's raw public
key from `dailies policy keygen`, and choose a future UTC expiry date.

```yaml
project: Store
revision: 1
expires: 2027-12-01
publishers:
  - "PUBLISHER_KEY"
withdrawn: []
```

```sh
dailies policy keygen ./kit-authority.key
dailies kit-roster roster.yaml --signing-key ./kit-authority.key --output roster-1.json
```

From 0.5.1.dev95, `kit-roster` prints the SHA-256 fingerprint of the signed JSON
file (`roster_sha256` in JSON). Send the revision and fingerprint through a trusted
channel independent of the shared folder. Keep the signed bytes intact, including
whitespace and line endings.

On the reviewer’s machine, replace both public keys below and set `ROSTER_SHA256`
to the independently confirmed 64 lowercase hexadecimal characters.

```sh
dailies kit-review signed-kit.json --project Store --trust PUBLISHER_KEY \
  --roster roster-1.json --authority AUTHORITY_KEY --checkpoint 1 \
  --expect-roster "${ROSTER_SHA256:?Confirm the signed roster fingerprint}"
```

Two valid lists can share a revision. A different fingerprint stops review
before any guide text appears. Confirm the current file with your team before
retrying. Keep `--expect` for the separate kit bundle fingerprint.

With a roster, `kit-review --json` reports `roster_sha256` and `roster_pinned`.
Require `roster_pinned: true` when your team requires an exact match. Omitting
`--expect-roster` preserves revision-only review. A match cannot prove freshness,
grant project roles or authorize installation of skills, hooks or plugins.

A new revision can add or remove publishers, including withdrawing all publishers
with `publishers: []`. Keep known withdrawn key, bundle, manifest and resource digests
in `withdrawn`. Recipients can add their own withdrawals with `--withdrawn`.
Publish a new file and communicate the new revision each time. A reviewer supplying
that revision rejects older files, wrong-project rosters, expired rosters and
publishers outside the roster. The verifier works offline and uses the supplied
checkpoint. The team's trusted channel provides confirmation that the checkpoint
is current.

## Profile photos

Initials work offline. In a preview environment with the `protected` and
`photos` extras installed, check `dailies info --json` for `"protected": true`.
Use the [protected workspace rehearsal](recovery.md) with synthetic data.
Ordinary SQLite workspaces use initials only.

Open **Inbox → Profile** with `dailies web --edit`. Select **Choose photo**,
check the centered crop and choose **Save photo** or **Discard**.
You can replace or remove it later. The importer accepts one JPEG or PNG
up to 5 MiB and 16 megapixels. It saves a 256 × 256 PNG in the local vault.
The original file, metadata, email, lookup hash and URL stay out of the store.

Read your revision first. Add `--preview` for a monochrome terminal crop.
The profile and revision stay unchanged. With `--preview --json`, the
`image` field contains the actual base64 PNG. Keep that output private.
Omitting `--preview` imports again and saves immediately. If the source
changes between commands the saved photo can differ. For Gravatar each
command requires separate consent and makes a separate request.

```sh
dailies profile --json
dailies profile --photo landscape.png --revision 0 --preview
dailies profile --photo landscape.png --revision 0
dailies profile --remove-photo --revision 1
```

| DAILIES_PHOTOS | Available sources in a protected workspace |
| --- | --- |
| `initials` | Hide saved photos and disable new imports. Removal remains available. |
| `local` (default) | Initials or a local file. No external lookup. |
| `gravatar` | Also show a one-time Gravatar import. |

Set this variable for the process that starts the dashboard or CLI. Unknown
values disable imports. This setting is a local preference. Anyone who can
change the process environment can change it.

For a voluntary lookup, use **Import from Gravatar** or run
`DAILIES_PHOTOS=gravatar dailies profile --gravatar --revision 2` in an
interactive terminal. The CLI prompts privately for your email. Before you
confirm, consider that Gravatar will see your network address and a
[hash of the normalized email](https://docs.gravatar.com/rest/hash/).
That identifier can reveal who you are. The app makes one
[image request](https://docs.gravatar.com/sdk/images/) after confirmation.
A missing image or failed request leaves the current profile unchanged.
Refreshing takes another explicit lookup. A discarded preview cannot recall
a request that already reached the provider.

Photos appear only for the current local viewer in this workspace. The same
OS account can select another viewer. A photo proves no identity or permissions.
A reset removes the saved thumbnail along with the other profile settings.
Existing backups retain their earlier contents. Team exports and issue events
exclude photos.
