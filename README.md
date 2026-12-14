# ![Dailies — How close are we to done?](docs/images/dailies-banner.svg)

**See what’s running, what’s waiting on you, and what’s left to ship.** Dailies is a local web dashboard for developers and coding agents. Follow issues across projects, from the first task through review and delivery.

[Try the guided demo](#try-the-web-demo) · [Connect an assistant](docs/assistants.md) · [Web handbook](docs/web.md) · [What’s new in 0.5.0](CHANGELOG.md)

<p><a href="docs/images/web.png"><picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/images/readme-compact-dark.png">
  <source media="(max-width: 600px)" srcset="docs/images/readme-compact-light.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-dashboard-dark.png">
  <img width="100%" alt="Dailies shows the issue list, task progress, running tests and timeline for a client update." src="docs/images/readme-dashboard-light.png">
</picture></a></p>

In the demo, **Publish a client update** has four tasks left, one new task in scope and tests running. Open **Pull requests** to see the merged web PR and the draft API PR. **Delivery** shows which release stages still need evidence.

## Try the web demo

Python 3.11+ · macOS or Linux · [uv](https://docs.astral.sh/uv/) · No account required

```sh
uv tool install dailies-tracker
dailies web --demo
```

The demo opens in your browser with sample work. Jump to **Tasks and scope**, **Assistants and handoffs** or **Coverage and Preflight**. Select **End tour** to explore freely. The appearance menu offers light, dark and system modes.

[More install options](docs/start.md#install-dailies) · [Build a shareable offline demo](docs/web.md#open-the-demo-without-a-web-server) · [Upgrade from 0.3](docs/recovery.md#upgrade-from-03)

## Follow the work in your browser

| View | What you can see |
| --- | --- |
| [Issues](docs/web.md#follow-an-issue) | Search across projects. Open nested tasks, linked PRs and branches, and the issue timeline. Use **Waiting on you** for decisions assigned to you and **Since you last looked** for changes with their sources. |
| [Portfolio](docs/web.md#explore-freely) | Scan all projects, then expand a milestone to see which tasks remain across issues. |
| [Agents](docs/web.md#follow-agent-activity) | See which steps are running, how long attempts took, and where work paused or waited. Open **Pick up here** on an issue for its latest handoff. |
| [Forecast](docs/web.md#estimate-remaining-effort) | See a range for remaining active work when there are enough comparable runs. |
| [Briefing](docs/web.md#explore-freely) | Compare the work you started the day with against what you finished, added or reopened. Copy the update for standup. |
| [Team](docs/team-dashboard.md) | Combine teammates’ published updates from a synced folder such as OneDrive. Each developer keeps a local SQLite database. |

<table>
<tr>
<td width="50%" valign="top">
<a href="docs/web.md#follow-agent-activity"><strong>Trace a failed test and its retry</strong><br><br><img width="100%" src="docs/images/readme-attempts.png" alt="Two failed integration test attempts took 11 and 8 minutes."></a>
</td>
<td width="50%" valign="top">
<a href="docs/web.md#check-a-branch-before-pushing"><strong>Check a branch before you push</strong><br><br><img width="100%" src="docs/images/readme-checks.png" alt="Preflight shows failing tests and changed-line coverage below the team’s threshold."></a>
</td>
</tr>
</table>

Preflight shows imported test and coverage evidence against your team’s rules. The **Repositories** tab shows recorded branch and PR observations, including results refreshed on demand from GitHub or Bitbucket Data Center. [Set up Preflight](docs/preflight.md) · [Refresh a PR](docs/repository-status.md)

## Track your own work

Close the demo with **Ctrl+C**. In your project, connect Claude Code, Codex, OpenCode, Kiro or GitHub Copilot with `dailies init`. Your assistant can create the plan, time tests and record a handoff through the CLI. Enable native hooks to also see observed tool activity. [Set up an assistant](docs/assistants.md)

```sh
dailies plan APP-42 "Invite a teammate" --project Portal
dailies add APP-42 "Verify the invitation link"
dailies web
```

Select **Issues**, then open **APP-42** in the sidebar. On a phone, use the menu button to open the issue list. The browser follows live updates to your local tracker.

### Let assistants and scripts attach links

Ask your assistant to attach the actual PR, branch or build link when it reports progress. Scripts can use the same CLI. Links appear next to the issue title or on the task and open directly from the dashboard.

```sh
dailies link APP-42 'org/repo#123' --kind pr --label "Invitation PR"
dailies --origin "Build pipeline" link APP-42 https://example.org/builds/42 --task 1 --kind build --label "Build 42"
```

Use the task ID printed by `dailies add`. Read the recorded links with `dailies show APP-42 --json`. [Connect scripts through the CLI and event feed](docs/hooks.md).

Click **What’s new** to search the release history. The footer shows the running version and its update date.

[Terminal commands](docs/commands.md) · [Team review rules](docs/teams.md) · [Hooks and events](docs/hooks.md) · [HTML and Markdown reports](docs/reports.md) · [Contribute](CONTRIBUTING.md) · [MIT](LICENSE)

Copyright © 2026 Calvinware, LLC
