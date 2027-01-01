# Back up and restore local work

Use a backup to recover a database. To undo a change to the checklist, [publish a higher rollout](rollouts.md#roll-back-a-change) so work recorded since the change stays in place.

Use a client that supports your database for `dailies backup` and `dailies restore`. Dailies 0.4 and later support schema 6. Version 0.3.0 uses schema 5. Version 0.2.0 uses schema 4.

Projects, linked repositories, stored issue IDs and [received updates](updates.md) also use schema 6. An earlier schema 6 client still opens the database and keeps them. It reports a different `issue_id` for issues created after the upgrade, so a handoff pin for one of those issues does not match there. Its `vault-import` stops at the tables it does not know. Use the newer client for both.

## If Dailies asks you to upgrade

Data last saved by Dailies 0.2 or 0.3 stays closed to newer versions until you upgrade it. Nothing upgrades it when you look at it: the web pages, `dailies list`, `dailies show` and `dailies info` leave it as it is. They give these steps instead.

1. Close anything that still uses an older Dailies.
2. With the new version, back up your data: `dailies backup ~/dailies-before-upgrade.db`
3. With the new version, upgrade your data: `dailies watch --once`

An open web page shows your work by itself after the upgrade. Older versions can't open the upgraded data, so keep the backup.

A command that records work, such as `dailies add` or an assistant hook running the new version, also upgrades older data, and it takes no backup. Back up first.

If you use several computers or work in a team, each person upgrades their own data. Dailies 0.2 and 0.3 have no sync.

## Before an upgrade

Keep the backup file separate from your working database. Inspect a disposable copy. Before 0.5.1.dev93, even [milestone checks](milestones.md#inspect-a-milestone-plan) could change a backup’s journal mode and checksum.

1. Install the [new CLI](start.md#install-dailies) in a separate environment. Stop old writers, watch processes and hooks. Keep the old installation available until you have verified the new one.
2. Run `dailies --version` and `dailies info --json`. Confirm `database`, `schema` and `supported_schema`. Use an absolute `DAILIES_DB` if the default path is wrong.
3. If there is an existing database, take the backup **before** running `list`, `watch`, `policy preview` or other commands that open the local store. Older CLIs can upgrade a store on a read. From 0.5.0, `list`, `show`, `attention`, `timeline` and `activity` open existing stores read-only and refuse a schema mismatch. A missing store stays missing. Continue using `info` first across versions.

```sh
dailies info
mkdir -p "$HOME/DailiesBackups"
backup="$HOME/DailiesBackups/before-$(date +%Y%m%d-%H%M%S).db"
dailies backup "$backup" --json
```

Choose a private, local directory that already exists when you run the backup command. The command opens the source read-only, snapshots it through SQLite and checks the copy's integrity before writing the finished file. Existing destinations and names with SQLite sidecar files are rejected. The snapshot contains the entire local history, including notes, evidence and hook cursors. Treat it as private data.

**Using coding assistants?** The backup excludes skills, plugins and client settings. [Save the original assistant files](assistants.md#roll-back-assistant-files) before upgrading. If you switch back to the earlier CLI, check both personal and project copies before restarting assistants.

**No database yet?** Skip the backup. Use `dailies demo` to explore in memory. A first real plan creates local storage.

## Capture recovery checkpoints

For a team backup, confirm the expected position with each sender first.
Pause sends, receives, folder watchers and withdrawals. Run
`dailies backup --help` to confirm your version supports this option.

```sh
dailies backup "$HOME/Friday.db" --include-checkpoints --json
```

For a protected workspace use a new absolute destination ending in
`.backup.vault` instead. The usual backup result includes three extra fields.
Save them in an independent trusted record with the workspace, date and
protected `backup_id` when present. Dailies writes no extra file with the backup.
Omit `--json` for labelled terminal output.

| Keep this field | What it checks | Restore option |
| --- | --- | --- |
| `grant_checkpoint` | Stream permissions, queued messages and received history including disputes | `--grant-checkpoint` |
| `retirement_checkpoint` | Retired publisher keys | `--retirement-checkpoint` |
| `withdrawal_checkpoint` | External withdrawal receipts checked against the copy | `--withdrawal-checkpoint` |

Dailies reads the staged database before making the backup available.
Withdrawal receipts live outside SQLite. Keep their private inventory separately
and keep withdrawals paused through capture. The digests cannot recreate receipts,
replace key custody or establish whether a peer has newer data. Refresh your
trusted record as work changes. Never replace a newer record with an older copy.

To rehearse an ordinary restore, supply the values from independent custody
and choose an unused destination. For protected restores also supply the saved
`--backup-id` and follow the [encrypted backup guide](#encrypted-backup).

```sh
DAILIES_DB="$HOME/Verified.db" dailies restore "$HOME/Friday.db" \
  --grant-checkpoint "${SAVED_STREAMS:?Supply the streams-v1 value}" \
  --retirement-checkpoint "${SAVED_RETIREMENTS:?Supply the retirement digest}" \
  --withdrawal-checkpoint "${SAVED_WITHDRAWALS:?Supply the receipt digest}"
```

If capture fails or the output is lost, keep the original and check receipt
access and storage. An encrypted attempt may leave private staged files.
Use a fresh destination. If a restore disagrees, stop and locate the matching
backup and current independent record. Never drop a check to force recovery.

## Upgrade from 0.7

Your database needs no migration. Version 0.8.0 was never published, so the next release after 0.7.1 includes everything in it.

1. Stop dashboards, assistants and hooks, then make the [backup above](#before-an-upgrade).
2. Upgrade with the tool you installed with: `uv tool upgrade dailies-tracker`, `pipx upgrade dailies-tracker` or `python -m pip install --upgrade dailies-tracker`.
3. Run `dailies --version` and `dailies info`. Confirm the new version, the same database and schema 6.
4. Run `dailies update --skills` to refresh the instructions your assistants read. If you use the OpenCode plugin, also run `dailies integrate opencode --user --install`. Then restart your assistants. [Project copies are refreshed separately](assistants.md#upgrade-assistant-skills).

If you run a team server, [upgrade it too](server.md#upgrade-the-server).

## Upgrade from 0.5

Dailies 0.7 keeps schema 6, so your database needs no migration and your history stays as it is.

1. Stop dashboards, assistants and hooks, then make the [backup above](#before-an-upgrade).
2. Upgrade with the tool you installed with: `uv tool upgrade dailies-tracker`, `pipx upgrade dailies-tracker` or `python -m pip install --upgrade dailies-tracker`.
3. Run `dailies --version` and `dailies info --json`. Confirm the new version, the same database and schema 6.
4. Run `dailies update --skills` to refresh the instructions your assistants read. If you use [native hooks](assistants.md#native-hooks), also run `dailies integrate --user --install`. Then restart your assistants. [Project copies are refreshed separately](assistants.md#upgrade-assistant-skills).

Two defaults differ from 0.5:

- **Update checks are off.** The dashboard contacts PyPI only when you select **Check for updates** or start it with `DAILIES_UPDATE_CHECK=1`.
- **New issues can choose their project.** After you [link a repository to a project](repository-status.md#link-repositories-to-a-project), an issue created inside it goes to that project instead of Personal. Without a link nothing changes.

To return to 0.5, install it again and [restore the backup](#recover-a-real-database) to a new path. Work recorded after the backup stays in the newer database.

## Upgrade from 0.3

The published 0.3.0 package uses schema 5. You can upgrade directly to the current version.

1. Stop older clients and hooks. Use a separate environment for the new version. Confirm the database path and make the [backup above](#before-an-upgrade) with the new CLI.
2. Rehearse on a disposable copy with `DAILIES_DB="$workdir/restored.db" dailies restore "$backup"` after setting `workdir=$(mktemp -d)`. Inspect it with `DAILIES_DB="$workdir/restored.db" dailies list`.
3. In the original shell verify `dailies info --json` still points to your real database and shows supported schema 6. If the existing schema is 5, run `dailies watch --once` once with the new version. This opens the database for writing and migrates it. Status reads and the web dashboard refuse mismatched schemas.
4. Run `dailies info --json` again. Confirm schema 6, check a familiar issue and reconnect only updated clients. Keep the original backup private. To return to 0.3, restore the pre-upgrade backup to a fresh path using the old client. Later writes stay in the newer database.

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

The input to `restore` is the backup. Its **destination** is the current `DAILIES_DB`. Dailies upgrades the restored copy to its supported schema. If a destination already exists, choose a different name. If a database requires a newer client, use that client to inspect and back it up.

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

Review the [publication pause](#pause-publication) before restarting any publishers. The restored copy retains the database identity and named hook checkpoints. A downstream consumer may already have processed later events from the old writer. Compare the last acknowledged event IDs with the recovered history and reconcile missing or overlapping records before restarting hooks. Avoid running the original and restored files as parallel publishers.

A snapshot does not include files outside SQLite, such as custom templates, separately exported reports, original YAML or a maintainer's signing key. Retain these according to your team's own process.

[Rehearse a managed restore](policies.md#6-rehearse-recovery) · [Hook delivery and retries](hooks.md#plan-for-retries) · [Troubleshooting](help.md)

## Check the schema 6 recovery baseline

From a source checkout, run the focused test with Python 3.11 or later.

```sh
python -B -m unittest -v tests.test_recovery_baseline
```

The test uses a temporary database and a fixed clock. It records an issue reference, a task PR,
37 seconds of work and 90 seconds of waiting. It backs up that database, clears the derived
summaries **only in the disposable copy**, and restores into a new file. The ordered events
and the complete JSON results of `list` and `show` must match the original, which is checked again
after recovery. File paths and SQLite page layouts can differ. This fixture has no managed policy.
For managed projects, the separate recovery hold described above still applies.

## Storage check

The preview command `dailies storage-check --json` reports an inventory for the selected local database. It never starts a migration. **Existing databases and ordinary backups remain unencrypted by Dailies.** The command always returns `ready: false`. A successful exit means it produced a report.

- The byte count includes SQLite sidecars. The free-space estimate compares space on the same volume with two additional copies for staging and backup. Changing data, filesystem quotas, encryption overhead and separate destinations can change actual requirements.
- For a live database, the check skips SQLite inspection if it finds WAL mode or journal files. Leave these files in place. Never sync or move them independently.
- To check an existing private offline backup, run `DAILIES_DB=/absolute/path/to/backup.db dailies storage-check`. Keep writers stopped. The preview checks for the current schema number and three core tables, then runs SQLite’s quick check on rollback-mode snapshots. This cannot verify every event, establish provenance or prove recovery.
- An unchecked, inaccessible or unfamiliar file needs investigation. Keep the original. A protected migration still requires a supported provider, key recovery, a verified encrypted backup, a writer lock and tested recovery from interrupted cutover.

### SQLite compatibility

When `storage-check` or `vault-import` reports that SQLite cannot check
the Dailies hierarchy index, conversion stops. Dailies confirms the specific
index error using an empty in-memory database with trusted schema disabled.
This identifies a runtime limitation. The backup still needs an integrity check.

1. Leave the private offline backup unchanged. Do not drop indexes, enable
   trusted schema, load extensions or remove sidecars.
2. Use a Python environment with a compatible SQLite library and the same
   Dailies build. Check the library linked to that interpreter with
   `python -c "import sqlite3; print(sqlite3.sqlite_version)"`.
   The separate SQLite shell can use a different library.
3. Run `DAILIES_DB=/absolute/path/to/backup.db python -m dailies storage-check --json`
   against the same stopped snapshot. Require the current schema, no sidecars
   and a passed quick check before following [offline conversion](#offline-conversion).
   Stop on any other error. A quick check alone cannot authorize migration.

On synthetic Debian fixtures, SQLite 3.40.1 rejected the index and 3.46.1
passed. These are observed builds, not a minimum version guarantee.

## Development rehearsal

Contributors can run the disposable [SQLCipher export](https://www.zetetic.net/sqlcipher/sqlcipher-api/#sqlcipher_export) rehearsal in a fresh Python 3.13 environment with the project installed. CI runs it on macOS, x86-64 Ubuntu and [Windows x64](maintainers.md#windows-encrypted-database-rehearsal). The Windows check exercises the database driver only. Protected workspaces still require macOS or Linux. It takes no workspace argument and ignores `DAILIES_DB`.

```text
python -m pip install --only-binary=:all: --require-hashes -r tools/storage-drill-requirements.txt
python -B -m tools.storage_drill
```

The rehearsal creates synthetic issues in a temporary directory and exports two revisions. It sets the schema version explicitly, compares every table after reopening in a child process and checks a restored copy with an independent temporary key. It also checks competing writers, memory temp mode, the absence of a known text marker in journal and WAL files, and rejection of a wrong key or ordinary SQLite reader.

An exiting child tests the moments before and after replacement of a closed encrypted file. This does not simulate a power failure or establish durable recovery. A marker check cannot establish confidentiality. The rehearsal is separate from the opt-in workspace below. It does not migrate user data. Never point rehearsal code at real records.

## Protected workspaces

**Preview for synthetic data only.** The optional provider encrypts the SQLite database of a new workspace. It does not upgrade your default database, encrypt earlier exports, or provide a recovery key. Loss of access to the original OS key service can mean permanent data loss. Use a disposable OS account for evaluation.

From the preview checkout, in an isolated Python 3.13 environment, install the optional dependencies with `python -m pip install '.[protected]'`. Use macOS Keychain or a Linux desktop with an unlocked Secret Service in the same login session. Creating a workspace adds an entry to that service. No alternative credential backend is selected automatically.

In a fresh shell, pick an unused absolute directory under a private local parent. Do not use a synced folder. These commands create a real workspace and an OS key entry.

```text
dailies vault-create "$HOME/Practice.vault"
export DAILIES_DB="$HOME/Practice.vault"
dailies info --json
dailies plan EX-1 "Try a private plan" --project Practice
dailies list
dailies web --no-open
```

Check for `"protected": true` and schema 6 before entering sample work. Select the **directory** in every client, including the environment that launches your assistant. Use a matching preview CLI throughout. A shell without that setting continues to use the ordinary store. An older SQLite client cannot open the directory as a database.

The workspace uses a random 256-bit key kept in the OS key service, an encrypted SQLCipher database and in-memory SQLite temp storage. The client checks the key and schema on open. Missing keys, missing data, unavailable providers and unexpected schemas stop access. Keep the original directory and account intact. Do not remove journals or initialize a replacement. A failed creation can leave a directory or key entry. Do not reuse that path.

Plaintext backup and restore, sharing, reports, event streams, outbound hooks, milestone exports and automatic upgrade installation are disabled for this workspace. The web view omits reading positions and pins to avoid writing their usual side files. Local assistant observations require access to the same OS service. Stop running processes when locking the workspace. Existing connections, authorized programs under your login, shell history, copied text, terminal output and browser history can still expose readable content. The preview has no remote revocation, automatic session lock, managed key rotation or automatic migration.

## Encrypted backup

For a new protected workspace, keep a separate encrypted backup under the same OS account. Each backup and restored workspace has a different random key. This can recover a damaged database when the backup and its OS key remain available. It cannot recover a lost keychain. Test with synthetic data only.

Use absolute paths in a private local directory. The example assumes the practice workspace above exists. Each destination must be unused.

```text
DAILIES_DB="$HOME/Practice.vault" dailies backup "$HOME/Day1.backup.vault" --json
DAILIES_DB="$HOME/Recovered.vault" dailies restore "$HOME/Day1.backup.vault" --json
DAILIES_DB="$HOME/Recovered.vault" dailies info --json
DAILIES_DB="$HOME/Recovered.vault" dailies list
```

The backup reads a consistent transaction, creates a separately keyed copy, reopens it, checks SQLite and SQLCipher integrity and compares every table. Only the verified copy gets a finished filename. Restoration repeats these checks, rebuilds issue summaries and applies the same policy recovery holds used for ordinary restores. The archive stays separate from active workspaces.

Keep the original until you have verified the restored history, decisions, milestones, policy and waits. A failure can leave an incomplete directory and an OS key entry. Use another unused path for a retry. Keep both the directory and the associated key for every backup you retain. No automatic rotation or cleanup runs. Do not rename internal files, copy a running database or synchronize the directory. No automatic switch to the restored database occurs.

### Check an offline archive

Before restoring, stop all writers and sync clients. Use only a trusted, closed local archive with its original OS key service. Get the ID from the separate recovery record you saved at backup time. Do not copy it from the archive you are checking.

In a separate shell, use the following one-command selection. It leaves your regular workspace selection alone.

```sh
DAILIES_DB="$HOME/Day1.backup.vault" dailies storage-check \
  --backup-id "${SAVED_BACKUP_ID:?Supply the independently recorded ID}" --json
```

The explicit ID selects a full read-only check. Allow time for the whole archive to be read. The command checks local key access, schema, core tables, SQLCipher integrity and SQLite integrity without creating a destination. Success reports `backup_id_matches: true` and `ready: false`. The latter means automatic cutover is unavailable. Omit `--json` for the text report.

If this workspace uses team streams, compare the backup with the latest [grant checkpoint](#check-stream-grants-before-restoring) you saved independently. For example, Monday’s backup may still pass its ID check after you suspend a plan on Tuesday. Supply Monday’s backup ID and Tuesday’s current checkpoint to detect the difference before creating a restored workspace.

```sh
DAILIES_DB="$HOME/Monday.backup.vault" dailies storage-check \
  --backup-id "${SAVED_BACKUP_ID:?Supply the independently recorded ID}" \
  --grant-checkpoint "${SAVED_GRANTS:?Supply the latest trusted checkpoint}" --json
```

A match adds `grant_checkpoint_matches: true` to the report. The check leaves `ready` false. It reports neither the checkpoint nor individual stream grants. A mismatch fails the command. Check the latest approved records and select the appropriate backup. Repeat both checks during [restore](#confirm-a-protected-backup). An earlier inspection cannot guarantee that the archive or the approved decisions stayed unchanged.

A failed check exits with an error. Preserve the archive, key service and any SQLite sidecar files. Check the independent record and confirm the snapshot is offline before retrying. Never remove sidecars to force a pass. A passing check cannot establish freshness, policy approval or recovery on a different machine. Rehearse a separate restore and verify the resulting history and holds.

### Confirm a protected backup

When handing a recovery plan to another operator, record the date, project and **Backup ID** from the successful protected `backup` or `vault-import` command. The JSON field is `backup_id`. Keep this record separate from the folder. Each archive gets its own 32-character lowercase hexadecimal ID, even when the contents match.

For example, if Monday and Tuesday both have valid backups and you need Tuesday’s copy, use the ID saved on Tuesday. Set `SAVED_BACKUP_ID` from the separate record and choose a new destination.

```sh
DAILIES_DB="$HOME/Recovered.vault" dailies restore "$HOME/Tuesday.backup.vault" --backup-id "${SAVED_BACKUP_ID:?Set the saved backup ID}" --json
```

A mismatch stops before Dailies creates a destination or a new key. Check the record and selected archive, then retry with the approved pair. The restore receipt reports the source backup ID. Never copy an ID from the file you are trying to confirm. Older backups without an independent record cannot be confirmed this way. Omitting the option retains the previous restore behavior. Ordinary SQLite restores reject this option.

The ID identifies a copy. It cannot establish who created it, prove it is current or replace access to the original OS key service. Include any required withdrawal and publisher retirement checkpoints on the same restore command. Verify the resulting history and sharing holds before resuming work.

## Offline conversion

Conversion compares each index name, table and stored definition with a fresh Dailies schema. An unknown or changed index stops conversion before a finished archive appears. Older snapshots may omit an index that the current application creates. If conversion stops, preserve the original, verify which application produced the backup and retry with a fresh supported snapshot and an unused destination. Avoid editing the original to force a match.

Use this preview with synthetic data and a trusted offline schema 6 backup you created yourself. Do not point it at a running database, an unfamiliar attachment or a shared folder. You need the protected dependencies and a working OS key service. Reserve room for both the new archive and the restored workspace.

1. Stop writers, including watch processes, hooks and the local web server. Confirm the selected ordinary database with `dailies info --json`. Follow the [backup steps](#before-an-upgrade) above. That original backup is readable plaintext and needs a private location.
2. Check the offline file using `DAILIES_DB="$HOME/Before.db" dailies storage-check --json`. Require schema 6, no sidecars and a passed quick check. The report still says `ready: false` because it cannot authorize a cutover.
3. Use the commands below in separate CLI processes. Replace the paths with your own unused absolute paths. The importer only reads the named snapshot. It stages rows in new application-defined tables, checks the copy and exposes the finished archive only after verification.
4. Compare events, links, decisions, waits, milestones and issue counts. Check the policy hold and repeat reviews where required. Keep the original and archive intact on any discrepancy.

```text
dailies vault-import "$HOME/Before.db" "$HOME/Before.backup.vault" --json
DAILIES_DB="$HOME/After.vault" dailies restore "$HOME/Before.backup.vault" --json
DAILIES_DB="$HOME/After.vault" dailies info --json
DAILIES_DB="$HOME/After.vault" dailies list --json
```

There is no in-place replacement. No old client, hook or running process is switched by this command. A writer still using the original could create divergent history. Keep sharing disabled, retain the original files under your organization’s retention policy and check every client before considering a switch. The archive depends on its original OS key service. If conversion is interrupted, leave the incomplete directory alone and retry with a new name. If restoration is interrupted, restore again from the verified archive to another unused directory.

If you previously used `team-send`, conversion preserves the last recorded
grant epoch and the encrypted batches retained in the publisher queue.
Restoring them does not resume publication. Protected workspaces cannot
send or replay batches. Keep the original publisher offline while comparing
the copies. Do not run two publishers for one stream. A partial queue schema
or an unfamiliar table stops conversion. Keep the original snapshot and
retry with a compatible version and an unused destination.

### Interrupted restore

Only the final rename publishes the verified file in the new directory. If a process stops before reporting success, run `dailies info --json` with `DAILIES_DB` set to the new destination. A locked or incomplete destination must stay unused. Check key access and retry from the original archive into another unused directory. If the workspace opens, verify its history and holds before use. The process-interruption rehearsal does not establish power-loss durability.

## Sensitive content

The preview checks issue updates locally before saving. This includes Markdown notes, decisions, links, planning fields, structured observations and task edits from the dashboard. Checks also run on milestone drafts and approvals, assistant branch activity, outgoing hook pages, team snapshots and status reports.

A rejection such as **Blocked note** identifies the field and reason. Remove the value and describe the work instead, for example “Rotated the staging credential.” Use a reference to an approved internal record if needed. Avoid pasting sensitive data into a command, since shell history can retain it even if the write fails.

- Checks recognize common password and API key assignments, private key headers, authorization values, some token formats and URLs containing credentials. Ordinary examples can trigger a warning. Encoded values, unfamiliar formats and personal or financial information can pass through.
- Existing records remain readable. Backups and restores preserve original data. This check does not scrub earlier exports, scan file contents or provide comprehensive data loss prevention.
- If sensitive material was already recorded, pause sharing, contact the authorized owner to revoke or rotate exposed credentials, and follow your incident process. Include previous recipients, backups and synced folders in the review. Replacing a report cannot recall existing copies.

## Withdraw a note

Stop sharing and check retention requirements first. Use this only with authority to change the local record. The command targets issue notes, including task notes, check-ins and Markdown. It cannot remove text copied into other fields.

**Preview JSON change.** A successful `dailies note` now prints a receipt instead of repeating the note body. Save the returned ID for withdrawal. With `--json`, read `note` for that ID, `id` for the optional task number, `at` for time and `kind` for the event type. Markdown and check-in flags appear when enabled. The receipt omits `detail` and actor labels. Explicit timeline and event reads still include saved bodies.

1. Run `dailies withdraw APP-42` outside an assistant session. The list shows newest first, with ID, state, local time and task number. It omits note text. Use `--json` for precise timestamps.
2. Check the issue and time. Run `dailies withdraw APP-42 --note ID` with the exact identifier. This replaces the body with **[Note withdrawn]**, retains the original attribution and appends a withdrawal event. There is no undo command.
3. Run the listing again and verify **withdrawn**. Refresh open dashboards and check previously shared reports separately. Consumers that already received the note must process the new withdrawal event and remove their own copies.
4. Preserve the private receipt directory at `~/.local/share/dailies/withdrawals/` separately from the database. A receipt holds an event position and opaque identifier, including for protected workspaces. The body stays out of the receipt. A receipt write failure rolls back the database update. After an interruption, check status and retry the same ID if still available.

**Before recovery**, confirm the account still has its latest receipts. Dailies checks local receipts during `restore` for both SQLite and SQLCipher before rebuilding summaries. A malformed receipt stops recovery. A missing directory or deleted receipt can be indistinguishable from no withdrawal. Keep restored work isolated until reconciled. Older clients, opening a file directly, other accounts, already open copies and external publications can still expose the original text.

This is logical withdrawal. It leaves original archives unchanged and cannot guarantee erasure from disk, SQLite journals or previously exported data. Follow your incident and records procedures for those copies. New decision redactions also create local receipts. [Verify a withdrawn revision](web.md#decision-log) by its stable ID. Redactions made before this feature have no receipt. Check older archives before using them.

Check [named hook delivery](hooks.md#check-withdrawal-delivery) with `dailies withdraw APP-42 --status ID`. A filtered subscription can skip the withdrawal even after processing newer work.

### Check withdrawal receipts before restoring

A backup from Monday can contain a note you withdrew on Friday. Save the
latest receipt checkpoint **after** withdrawing a note or redacting a decision.
Run this against the current workspace after stopping writers.

```sh
dailies withdrawal-checkpoint --json
```

Keep the returned `checkpoint` (64 hexadecimal characters) independently of
the backup and receipt folder. Keep a private copy of the latest receipt
folder too. The checkpoint cannot reconstruct a lost receipt. The command
reads the local inventory and checks for receipts missing from known note
withdrawals and decision redactions. Its output includes only the digest and
receipt count. Older redactions that predate receipts can prevent checkpoint
creation. Keep those copies isolated for manual review.

When recovering, restore access to the original account's receipt folder.
Set `SAVED_DIGEST` from your independently kept record. Use an unused
destination. The first example is for an ordinary backup and the second is
for a protected archive.

```sh
DAILIES_DB="$HOME/Recovered.db" dailies restore "$HOME/Before.db" --withdrawal-checkpoint "${SAVED_DIGEST:?Set the saved checkpoint}"
DAILIES_DB="$HOME/Recovered.vault" dailies restore "$HOME/Day1.backup.vault" --withdrawal-checkpoint "${SAVED_DIGEST:?Set the saved checkpoint}"
```

A mismatch stops recovery before the finished workspace appears. A protected
restore can leave a staged directory. Keep it unused. Check the selected
workspace, missing receipts and any more recent withdrawals before retrying
at a new path. Never generate a replacement digest from a suspect backup to
make the check pass.

The digest binds a particular receipt set to a workspace lineage. It cannot
prove that the saved checkpoint is the newest, authenticate its custodian or
detect a newer withdrawal missing from both records. Keep writers stopped
through verification. Without this option, restore still applies available
local receipts but has no independent inventory to compare.


## Pause publication

When an incident needs review, first check `dailies info` and confirm the workspace. Stop older publishers and run `dailies sharing pause` outside a launched assistant session. Save the returned ID. Use a separate pause for each incident. The tracker stores the ID, operator label, time and reason category separately from issue activity. Keep sensitive details out of operator labels.

| Command | Result |
| --- | --- |
| `dailies sharing status` | Show active pauses and their IDs |
| `dailies sharing history` | Include earlier releases and reviewer labels |
| `dailies sharing resume ID` | Release that specific pause after review |

Add `--json` for automation. Read `publication`, `active` and `pauses`. A successful resume can still leave other pauses active. Protected workspaces keep publication disabled independently.

A pause applies to the entire selected local workspace. It blocks `share`, `publish`, `hook`, `events` and `milestones export`. Local work, timeline reads, withdrawal, status checks and private backups remain available. A running publisher checks again before its next delivery. Stop and inspect any in-flight processes because a delivery already under way can finish. A paused report remains in place until separately handled. Restart workers explicitly after all reviews are complete.

**Restored copies** of ordinary databases now start with their own review pause, including when the backup predates this feature. A backup taken during an incident also carries the existing pauses. Verify withdrawal receipts, downstream checkpoints, approved destinations and outstanding retention obligations before releasing each pause. Directly opening a backup skips restore checks. Keep backups private.

**Boundaries.** This operational control applies to this version of Dailies. Other clients, direct database access, shell redirection, prior exports and third-party systems remain outside it. A local operator label cannot prove authorization. Follow your incident process for access restrictions, holds and remote remediation.

### Confirm restored policies

Run `dailies sharing status` in the restored workspace. The JSON field `pending_projects` lists projects awaiting confirmation for an active restore pause. For each project, obtain its current signed package and independently confirm the rollout number with the policy maintainer. A backup can contain an older, still valid package.

For example, if the maintainer confirms rollout 43 for Portal, run

```sh
dailies policy preview Portal portal-43.json --checkpoint 43
dailies policy apply Portal portal-43.json --checkpoint 43
dailies sharing status
```

Preview leaves the hold in place. A rollback uses a newly signed, higher rollout containing the earlier rules. Confirm each managed project, including projects with no open issues. Only then can you release the restore pause by ID. Review all other pauses separately. Keep publication paused if you cannot confirm current rules or device authorization. A local checkpoint does not verify device membership or revoke a lost device.

## Local storage

Open **Help → Local storage** in the local web app, or run the following from your shell.

```sh
dailies storage
dailies storage --reserve-mib 1024 --json
```

The reserve is a comparison for this measurement. It defaults to zero. It does not change policy or guarantee capacity. A negative headroom means free space is below the requested reserve. Use **Measure again** after changing the number or freeing space.

Dailies checks filesystem metadata for the database and its SQLite sidecars without opening the database, unlocking a vault or walking the rest of the disk. Allocated bytes are reported by the filesystem and can differ from file length. Sparse files, compression, clones and snapshots can affect physical use. Unsupported allocation counters appear as unknown. The file set can change while a writer runs. Retry if measurement is incomplete.

These figures exclude other workspaces, private backups, caches, exports and cloud quotas. They cannot tell you how much a deletion would free. Keep all database files together. Never remove a journal, shared-memory file or write-ahead log to free space. Use the separate `storage-check` command for offline migration readiness.

### Database pages

Choose **Inspect database pages** in **Help → Local storage**, or run
`dailies storage --breakdown --json`. This extra step opens the current store
read-only and can unlock a protected workspace. It does not migrate an old
database. A failed inspection keeps the filesystem figures available and
returns exit status 1 from the CLI.

The four rows describe a single logical database snapshot.

| Row | What counts |
| --- | --- |
| Attachments | Every stored file body, including older inline revisions. Shared content counts once within its issue. |
| Profile photos | Saved thumbnail bytes, excluding the original images. |
| Other data and overhead | Everything else in occupied pages, including work history, indexes and unused space within live pages. |
| Reusable inside SQLite | Whole pages available for reuse by future writes. They stay in the database file. |

These rows add up to the logical page capacity. Never add them to the physical
allocation above. A write in the journal may already be visible in the logical
snapshot. Filesystem measurements can also change during the inspection.

The check reads lengths for at most 50,001 rows per file or thumbnail table.
Above 50,000 rows the affected category and the remaining overhead are unknown.
The report contains no issue titles, paths, file contents or viewer names.
Use the ordinary storage check for routine monitoring.

### Daily growth

For a protected workspace select the entire `.vault` directory. Daily history is unavailable there. Selecting an internal database or backup file directly is refused.

For an ordinary local workspace, run `dailies storage --record-day` at about the same time each day. Use `dailies storage --import-day` on days with a one-off import. Repeat measurements replace today's UTC sample and preserve its import flag. The next save drops observations older than 30 days. There is no background scan or automatic cleanup.

Read the results with `dailies storage --reserve-mib 1024`, add `--json` for automation, or open **Help → Local storage**. Reading never records a sample. A 7- or 30-day delta compares current allocated bytes with the exact baseline date. It includes changes in journals, which can shrink after a checkpoint. Missing dates stay unknown.

The reserve estimate uses **volume-wide free space**, including other applications. It divides current headroom by the median daily loss, rounded up to whole days. It requires eight consecutive UTC samples ending today with no import flags and positive losses between half and twice their median. A change since the latest sample larger than twice the median also hides the estimate. A reached reserve has zero days left. This estimate cannot predict sudden writes or guarantee capacity.

Samples contain a UTC day number, file-category byte counts, free space and an import flag. They live outside the work log in a local `days.json` under `~/.local/state/dailies/storage/`, grouped by a hash of the resolved database location and filesystem identity. Moving or replacing a database may start a new series. Old series are not automatically removed. Protected workspaces and systems without allocation counters support live measurement only. A malformed record or a clock behind a saved day prevents overwriting history. Check the system date and preserve the affected history for review.

## Check stream grants before restoring

Suppose you suspended a publisher on Tuesday. Monday’s backup may be intact and still contain the older permission. On each publisher and receiver, after applying a grant change or suspension, pause changes and run the following read-only command on the current workspace.

```sh
dailies grant-checkpoint --json
```

Save the latest `checkpoint` independently with the workspace identity and date, then make a fresh backup. The `publishers` and `receivers` numbers count stream grant records, including disabled decisions. Two sets with identical counts can have different permissions.

The checkpoint also covers [blocked recipient keys](team-dashboard.md#block-a-lost-recipient-key).
When at least one is present, JSON includes `blocked_recipients`. The digest
stays compatible with earlier workspaces that have no blocks. An older
backup without the block fails comparison with the latest independent
checkpoint. Without this comparison you can restore access accidentally.
Never reconnect an earlier client that does not enforce the block.

Use a new destination when recovering. Set `SAVED_GRANTS` from the trusted record for this workspace. Add any required withdrawal and [retirement checks](#check-publisher-retirements-before-restoring) to the same command.

```sh
DAILIES_DB="$HOME/Recovered.db" dailies restore "$HOME/Tuesday.db" --grant-checkpoint "${SAVED_GRANTS:?Supply the saved grant checkpoint}"
```

For a protected backup, also supply the independently saved backup ID.

```sh
DAILIES_DB="$HOME/Recovered.vault" dailies restore "$HOME/Tuesday.backup.vault" --backup-id "${SAVED_BACKUP_ID:?Supply the backup ID}" --grant-checkpoint "${SAVED_GRANTS:?Supply the saved grant checkpoint}"
```

A mismatch stops publication of the restored workspace. A failed encrypted copy can leave a private staging directory. Preserve the original and use a fresh destination after confirming the correct backup and record. Do not retry by dropping the check or copying a value from the disputed backup.

This optional check compares all locally recorded publisher and receiver stream grants, including their scope, direction, epoch and grant digest. The checkpoint is tied to the workspace identity. Routine batch arrivals and cursor changes do not change it. The check cannot detect a decision that never reached this workspace or confirm message completeness. Without the flag, restore keeps its previous behavior. Verify the latest grants with the team before reconnecting. The original key service is still required for encrypted backups.

### Verify received work

**Upgrading a team?** Keep the original reader available until you verify
the replacement. Older clients may only check permissions. If
`dailies grant-checkpoint --help` lacks `--include-streams`, upgrade before
recording the checkpoint. Confirm the expected delivery with the sender
first. A checkpoint taken while batch 2 is missing will faithfully verify
a backup that still lacks batch 2.

Suppose a teammate sends two versions of batch 2. Dailies marks the
conflict and shows the agreed progress through batch 1. A backup from
before the conflict may still match the grant. To detect that older copy,
pause sends, receives and folder watchers on the current workspace.
Run the following before making a fresh backup.

```sh
dailies grant-checkpoint --include-streams --json
```

Keep the whole `streams-v1:` value in an independent trusted record with
the workspace, date and backup ID. Refresh it when local stream state
changes. Select one scope per command.

| Option | What the checkpoint covers |
| --- | --- |
| None | Workspace identity, stream permissions and blocked recipient keys |
| `--include-outbox` | All of the above plus encrypted queued publisher messages |
| `--include-streams` | All of the above plus received positions, known gaps and disputes, stored batch digests, pending data, retained plans, observations and progress summaries |

`received_batches` counts stored positions, including out-of-order batches
awaiting a gap. It excludes deferred messages beyond the receive window.
The furthest known deferred position is still covered. `queued_batches`
counts local outbound batches. A duplicate delivery adds no new position.

Set `SAVED_STREAMS` and `SAVED_BACKUP_ID` from the trusted record.
Verify the archive offline, then restore to a fresh destination with
the same checks. Include the required retirement and withdrawal checks
for your team.

```sh
DAILIES_DB="$HOME/Team.backup.vault" dailies storage-check \
  --backup-id "${SAVED_BACKUP_ID:?Verify the saved archive ID}" \
  --grant-checkpoint "${SAVED_STREAMS:?Supply the complete streams checkpoint}"
DAILIES_DB="$HOME/Recovered.vault" dailies restore "$HOME/Team.backup.vault" \
  --backup-id "${SAVED_BACKUP_ID:?Verify the saved archive ID}" \
  --grant-checkpoint "${SAVED_STREAMS:?Supply the complete streams checkpoint}"
```

Stop on any failure. Preserve the original and locate the matching archive
and trusted record. Never remove the prefix or downgrade the comparison.
An encrypted failure may leave a private staging directory. A successful
restore retains known gaps and conflicts. Reconfirm local dependency matches,
which recovery deliberately clears. Verify policy and retirement records
separately. The comparison proves agreement with the recorded local state
only. [Compare positions with your teammate](team-dashboard.md#compare-offline-positions)
before relying on the recovered view.

### Verify the encrypted publisher queue

A backup from 9 AM and one from noon can have identical permissions even
if you sent ten updates in between. To catch a missing or altered batch,
**pause publisher writes** and run the following on the current workspace
before making a fresh backup.

```sh
dailies grant-checkpoint --include-outbox --json
```

Save the entire `checkpoint` value including `outbox-v1:` in a separate trusted
location. Pair it with this backup and its workspace identity. Refresh it
after queue or permission changes. The command reads each local encrypted
batch in order, without opening shared folders or printing messages.
`queued_batches` counts stored batches across all streams. It cannot tell
you which reached a colleague. Without this flag the existing checkpoint
continues to cover grant decisions and blocked recipients only.

Set `SAVED_QUEUE` from the independent record. Keep any required withdrawal
and retirement checks on the same command. For a regular workspace use a
fresh destination.

```sh
DAILIES_DB="$HOME/Recovered.db" dailies restore "$HOME/Noon.db" \
  --grant-checkpoint "${SAVED_QUEUE:?Supply the complete outbox checkpoint}"
```

For an encrypted backup, check the archive before restoring. Supply the
same two values to `restore` with a new protected destination.

```sh
DAILIES_DB="$HOME/Noon.backup.vault" dailies storage-check \
  --backup-id "${SAVED_BACKUP_ID:?Supply the independently saved ID}" \
  --grant-checkpoint "${SAVED_QUEUE:?Supply the complete outbox checkpoint}"
```

A mismatch stops recovery. Preserve the original. Find the matching backup
and independent record. Never retry with a weaker checkpoint. An encrypted
failure can leave a private staging directory. Choose a fresh destination.
Restoring missing restrictions can still succeed if every queued batch
matches. It cannot fill a gap in the queue. Verify remote positions
separately before resuming. A matching checkpoint cannot establish whether
another publisher has sent more recent work.

### Restore missing publisher restrictions

If Monday’s backup is your only copy and you blocked a lost laptop on Tuesday,
you can recover Monday’s work while keeping Tuesday’s restrictions. This
applies to regular publishers only. Protected workspaces use the encrypted
backup procedure above.

**Prepare while the publisher is available.** After each restriction change,
stop concurrent edits. Save a new private file in a trusted directory and
make a fresh backup. Retain the reviewed disabled grant YAML for each
suspended stream. Keep the latest checkpoint separately under independent
control, with the publisher identity and date.

```sh
dailies grant-checkpoint --save-blocks "$HOME/Tuesday.blocks" --json
```

The file contains a publisher identifier digest and blocked fingerprints.
Keep it private. The header helps detect mistakes. Only the independently
trusted checkpoint verifies the resulting decisions. Existing files stay intact.

**Recover offline.** Isolate the original publisher. Set `SAVED_GRANTS`
from the latest independent record. Include any required withdrawal and
retirement checks in the same restore. Use a new destination.

```sh
DAILIES_DB="$HOME/Recovered.db" dailies restore "$HOME/Monday.db" \
  --grant-checkpoint "${SAVED_GRANTS:?Verify the latest publisher checkpoint}" \
  --recipient-blocks "$HOME/Tuesday.blocks" \
  --disabled-grant "$HOME/Tuesday-disabled.yaml"
DAILIES_DB="$HOME/Recovered.db" dailies sharing status
```

Supply only the missing types of restrictions. Repeat `--disabled-grant`
once per affected stream (up to 1,024). Supply the complete block file
(up to 100,000 fingerprints) when restoring blocks. A conflict, an enabled
grant or any remaining checkpoint mismatch stops the restore. Find the
correct records or a current backup. Never remove the checkpoint to proceed.

**Leave sharing paused.** Recovery preserves the backup’s event history
and encrypted queue. It cannot reconstruct later work or prove the last
sent sequence. Verify each position against independent records before
resuming. If uncertain, retire the old stream and provision a new one
with verified recipients. Keep old clients and duplicate publishers offline.

## Check publisher retirements before restoring

A backup can pass all database checks and still predate the decision to stop
accepting a lost laptop’s reports. On each receiving workspace, after every
[retirement](team-dashboard.md#retire-a-lost-publisher-on-this-receiver),
pause changes and run the following commands.

```sh
dailies retirement-checkpoint --json
dailies backup "$HOME/After-retirement.db"
```

Keep the latest `checkpoint` in a separate trusted record for this receiver.
The count (`retirements`) alone cannot distinguish two different publishers.
The digest includes the workspace identity and the complete set of retired
exchange and key pairs. It does not reveal their individual names or keys.

Before recovery, obtain that independent value as `SAVED_RETIREMENTS`. Choose
an unused destination. For a protected workspace use a `.backup.vault` archive
and an unused absolute `.vault` path instead.

```sh
DAILIES_DB="$HOME/Recovered.db" dailies restore "$HOME/After-retirement.db" \
  --retirement-checkpoint "${SAVED_RETIREMENTS:?Supply the latest trusted digest}"
```

You can also pass `--withdrawal-checkpoint` to check note receipts in the same
restore. Both must match. A mismatch stops the restore before the workspace
becomes usable. Keep the original, check the receiver and choose a matching
backup. A failed encrypted restore may leave a staged directory. Retry with
a fresh destination. Never take a replacement digest from the disputed backup.

Without a supplied digest the restore has no independent retirement check.
If the latest record is unavailable, keep receiving disabled until you can
verify and reapply each retirement. The digest cannot restore missing decisions,
prove its own freshness or revoke a key on other devices.

### Recover missing retirements on a replacement device

Suppose your last good backup is from Monday. On Tuesday you retired a
publisher. Before the old receiver goes offline, save the decisions on
approved private storage and retain the printed checkpoint independently.
Repeat this after each change, choosing a new filename every time.

```sh
dailies retirement-checkpoint --save "$HOME/Tuesday.records" --json
```

The file contains a format marker and up to 100,000 sorted hashes of exchange
and public key pairs. It omits issue data, raw keys and workspace names.
**The file is unencrypted even for a vault.** Someone with candidate exchange
names and public keys could match them. Keep it outside shared folders and
vault directories, on protected storage. Never send the file and digest
together as proof of authority.

On the replacement device, keep receiving stopped. Recover the **same
workspace** from Monday’s backup using Tuesday’s file and the latest trusted
digest. Use a new destination and keep the original backup.

```sh
DAILIES_DB="$HOME/Replacement.db" dailies restore "$HOME/Monday.db" \
  --retirement-checkpoint "${SAVED_RETIREMENTS:?Supply the latest trusted digest}" \
  --retirement-records "$HOME/Tuesday.records"
DAILIES_DB="$HOME/Replacement.db" dailies retirement-checkpoint --json
```

Check the resulting digest against your independent record before reconnecting.
Dailies verifies the complete file against the backup’s workspace identity,
adds missing decisions and checks the combined set again. An extra retirement
in the backup stops recovery. Nothing is unretired. If a check fails, preserve
the files and reconcile the discrepancy with your operator. Never omit a
required checkpoint to get past a failure.

Only retirement decisions are recovered this way. Other changes since Monday,
vault key access, receipt custody, policy and folder revision checks still
need their own recovery procedures. Keep using the separate withdrawal
checkpoint when applicable. A stale file paired with a stale trusted digest
cannot reveal a newer decision that is missing from both and the backup.

### Restore active work with both checkpoints

If a note was withdrawn and a publisher retired after the backup, verify both
decisions during the **same restore**. Keep the original backup untouched.
Recover the private receipt folder for the same workspace first. Obtain both
current digests from independent trusted records. A digest alone cannot replace
a missing withdrawal receipt.

```sh
export DAILIES_DB="$HOME/Replacement.db"
dailies restore "$HOME/Monday.db" \
  --withdrawal-checkpoint "${SAVED_DIGEST:?Supply the withdrawal digest}" \
  --retirement-checkpoint "${SAVED_RETIREMENTS:?Supply the retirement digest}" \
  --retirement-records "$HOME/Tuesday.records"
dailies withdrawal-checkpoint --json
dailies retirement-checkpoint --json
dailies sharing status
dailies milestones show Portal --milestone pilot
```

Replace the example project and milestone with your own. Check both digests,
the approved plan, active tasks and the affected note’s withdrawal status.
Keep receiving stopped until you have checked publisher trust separately.
[Confirm restored policies](#confirm-restored-policies) before reviewing a
publication pause. Protected workspaces continue to block HTML export.

The installed recovery drill on Linux and macOS checks an older backup with
one active task and one completed task. A missing receipt folder, a mismatched
withdrawal digest or missing retirement records must each stop recovery.
The native key service drill checks the protected restore and signed policy
rollback on those systems. The Windows receiver uses an empty withdrawal
inventory because this fixture relies on POSIX receipt permissions. Its
retirement and milestone checks do not establish Windows note recovery.
All fixtures use synthetic data. They do not demonstrate physical device
replacement or independent custody of your recovery material.
