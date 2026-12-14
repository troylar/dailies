# What’s left to ship?

See how much work is left, what your agents are doing now, and which checks still stand between a change and delivery.

[Install the preview](start.md#install-from-a-checkout-or-wheel){ .md-button .md-button--primary } [Follow a working day](working-day.md){ .md-button }

[![Dailies shows a searchable issue list beside GH-52, where six of ten tasks are complete and unit tests are running](images/web.png)](images/web.png)

**Read the work.** GH-52 has four tasks left and a draft pull request. The timeline shows when the plan changed and when tests started. Open **Delivery** to see the stages still waiting.

```sh
dailies web --demo
```

The [15-stop demo](web.md#explore-the-demo) starts with two contributors in the Team view. You can try it without a project, account or assistant.

## Choose what you need to do

| I need to… | Open |
| --- | --- |
| Track my first change | [Create two tasks and run a timed test](start.md#track-a-real-change) |
| Give my coding assistant a workflow | [Connect an assistant and verify its first update](assistants.md#verify-the-integration) |
| See how much work is left across issues | [Plan milestones](milestones.md) · [Roll up nested features](hierarchy.md) |
| Decide if a change is ready to push | [Read Preflight](preflight.md) · [Check the PR revision](repository-status.md) |
| See progress across the team | [Combine summaries through a shared folder](team-dashboard.md) |
| Share an update with someone outside my tracker | [Publish a Markdown or HTML report](reports.md) |
| Change the team’s standards safely | [Manage a signed policy](rollouts.md) · [Practice a rollback](policies.md) |

## Explore the terminal

[![Terminal dashboard showing the task tree and burndown for GH-52](images/show.png)](images/show.png)

**Four tasks remain.** Inspect the open work or switch views to see timing, pull requests and delivery. [Tour the terminal](tour.md).

## Pick the right build

The **0.4 development preview** includes the browser, Preflight, repository refresh and the team view. Install it from a checkout or preview wheel on Python 3.11 or later. The **published 0.3 CLI** has the terminal tracker, assistant setup and signed team policies. [Compare releases and feature limits](features.md).

If you already track real work in Dailies, [back up your local database](recovery.md#before-an-upgrade) before opening it with the preview.

[What’s new](changelog.md) · [Command reference](commands.md) · [Troubleshooting](help.md)
