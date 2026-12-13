# Your first live update

Choose a coding assistant. Give it one small task. Watch the task appear in Dailies while you work.

[Install the development preview](start.md#install-the-development-preview) first. Check `dailies --version` for **0.3.0.dev0**. [Back up older data](recovery.md#before-an-upgrade) before opening a real project.

## Choose an assistant

From the project root, run `dailies init`. The example below shows three local CLIs. Enter a number to change a selection, press Enter to review paths, then type **y** to install. Use **b** to go back or **q** to cancel.

[![Dailies setup showing five choices with Claude Code, Codex and Kiro selected](images/setup.png)](images/setup.png)

No login or database access is needed to install a skill. A detected executable means the CLI is on your path. Each assistant still uses its own login, permissions and billing. An editor can read the project skill even if its CLI is missing.

## See the first task

Try this in a practice checkout. Use a fresh local database for this example. Run the first line in **both** terminals so they see the same data. Choose an unused filename if it already exists.

```sh
export DAILIES_DB="$HOME/dailies-practice.db"
```

In the first terminal, create the feature. Open the dashboard and leave it running.

```sh
dailies plan APP-42 "Invite a user" --project Portal
dailies watch APP-42
```

In the second terminal, start your selected assistant. Here’s the Codex example.

```sh
dailies run APP-42 codex
```

> Use the Dailies skill for APP-42. Add “Draft invitation” as a task and mark it started. Pause it after recording a note about what you would check first. Leave the code alone.

Look for **one open task** in the dashboard. If it stays empty, check that both terminals and the assistant see the same `dailies info` path. Verify that the project is trusted, the skill is enabled and the assistant can run `dailies`. When using an editor, specify the feature key and project in your prompt. You can also [report work by hand](agents.md).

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
