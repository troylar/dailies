# Troubleshooting

Start with `dailies info` to check the installed version, database path and schema without triggering an upgrade. Then run `dailies list` and `dailies attention`.

## My feature is missing

Run `dailies info` in both shells. Check that they point to the same local file. A relative path can select a different file in each worktree. Clear project, user and active filters. The demo and published demo reports use a separate in-memory database.

## The dashboard printed once and exited

Run `dailies watch` directly in an interactive terminal with no pipe or redirection. Remove `--once`. Widen the window to see the burndown chart alongside the plan. If the screen is narrow, use the number keys listed in the [tour](tour.md).

## Another agent owns the task

Use `dailies show KEY` and `dailies sessions KEY` to find the owner. Ask that person or tool to release its claim with `dailies pause KEY ID`. Then claim it with `dailies start KEY ID`. A stale task can be reclaimed with `start` after confirming that work has stopped.

## My test passed but the task is still open

Inspect `dailies activity KEY`. A timed command only records the step outcome. Confirm the result and use `dailies result KEY ID pass "Evidence"` for a test task or `dailies done KEY ID "Evidence"` for an ordinary task.

## A stage refuses to finish

1. Inspect `dailies delivery KEY`. Confirm the next stage in order. Resume a wait if necessary.
2. Run `dailies gate KEY` for a feature with a review policy. Check each reported PR head and all required results. An unresolved request for changes can block the gate even when all scored checks have passed.
3. Check `dailies show KEY` and `dailies activity KEY` before the final stage. Complete remaining tasks and retry failed or stopped steps in their original lane. An unplanned step you started also counts.

## A report seems out of date

Check that the publishing process is running and writing the same file you opened. Use `--interval 60` if you need elapsed times to refresh during quiet periods. Reload the browser. A bad template leaves the last successful snapshot intact.

## My estimate says Learning

Use `dailies activity KEY` to inspect the sample count. A step needs comparable successful histories on other features. The task range uses timed completions on this feature. [See how ranges are calculated](progress.md#how-reliable-is-the-finish-range).

## Environment settings

| Variable | Default or purpose |
| --- | --- |
| `DAILIES_DB` | `~/.local/share/dailies/dailies.db` |
| `DAILIES_USER` | Local login label |
| `DAILIES_AGENT` | Tool label. Defaults to the reporting person on writes |
| `DAILIES_LANE` | `default` |
| `DAILIES_CONFIG` | Optional path to a shared team configuration |
| `DAILIES_TEAM` | Selected team for new plans |
| `NO_COLOR` | Set to disable color |
