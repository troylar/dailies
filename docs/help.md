# Troubleshooting

Start with `dailies info` to check the installed version, database path and schema without triggering an upgrade. If the file needs an upgrade, [back it up first](recovery.md#before-an-upgrade). Otherwise run `dailies list` and `dailies attention`.

## My feature is missing

Run `dailies info` in both shells. Check that they point to the same local file. A relative path can select a different file in each worktree. Clear project, user and active filters. The demo and published demo reports use a separate in-memory database.

## The dashboard printed once and exited

Run `dailies watch` directly in an interactive terminal with no pipe or redirection. Remove `--once`. Widen the window to see the burndown chart alongside the plan. If the screen is narrow, use the number keys listed in the [tour](tour.md).

## Another agent owns the task

Use `dailies show KEY` and `dailies sessions KEY` to find the owner. Ask that person or tool to release its claim with `dailies pause KEY ID`. Then claim it with `dailies start KEY ID`. A stale task can be reclaimed with `start` after confirming that work has stopped.

## A timed command was interrupted

When the CLI receives Ctrl+C or a normal SIGTERM on macOS or Linux, it asks
the direct child to stop, waits up to five seconds and ends the timer as
**Stopped**. A child still running after that grace period is killed.
The wrapper returns 130 for Ctrl+C or 143 for SIGTERM. Check any background
processes launched by the child separately.

A forced shutdown or an uncatchable signal can leave a timer running.
Check `dailies activity KEY` and confirm that the command has exited. Once
the timer is marked stale, use the original step and lane
to record the interruption. For example, for a step named unit-tests on
the regression lane, run

```sh
dailies end KEY unit-tests stopped "Process interrupted" --lane regression
```

New `dailies time` commands send a heartbeat every five minutes. After more
than 15 minutes of silence the timer becomes stale and stops accumulating
time. Manual steps and timers recorded before this change keep their
90-minute window. Sleep can also delay a heartbeat. Stale means the status
is unknown. It does not prove the command exited or that a test failed.

Retry the command on that lane to record a fresh result.

## My test passed but the task is still open

Inspect `dailies activity KEY`. A timed command only records the step outcome. Confirm the result and use `dailies result KEY ID pass "Evidence"` for a test task or `dailies done KEY ID "Evidence"` for an ordinary task.

## A stage refuses to finish

1. Inspect `dailies delivery KEY`. Confirm the next stage in order. Resume a wait if necessary.
2. Run `dailies gate KEY` for a feature with a review policy. Check each reported PR head and all required results. An unresolved request for changes can block the gate even when all scored checks have passed.
3. Check `dailies show KEY` and `dailies activity KEY` before the final stage. Complete remaining tasks and retry failed or stopped steps in their original lane. An unplanned step you started also counts.

## The policy command is missing

Run `command -v dailies`, `dailies --version` and `dailies policy --help`. Activate the [same installation](start.md#install-dailies) in both shells. For a missing web, share, hierarchy, repo or preflight command, use Dailies 0.4.0 or later. For native callbacks, check that Dailies 0.5 is on your path with `dailies integrate --help`. Run `dailies info --json` to verify the path and supported schema.

## My managed project rejects a plan

Use the exact enrolled project name. Run `unset DAILIES_TEAM DAILIES_CONFIG` in the current shell, then omit `--team` and `--config`. Those options select optional profiles. Run `dailies policy status PROJECT` to inspect a managed default. An older local stage default does not override it.

## A previously passing gate is blocked

Compare `dailies gate KEY --json` with `dailies policy status PROJECT --json`. A new commit or rollout can clear active evidence. Read `hold` first. Then check every eligible PR, its head, the required source and missing reports. The earlier decision is preserved in `dailies timeline KEY --json`. [Resolve an update problem](rollouts.md#resolve-an-update-problem).

## Restore refuses the destination

Choose an unused absolute `DAILIES_DB` in an existing local directory. The destination and its SQLite sidecar names must be unused. Keep the original file intact. [Follow the recovery steps](recovery.md#recover-a-real-database).

## A report seems out of date

Check that the publishing process is running and writing the same file you opened. Use `--interval 60` if you need elapsed times to refresh during quiet periods. Reload the browser. A bad template leaves the last successful snapshot intact.

## My estimate says Learning

Use `dailies activity KEY` to inspect the sample count. A step needs comparable successful histories on other features. The task range uses timed completions on this feature. [See how ranges are calculated](progress.md#how-reliable-is-the-finish-range).

## My version looks old

Check `command -v dailies`, `dailies --version` and the version in the dashboard footer. Restart the local server from the intended environment after an upgrade. A standalone demo keeps the version it was built with. If a check fails offline, keep using `dailies changelog --latest` and retry `dailies update` when connected. [Check or install an update](start.md#check-for-updates).

## Environment settings

| Variable | Default or purpose |
| --- | --- |
| `DAILIES_DB` | `~/.local/share/dailies/dailies.db` |
| `DAILIES_USER` | Local login label |
| `DAILIES_UPDATE_CHECK` | Set to `1` to opt into daily PyPI checks in the preview. Use `0` to disable them on 0.5.0. |
| `DAILIES_ORIGIN` | Update source supplied by the launcher or reporting tool |
| `DAILIES_AGENT` | Tool label. Defaults to the reporting person on writes |
| `DAILIES_LANE` | `default` |
| `DAILIES_CONFIG` | Optional path to a shared team configuration |
| `DAILIES_TEAM` | Selected team for new unmanaged plans |
| `NO_COLOR` | Set to disable color |
