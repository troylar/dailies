# Automatic updates

Dailies can learn about work from the tools that do it. Every tool sends the same small JSON message, so an assistant, a script and a Git hook all report the same way.

An update says that something happened. It never finishes a task, confirms a delivery stage or approves anything.

## Record commits automatically

Install one hook in a repository and every commit reaches its issue, with or without an assistant running. First [link the repository to a project](repository-status.md#link-repositories-to-a-project). Then run this inside the checkout:

```sh
dailies git-hook --install
dailies git-hook --status
```

Commit as usual. `dailies show WEB-5` lists how many commits the issue has and the latest one. Each commit also appears in its timeline.

Dailies picks the issue in this order and stops at the first match:

1. An issue key in the subject line, such as `WEB-5: save drafts`. Capital letters matter.
2. An issue key anywhere else in the message.
3. The issue linked to the branch, for example with `dailies link WEB-5 --current-branch`.

Only issues in the repository's project count. If a message names two of them, or nothing matches, the commit is listed as unmatched under `dailies git-hook --status`. It is never attached to a guess. Link the branch, then record that commit with `dailies git-hook --commit REV`.

**What is stored:** the commit hash, branch, author time and subject line. The diff is never read. A subject that looks like it contains a password or token is left out. Nothing uses the network.

**Amended and rebased commits** move to their new hash and count once, in whichever order the reports arrive. Commits made while a rebase is paused are recorded only if Git reports them as replacements at the end. Merge commits that Git creates by itself are not recorded.

**Existing hooks keep working.** Dailies adds a marked block near the top of a shell hook and leaves the rest alone. `dailies git-hook --remove` takes the block out again. If the hook is not a shell script, or is a link, Dailies changes nothing. Use `dailies git-hook --print post-commit` to see the lines to add yourself. With a custom `core.hooksPath`, the hook goes in that folder, which other repositories may share. Repositories without a linked project are ignored.

The hook works in the background, so a commit doesn't wait for it. If Dailies is missing or fails, the commit still succeeds. Worktrees of one repository share the hook.

## Send an update from any tool

`dailies post` reads one update, or a list of up to 100, from standard input or `--from FILE`. The limit is 256 KiB.

```sh
dailies post --from update.json --json
```

A progress note from an assistant:

```json
{
  "version": 1,
  "id": "review-2026-01-05-1",
  "kind": "note",
  "source": "assistant",
  "actor": "Reviewer",
  "issue_key": "WEB-5",
  "happened_at": "2026-01-05T09:00:00Z",
  "evidence": "https://example.com/runs/7",
  "data": {"text": "Draft saving works offline."}
}
```

A commit:

```json
{
  "version": 1,
  "id": "commit-1",
  "kind": "commit",
  "source": "git",
  "actor": "Sam",
  "repository": "github.com/example/portal",
  "issue_key": "WEB-5",
  "happened_at": "2026-01-05T09:30:00Z",
  "data": {
    "commit": "1111111111111111111111111111111111111111",
    "branch": "drafts",
    "subject": "Save drafts"
  }
}
```

A commit that was amended or rebased:

```json
{
  "version": 1,
  "id": "commit-1-replaced",
  "kind": "commit_replaced",
  "source": "git",
  "actor": "Sam",
  "repository": "github.com/example/portal",
  "issue_key": "WEB-5",
  "happened_at": "2026-01-05T09:40:00Z",
  "data": {
    "commit": "1111111111111111111111111111111111111111",
    "replaced_by": "2222222222222222222222222222222222222222"
  }
}
```

| Field | Meaning |
| --- | --- |
| `version` | Always `1`. Other versions are refused. |
| `id` | Your unique ID for this update, up to 200 characters. Sending it again changes nothing. A commit is also recognized by its hash. |
| `kind`, `data` | `note`, `commit` or `commit_replaced`, with the fields shown above. A note holds up to 8,192 characters. |
| `source` | Where it came from, in lowercase: `person`, `assistant`, `git`, `github`, `jira` or your own short name. |
| `actor` | Who or what did it. |
| `issue_key`, `issue_id` or `issue_link` | One of these. `issue_link` is a Jira or GitHub item already linked to the issue, such as `example/portal#7`. |
| `project_id`, `repository` | Optional for a note. The issue must belong to that project. A commit needs `repository`. |
| `happened_at` | When it happened, with a timezone. |
| `observed_at` | Optional. When your tool noticed. The default is now. |
| `evidence` | Optional web address of the proof. |

With `--json`, the result has one entry per update. `result` is `recorded`, `already recorded` or `refused`, with the `project` and `issue` it went to. A refused update has an `error`, plus `candidates` when more than one issue could fit. The others in the list are still saved. The exit code is 1 if any update was refused.

Inside an assistant session that Dailies started, updates are accepted only for that session's issue and only until the session ends. Sending an earlier update again is still safe.

Late updates are accepted. The timeline shows them when Dailies learned about them, and `happened_at` keeps the original time. If a reply is lost, send the same update again.
