![Dailies — How close are we to done?](docs/images/dailies-banner.svg)

<p align="center">
  <strong>One local tracker for you, your team and your coding agents.</strong><br>
  See what changed today, how much work is left and what’s holding up release.
</p>

<p align="center">
  <a href="#try-the-demo"><strong>Try the demo</strong></a> &nbsp; · &nbsp;
  <a href="docs/assistants.md">Connect your agent</a> &nbsp; · &nbsp;
  <a href="docs/index.md">Visual handbook</a> &nbsp; · &nbsp;
  <a href="CHANGELOG.md">What’s new</a>
</p>

## “Can we go live before the 4 PM call?”

It’s 3 PM. Two editors can overwrite each other’s drafts. **Nine tasks just became ten.**

<p><a href="docs/images/web.png"><picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="docs/images/readme-compact-dark.png">
  <source media="(max-width: 600px)" srcset="docs/images/readme-compact-light.png">
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-progress-dark.png">
  <img width="100%" alt="Six of ten tasks complete. Four left. Codex is running unit tests on the draft fix. Estimated task time remaining is two hours to two hours and twenty minutes." src="docs/images/readme-progress-light.png">
</picture></a></p>

<details>
<summary><strong>The web PR merged. What would you tell the client?</strong></summary>

[![The web change merged. The API fix is still a draft.](docs/images/prs.png)](docs/repository-status.md)

> We’re holding the release. We need about two more hours for the draft fix and three client checks. Review and QA come next.

The API fix is still a draft. The [estimate](docs/progress.md) covers task work. Only **two of six delivery stages** are confirmed.

[See the full issue](docs/images/web.png) · [Open the status report](docs/images/report.png)

</details>

## Try the demo

Python 3.11+ · macOS or Linux · [uv](https://docs.astral.sh/uv/) · No account required

```sh
uv tool install dailies-tracker
dailies web --demo
```

Find the fix in **5 · Tasks and scope**. Compare both repos in **10 · Pull requests**.

[More install options](docs/start.md#install-dailies) · [Share the offline demo](docs/web.md#open-the-demo-without-a-web-server) · [Back up before upgrading](docs/recovery.md#before-an-upgrade)

**New in 0.5** · Click the version and date in the footer to [search what’s new](docs/web.md#whats-new). In your terminal, try `dailies changelog --latest` or [check for an update](docs/start.md#check-for-updates).

## Four questions for your next standup

<table>
<tr>
<td width="50%" valign="top">
<a href="docs/agents.md"><strong>Where did 19 minutes go?</strong><br><br><img width="100%" src="docs/images/readme-attempts.png" alt="Two failed integration test runs took 11 and 8 minutes. Both reported an unavailable inbox."></a><br>
Both runs failed because the test inbox was unavailable.
</td>
<td width="50%" valign="top">
<a href="docs/preflight.md"><strong>Can I push this branch?</strong><br><br><img width="100%" src="docs/images/readme-checks.png" alt="Preflight shows two failed tests and 92% coverage on changed lines against a 95% minimum."></a><br>
Two tests failed. Four changed lines lack coverage.
</td>
</tr>
<tr>
<td valign="top">
<a href="docs/team-dashboard.md"><strong>Are we counting that twice?</strong><br><br><img width="100%" src="docs/images/readme-team.png" alt="Team progress across seven items with eight tasks left and one blocker."></a><br>
Riley and Sam each report five items. Three overlap. The team sees seven.
</td>
<td valign="top">
<a href="docs/web.md#explore-freely"><strong>What changed today?</strong><br><br><img width="100%" src="docs/images/readme-today.png" alt="Portal opened with twelve tasks. Nine finished, one was added and four remain."></a><br>
Copy your standup straight from the day’s activity.
</td>
</tr>
</table>

## Pick up where your agent left off

In a practice project, run `dailies init`. Choose **Claude Code**, **Codex**, **OpenCode**, **Kiro** or **GitHub Copilot**.

> Use the Dailies skill to plan APP-42, “Invite a teammate.” Show me the milestones before coding. Once I approve, time each test run, record failures and leave a handoff when you stop.

With [assistant hooks](docs/assistants.md#native-hooks), use **Waiting on you** to find decisions and **Since you last looked** to catch up across tools. [Move from 0.3 to 0.5 safely](docs/recovery.md#upgrade-from-03).

Your agent reports through the CLI. Follow along in `dailies web` or `dailies watch`.

[![The terminal shows the same client update with nested tasks, timed tests, two PRs and the next delivery stage.](docs/images/show.png)](docs/tour.md)

## Take the update to the call

Export a [status report](docs/images/report.png) the client can open in any browser.

```sh
dailies publish GH-52 --demo -o update.html
```

[Share projects](docs/team-dashboard.md) through a synced folder like OneDrive. Each developer keeps their SQLite database local.

<details>
<summary><strong>Make Dailies fit your workflow</strong></summary>

- [Group issues into features](docs/hierarchy.md) and [plan milestones across issues](docs/milestones.md).
- [Pause work and switch issues](docs/agents.md#switch-focus-without-losing-time) without losing the timeline.
- [Refresh PR status](docs/repository-status.md) from GitHub or Bitbucket Data Center.
- [Define review gates in YAML](docs/teams.md) and [roll out signed policies](docs/policies.md).
- [Connect hooks and JSON events](docs/hooks.md) or [schedule reports](docs/reports.md).

</details>

---

[First feature](docs/start.md) · [Commands](docs/commands.md) · [Troubleshooting](docs/help.md) · [Contribute](CONTRIBUTING.md) · [MIT](LICENSE)

Copyright © 2026 Calvinware, LLC
