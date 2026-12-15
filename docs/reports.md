# Publish a report

Give a manager or client a readable snapshot without asking them to install Dailies.

## Preview a complete example

Run this from a writable directory. The demo uses fictional data and leaves your project history untouched. Choose an unused output name because publishing replaces the destination.

<!-- walkthrough -->
```sh
dailies publish GH-52 --demo -o sample.html
dailies publish GH-52 --demo -o sample.md
```

Open `sample.html` in a browser. Look at **Task progress** and **Delivery stages confirmed** separately. The in-progress list tells you what is happening now. The bottom of the report lists the tasks that make up the count.

[![Full HTML report showing 60 percent task completion, two of six stages, current tests, timing, PRs and outstanding tasks](images/report.png)](images/report.png)

## Choose how often to write

Replace `APP-42` with a feature in your own database. A watched file is regenerated while the command runs. Refresh the browser to read the latest saved copy.

| When | Command |
| --- | --- |
| Before a meeting | `dailies publish APP-42 -o brief.html` |
| Whenever the feature changes | `dailies publish APP-42 -o brief.html --watch` |
| Every five minutes, including timer changes | `dailies publish APP-42 -o brief.html --interval 300` |
| On changes and at least every five minutes | `dailies publish APP-42 -o brief.html --watch --interval 300` |

Use **Ctrl+C** to stop refreshing. For a shared folder such as OneDrive, point `-o` at the locally synced report path and check that folder’s audience. Keep the live SQLite database in local storage. Review titles, task names and PR references before sharing.

## Share a managed review

For managed projects, `$gate` includes the local rollout number and the review state or hold reason. `$checks` lists the reported PRs, scores and check outcomes. For a manager, include the next stage and update time alongside the score. For example, “Review was confirmed yesterday. Rollout 42 added a release notes check. Release is waiting for that check.”

A report is a snapshot of one feature on one machine. It does not combine developers' histories. Give each writer a distinct output path. A watched export updates on feature events, including a policy change. Add `--interval` to refresh time-based changes such as expiry even if nobody writes another event.

## Write a smaller brief

Save this plain text as `brief-template.md`. Leave the dollar signs intact.

```markdown
# $title

$done of $total tasks complete. $left remaining.

Next stage · $next_stage
Review · $gate
Updated · $updated

## In progress

$working
```

```sh
dailies publish GH-52 --demo --template brief-template.md -o brief.md
```

Choose a matching format for the template and the output. The output suffix selects HTML or Markdown escaping. Use placeholders in text content. Keep template and destination paths separate. A literal dollar sign is written as `$$`.

| Contents | Placeholders |
| --- | --- |
| Identity | `$project`, `$key`, `$title`, `$team`, `$status`, `$updated` |
| Progress | `$done`, `$total`, `$left`, `$progress`, `$estimate` |
| Time | `$active`, `$wait_only`, `$paused`, `$untracked`, `$elapsed` |
| Delivery | `$next_stage`, `$delivery`, `$gate` |
| Lists | `$working`, `$tasks`, `$stages`, `$prs`, `$checks` |

The built-in templates are in `dailies/status.html` and `dailies/status.md`. The repository also includes `examples/brief.md`. [Use a hook for custom triggers](hooks.md).

## Incident review

[Pause publication](recovery.md#pause-publication) across this workspace before reviewing a disclosure. Check active deliveries and copies already sent. A restored tracker requires a separate publication review.
