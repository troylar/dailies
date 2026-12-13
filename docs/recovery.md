# Back up and restore local work

Use a backup to recover a database. To undo a change to the checklist, [publish a higher rollout](rollouts.md#roll-back-a-change) so work recorded since the change stays in place.

**Development preview** · The commands below require the checkout with `dailies backup` and `dailies restore`. The 0.2.0 release uses schema 4. The preview uses schema 5.

## Before an upgrade

1. Install the [development preview](start.md#install-the-development-preview) separately. Stop old writers, watch processes and hooks. Keep the old installation available until you have verified the new one.
2. Run `dailies --version` and `dailies info --json`. Confirm `database`, `schema` and `supported_schema`. Use an absolute `DAILIES_DB` if the default path is wrong.
3. If there is an existing database, take the backup **before** running `list`, `watch`, `policy preview` or other commands that open the local store. Even a command that reads issues can trigger the schema upgrade.

```sh
dailies info
mkdir -p "$HOME/DailiesBackups"
backup="$HOME/DailiesBackups/before-$(date +%Y%m%d-%H%M%S).db"
dailies backup "$backup" --json
```

Choose a private, local directory that already exists when you run the backup command. The command opens the source read-only, snapshots it through SQLite and checks the copy's integrity before writing the finished file. Existing destinations and names with SQLite sidecar files are rejected. The snapshot contains the entire local history, including notes, evidence and hook cursors. Treat it as private data.

**No database yet?** Skip the backup. Use `dailies demo` to explore in memory. A first real plan creates local storage.

## Rehearse on a new path

Use this exercise to check recovery without changing your usual database. It creates a temporary source with one issue and one task. Commands inside parentheses use a separate shell so the selected database stays local to the exercise.

<!-- walkthrough -->
```sh
workdir=$(mktemp -d)
(
  unset DAILIES_TEAM DAILIES_CONFIG
  export DAILIES_DB="$workdir/original.db"
  dailies plan DEMO-6 "Restore an issue" --project Practice
  dailies add DEMO-6 "Check saved work"
  dailies note DEMO-6 "Recorded before the backup"
  dailies backup "$workdir/snapshot.db"
  dailies note DEMO-6 "Recorded after the backup"
  export DAILIES_DB="$workdir/restored.db"
  dailies restore "$workdir/snapshot.db"
  dailies info
  dailies show DEMO-6
  dailies timeline DEMO-6
)
```

Expect one task and only the first note in the restored copy. Both notes remain in the original. A backup captures one point in time. There is no automatic merge of histories.

## Recover a real database

Keep the source and backup intact. Use a new, unused path on local storage. The following example assumes `$backup` still names the trusted backup you selected.

```sh
mkdir -p "$HOME/DailiesRecovery"
export DAILIES_DB="$HOME/DailiesRecovery/recovered.db"
dailies restore "$backup" --json
dailies info
dailies list
```

The input to `restore` is the backup. Its **destination** is the current `DAILIES_DB`. The preview upgrades the restored copy to its supported schema. If a destination already exists, choose a different name. If a database requires a newer client, use that client to inspect and back it up.

Check a known issue's timeline, task count, latest recorded PR commit and approved milestones. Reconcile work done after the snapshot separately. When you choose the recovered file as your active database, set the same absolute path for every terminal and agent. Keep the prior writer stopped.

## Resume managed work

Restore rebuilds the feature summaries from the event history before placing managed projects on hold. This can take time on larger databases. The source database and backup stay unchanged. Obtain the current signed package and rollout number from the maintainer. If the current number is 43, run the following commands against the recovered database.

```sh
dailies policy status Portal --json
dailies policy preview Portal web-43.json --checkpoint 43
dailies policy apply Portal web-43.json --checkpoint 43
dailies policy status Portal --json
dailies attention --project Portal
```

Confirm that the project hold has cleared. Check individual gates and collect fresh evidence. If a prior signed rollout was blocked, you still need a higher corrected rollout. A snapshot from before enrollment has no project binding. [Enroll that project](rollouts.md#enroll-once) before relying on its rules.

## Restart integrations deliberately

The restored copy retains the database identity and named hook checkpoints. A downstream consumer may already have processed later events from the old writer. Compare the last acknowledged event IDs with the recovered history and reconcile missing or overlapping records before restarting hooks. Avoid running the original and restored files as parallel publishers.

A snapshot does not include files outside SQLite, such as custom templates, separately exported reports, original YAML or a maintainer's signing key. Retain these according to your team's own process.

[Rehearse a managed restore](policies.md#6-rehearse-recovery) · [Hook delivery and retries](hooks.md#plan-for-retries) · [Troubleshooting](help.md)
