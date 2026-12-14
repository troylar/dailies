# Your first live update

Choose a coding assistant. Give it one small task. Watch the task appear in Dailies while you work.

[Install the preview](start.md#install-from-a-checkout-or-wheel) for the complete workflow. The 0.3.0 release supports basic assistant sessions. Use the same installation for setup and reporting. Each assistant needs access to the project skill and the local `dailies` command.

**What happens automatically?** Dailies installs a shared instruction file and records the start and exit of a launched session. The assistant must choose the skill, run the commands and report evidence. Installation checks cannot prove that a model followed the instructions.

## Choose an assistant

From the project root, run `dailies init`. The example below shows three local CLIs. Enter a number to change a selection, press Enter to review paths, then type **y** to install. Use **b** to go back or **q** to cancel.

[![Dailies setup showing five choices with Claude Code, Codex and Kiro selected](images/setup.png)](images/setup.png)

No login or database access is needed to install a skill. A detected executable means the CLI is on your path. Each assistant still uses its own login, permissions and billing. An editor can read the project skill even if its CLI is missing.

## See the first task

For a fresh start, activate your environment in a practice checkout. Run this block once. It uses a temporary local database. Keep this terminal open.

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

When finished with both exercises, stop the background viewer in its original shell with `kill "$viewer"`.

**Other workflows** · Ask for a [milestone draft](milestones.md#ask-an-agent-to-organize-your-work), [nested issues](hierarchy.md), [Preflight report](preflight.md) or [repository observation](repository-status.md). Explicitly specify the audience and selected projects for [team sharing](team-dashboard.md). Keep signing keys and production credentials outside the practice setup.

## Project files

| Assistant and skill reference | Name | Launcher | Directory |
| --- | --- | --- | --- |
| [Claude Code](https://code.claude.com/docs/en/skills) | `claude` | `claude` | `.claude` |
| [OpenCode](https://opencode.ai/docs/skills/) | `opencode` | `opencode` | `.agents` |
| [Codex](https://learn.chatgpt.com/docs/build-skills) | `codex` | `codex` | `.agents` |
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

## Switch assistants

```sh
dailies run APP-42 claude --handoff "Verify the invitation link"
dailies sessions APP-42
dailies run APP-42 codex --from SESSION_ID
```

Replace `SESSION_ID` with the unclaimed handoff printed when Claude exits successfully. Pass extra CLI arguments after `--`. Give parallel sessions distinct `--agent` labels and workflow lanes.

The launcher records the start and exit of the local process. It passes the absolute database path, feature, project, user, agent and session via `DAILIES_*` environment variables. It does not record prompts or output. The assistant must follow the skill to update tasks, time tests and record results. A clean exit never implies a passing test or a completed issue.

Ctrl+C reaches the assistant. If it handles the interrupt and keeps running, Dailies keeps the session open. If the operating system cannot start the assistant, Dailies records the failed attempt and releases its handoff for retry. Once an assistant starts, it owns that handoff even if it exits with an error.

A nonzero exit requests a stop. If the process disappears or work is still claimed, inspect `dailies sessions APP-42` and `dailies activity APP-42`. Release your own claims, end outstanding timers and close the session under its original user and agent. [Review what changed](changelog.md#what-changed-on-one-issue).
