# Dailies features and release status

**Guide build · 0.6.0 (released)** · Run `dailies --version` to compare your installation. [Check release notes](changelog.md) before using a newer command. [Back up your workspace](recovery.md#before-an-upgrade) before switching builds.

## What can I do in this build?

These options need 0.6.0 or later. On 0.5.0, start with [the 0.5 features](#added-in-05) or [upgrade](recovery.md#upgrade-from-05).

| Your question | Where to look |
| --- | --- |
| How far are we from a release? | Open [Briefing](web.md#watch-a-group-of-issues) and choose a project. Follow a milestone into Projects to [compare completed tasks and recorded deliveries](milestones.md#check-issue-delivery). |
| Does the backup match the team stream permissions I recorded? | [Check grants before restoring](recovery.md#check-stream-grants-before-restoring) with an independently saved checkpoint. |
| Which protected backup am I restoring? | [Check the saved backup ID](recovery.md#confirm-a-protected-backup) before creating a workspace. |
| What can I start now? | [Watch five issues](#five-issues-one-launch). Check prerequisites, then look for an owner or outstanding decision. |
| Can I keep this view? | [Save a dashboard](web.md#saved-dashboards) with local edits enabled. Choose **Remaining work** to capture an estimate for that layout. |
| What changed while I was away? | [Review your inbox](web.md#personal-inbox), [see concurrent work](web.md#check-parallel-work) or [resume a handoff](web.md#local-handoff-drafts). |
| Who else depends on this? | [Trace a dependency](hierarchy.md#trace-a-dependency) or [compare selected team reports](team-dashboard.md#rank-dependency-impact). Check freshness and confirm the match. |
| How far is my branch from its target? | [Compare committed work](repository-status.md#compare-a-local-branch) against a cached branch before opening a PR. |
| Which PR is open for this branch? | [Find open pull requests](repository-status.md#find-open-pull-requests) by repository, then explicitly refresh the selected PR for an issue. |
| How can a script report work? | [Read local changes](hooks.md#poll-a-local-subscription), [check approved counts](hooks.md#read-current-task-counts), [combine issues](hooks.md#combine-approved-issues), [find remaining work](hooks.md#find-remaining-work) or [post a scoped progress note](hooks.md#post-a-progress-note). These commands run locally. |

## Five issues, one launch

Three teams are adding receipts to checkout. They’ve agreed on the API fields and drafted the help page. **How much is left?**

**33% of tasks complete** · 2 of 6 done · 4 left

<progress aria-label="Completed practice tasks" value="2" max="6">2 of 6 complete</progress>

**0 of 5 issues delivered** · DOC-5 has its only task checked off. Delivery still needs evidence.

- **Next** · Finish API-1 so WEB-2 can use the fields. QA-3 can start in parallel.
- **Waiting** · OPS-4 has no prerequisite issues, but Riley still needs to approve the launch window.
- **Timing** · With an unresolved wait and too little timed history, Dailies withholds the combined forecast.

### Recreate the launch

Use a fresh Bash terminal outside an assistant session. This practice example runs in a subshell with a separate temporary database. Stop if setup fails. Your usual database selection returns when the subshell exits.

<!-- walkthrough -->
```sh
(
set -e
practice="$(mktemp -d "${TMPDIR:-/tmp}/dailies-launch.XXXXXXXX")"
export DAILIES_DB="$practice/launch.db" DAILIES_USER=Riley
unset DAILIES_TEAM DAILIES_CONFIG DAILIES_LANE
dailies plan API-1 "Return a receipt" --project Checkout
dailies plan WEB-2 "Show the receipt" --project Checkout
dailies plan QA-3 "Check a refund" --project Checkout
dailies plan OPS-4 "Pick a launch window" --project Operations
dailies plan DOC-5 "Update the help page" --project Support
dailies add API-1 "Agree on the fields"
dailies add API-1 "Return the fields"
dailies add WEB-2 "Render the receipt"
dailies add QA-3 "Verify the refund amount"
dailies add OPS-4 "Confirm the launch window"
dailies add DOC-5 "Draft the help page"
dailies done API-1 1 "Fields agreed"
dailies done DOC-5 1 "Draft ready for review"
dailies wait OPS-4 1 "Approve the window" --on Riley
dailies depends WEB-2 --add local:API-1 --condition "Receipt fields available"
dailies rollup API-1 WEB-2 QA-3 OPS-4 DOC-5
printf 'Practice database · %s\n' "$DAILIES_DB"
)
```

### See the same five in the browser

Copy the printed database path into the command below. Leave the terminal open while you explore. Press Ctrl+C to stop. The temporary folder contains only practice work.

```sh
DAILIES_DB="/replace/with/printed/launch.db" DAILIES_USER=Riley dailies web
```

Open **More → Daily summary** with **All projects** selected. Under **Choose issues to watch**, choose **+ Watch** for each of the five issues, then expand **See task order**. Compare the counts above. **Clear watchlist** returns to the overall view. [Save a layout](web.md#saved-dashboards) if you want to return to the same selection.

### When there is enough history

This separate [guided example](web.md#watch-a-group-of-issues) has timed work and people available for independent tasks. The longest chain runs from API-24 through WEB-14 to QA-12. The estimated **31–37 minutes** covers active work. Allow separately for waits, review and delivery.

[![Five timed issues with work that can run in parallel and verification that must wait](images/web-order.png)](images/web-order.png)

## Added in 0.5

The 0.5.0 PyPI package includes the features from the 0.4 Git tag. [Upgrade directly from 0.3](recovery.md#upgrade-from-03).

| Capability | What you can do |
| --- | --- |
| [Catch up](web.md#since-you-last-looked) | Order issues by activity, spot running work and review changes since your last visit. |
| [Task details](web.md#task-details) | Trace branches and PRs to tasks. Inspect active time and start and finish dates. Opt into local edits. |
| [Needs you](web.md#waiting-on-you) | Identify who needs a decision and follow wait time separately from effort. |
| [Assistant hooks](assistants.md#native-hooks) | Observe tool calls and retries, check the source and hand off between assistants. |
| [Release history](web.md#whats-new) | Search packaged changes, see the version date, check PyPI and choose when to upgrade. |

## Core tracking and the 0.3 release

| Capability | What you can do |
| --- | --- |
| [Local plans](start.md#track-a-real-change) | Track multiple projects and issues. Group nested tasks, link tracker references and record independently verifiable test results. |
| [Milestones](milestones.md) | Approve a YAML plan for outcomes that span issues. Track progress without moving the original tasks or their history. |
| [Terminal dashboards](tour.md) | Filter issues, inspect blockers and pending reviews, and see a timestamped timeline, daily scope changes and task burndown. |
| [Activity and handoffs](agents.md) | Time planning, tests, builds and retries. Pause and resume work, record handoffs and attribute updates to people or agents. |
| [Review and delivery rules](teams.md) | Choose a shared YAML profile, record evidence against a PR revision and apply weighted checks. AI feedback is advisory. |
| [Signed policy updates](rollouts.md) | Preview and apply a rollout per project. Roll back under a higher rollout number with the decision history intact. |
| [Reports](reports.md) and [hooks](hooks.md) | Publish templated HTML or Markdown. Use the versioned JSON event stream or opt-in hooks to connect scripts. |
| [Assistant setup](assistants.md) | Install a shared skill and launch Claude Code, OpenCode, Codex, Kiro or GitHub Copilot with tracking context. Any tool that can call the CLI can report work. |

## Added in 0.4

Dailies 0.4 requires Python 3.11 or later and uses database schema 6. [Installation and upgrade options](start.md#install-dailies).

| Capability | What you can do |
| --- | --- |
| [Guided web dashboard](web.md) | Follow work and its timeline side by side. Browse projects, milestones and daily summaries. Use light or dark mode. |
| [Feature hierarchy](hierarchy.md) | Roll up issues and nested features. Use a local feature or link it to an external tracker issue. |
| [Activity and forecasts](web.md#estimate-remaining-effort) | Compare agent attempts and timings. See an active-work estimate when ten comparable completed runs support it. |
| [Preflight](preflight.md) | Import local evidence and check changed-line coverage, whole-repository coverage and team standards for the reported revision. |
| [Repository evidence](repository-status.md) | Refresh one linked GitHub, Bitbucket Cloud or Bitbucket Data Center PR on demand. Inspect the actual target, the recorded revision comparison and available checks. Import observations from a local file. |
| [Team dashboard](team-dashboard.md) | Combine published summaries from separate local trackers through a synced folder such as OneDrive. Inspect source, freshness and disagreements. |

## Where updates come from

| Update | Source |
| --- | --- |
| Plans, tasks, notes and test results | A developer, coding agent or script calls the CLI. The skill guides assistants through the commands. [Verify your assistant](assistants.md#verify-the-integration). |
| Test duration | `dailies time` runs the test command and records elapsed time and exit status. |
| Preflight and coverage | Import evidence from your test tools. A changed revision or policy can require a fresh receipt. |
| PR checks | Run a read-only refresh for the linked PR or import an observation from a file. Human review evidence is recorded separately. |
| Team updates | Each contributor publishes selected projects. The sync service delivers the snapshots and the team report reads them. |

The launcher tests use local stand-ins. Verify skill discovery and permissions with the actual assistants your team uses. Estimates cover active work. Add review, integration and deployment evidence when discussing a ship date.

## Still planned

- Automatic PR polling and background updates from issue trackers and build systems.
- A delivery-date forecast that also accounts for reviewer availability, future waits and deployments.
- A public network API. Local commands, [MCP for assistants on the same computer](mcp.md), subscriptions and writer receipts are available in this build.

[Try the guided demo](web.md#explore-the-demo) · [Follow a working day](working-day.md) · [View release notes](changelog.md)
