# Dailies features and release status

Find what you can use in the published CLI, what the 0.4 preview adds, and which workflows still need an integration or future feature.

## Published in 0.3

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

## In the 0.4 development preview

Install the preview from a wheel or checkout. It requires Python 3.11 or later and uses database schema 6. [Preview installation](start.md#install-from-a-checkout-or-wheel).

| Capability | What you can do |
| --- | --- |
| [Guided web dashboard](web.md) | Follow work and its timeline side by side. Browse projects, milestones and daily briefings. Use light or dark mode. |
| [Feature hierarchy](hierarchy.md) | Roll up issues and nested features. Use a local feature or link it to an external tracker issue. |
| [Activity and forecasts](web.md#estimate-remaining-effort) | Compare agent attempts and timings. See an active-work estimate when ten comparable completed runs support it. |
| [Preflight](preflight.md) | Import local evidence and check changed-line coverage, whole-repository coverage and team standards for the reported revision. |
| [Repository evidence](repository-status.md) | Refresh one linked GitHub or Bitbucket Data Center PR on demand. Inspect the actual target, the recorded revision comparison and available checks. Import observations from other sources, including Bitbucket Cloud. |
| [Team dashboard](team-dashboard.md) | Combine published summaries from separate local trackers through a synced folder such as OneDrive. Inspect source, freshness and disagreements. |

## Where updates come from

| Update | Source |
| --- | --- |
| Plans, tasks, notes and test results | A developer, coding agent or script calls the CLI. The skill guides assistants through the commands. [Verify your assistant](assistants.md#verify-the-integration). |
| Test duration | `dailies time` runs the test command and records elapsed time and exit status. |
| Preflight and coverage | Import evidence from your test tools. A changed revision or policy can require a fresh receipt. |
| PR checks | Run a read-only refresh for the linked PR or import an observation from a file. Human review evidence is recorded separately. |
| Team updates | Each contributor publishes selected projects. The sync service delivers the snapshots and the Team view reads them. |

The launcher tests use local stand-ins. Verify skill discovery and permissions with the actual assistants your team uses. Estimates cover active work. Add review, integration and deployment evidence when discussing a ship date.

## Still planned

- Repository-wide PR discovery and polling, live Bitbucket Cloud refresh, and background updates from issue trackers and build systems.
- Historical quality trends, saved dashboard views and forecasts that account for dependencies and parallel work.
- A supported public API and MCP integration. The local CLI, event stream and hooks are available today.

[Try the guided demo](web.md#explore-the-demo) · [Follow a working day](working-day.md) · [View release notes](changelog.md)
