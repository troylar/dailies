# Keep this guide current

Run the documentation checks from the repository root whenever commands, demo data, terminal layouts or report templates change.

## Read the scale report

Open **Dailies scale check** in a GitHub Actions run summary. The Linux Python 3.13 job runs the disposable workload once. The output separates advisory targets from configured limits. Reproduce the same check from a source checkout.

```sh
python -B check_scale.py --budgets tools/scale-budgets.yaml
python -B check_scale.py --budgets tools/scale-budgets.yaml --format json > scale.json
```

Where the server parts are installed, the fixture also checks the team server's journal. Every run refuses a median save of 5 ms or more, and 3.5 ms or more of the save's own work outside its commit and close, at p95. It prints the p95 of a whole save next to that of a bare commit on the same disk and does not refuse it, because the disk of a shared runner varies too much. On the machine that will run the server, hold the whole save to 5 ms as well, with the data on the disk it will use:

```sh
python -B -m tools.server_scale --strict --folder /path/on/that/disk
```

Use `--format markdown` for a table. Both structured formats send progress logs to standard error. Read the exit status before consuming a report. A correctness failure can stop the fixture before it produces any report. The runner refuses optimized Python because disabling assertions would skip checks.

| Metric | Scope | Advisory target |
| --- | --- | --- |
| `refresh_ms` | Largest warm p95 among measured web views, including the 10,000-issue portfolio | Under 100 ms |
| `write_ms` | 50 local task starts | p95 under 50 ms |
| `search_ms` | 20 repeated local searches after one warmup, with 10,000 decisions and 1,000 issues | p95 under 100 ms |
| `initial_ms` | First local response for the 10,000-issue portfolio | Under 1,000 ms |
| `peak_mib` | Peak resident memory of the Python process over the entire exercise, including fixture setup and recovery | Report only |

Times measure local Python calls. Browser rendering, provider latency and file synchronization are outside the measurement. Peak RSS excludes child processes. Linux and macOS report it in MiB after platform-specific conversion. Other platforms show unavailable. Use a fresh process for every run.

**Team limits** are optional. CI reads `tools/scale-budgets.yaml`. Its empty limits keep shared-runner timings advisory. For a controlled runner, [compare revisions](web.md#web-performance) first and review the limits as code. This illustrative file enables two maximums.

```yaml
version: 1
limits:
  refresh_ms: 100
  peak_mib: 512
```

Pass the file with `--budgets PATH`. Without that flag no limits are enforced. Each maximum is inclusive and uses the unrounded measurement. An exceeded limit or unavailable required measurement exits 1. Unknown keys, duplicate keys, invalid values and missing configuration files exit 2. A review flag for an advisory target alone does not fail CI.

**Automation** can read `dailies.scale.v1` JSON. Check `passed`, `checks` and `slowest_view`. Each check includes its observed value, configured limit, advisory target and status. `measurements.views` includes separate cold and warm sample counts, minimum, median, nearest-rank p95 and maximum in milliseconds. The report also records writes, search, event count, platform, architecture, logical CPU count and Python version. Compare runs on equivalent hardware with the same fixture and percentile method. A single result cannot establish a performance regression.

## Read locally

Use a separate Python 3.13 environment for the documentation tools. Have Node.js 22 or later on PATH for the OpenCode walkthrough.

```sh
python3.13 -m venv .venv-docs
source .venv-docs/bin/activate
python -m pip install . -r docs-requirements.txt
python -m tools.reference --check
python -m tools.screens
python -m tools.walkthroughs
mkdocs build --strict
```

The walkthroughs run the installed CLI from temporary directories. Local stand-ins exercise all five assistant launchers, time a real test, verify results and check session attribution. Separately [try a real assistant](assistants.md#verify-the-integration) to verify skill discovery and permissions.

Open `site/index.html` in a browser or use `mkdocs serve` for live previews. The generated site is disposable. Edit Markdown in `docs/` and keep screenshots in `docs/images/`. Register each page in `mkdocs.yml`.

### Check the handbook theme

The offline guide follows the system’s light or dark preference and prints
on a light background. [Issue #338](https://github.com/troylar/dailies/issues/338)
covers the handbook, including search results and the compact phone header.
Screenshots keep their original colors.

After building the site, run the same keyboard and color checks as the
Windows Edge job. On macOS and Linux install Chromium for Playwright first.

```sh
python -m pip install playwright==1.57.0
# On macOS or Linux
python -m playwright install chromium
# On all platforms, from the repository root
python -I tools/handbook.py site
```

The check opens local files offline at 375 and 1366 pixels, switches themes
on the same page and verifies contrast for sample text, search results
and home page buttons at rest, on hover and on focus.
It checks focus after Escape and confirms print stays light.

## Installed recovery check

Every Ubuntu, macOS and Windows test lane runs the installed CLI against a disposable local SQLite database. After a pause and resume, the check backs up a running task and completes it in the original. It checks that neither the snapshot nor the live database can be overwritten. An empty backup must leave the restore destination unused. Retrying there with the valid backup must show the earlier running task and its five original events with publication paused. The original must still show the completed task with publication available.

Run `python -I tools/installed_cli.py` with the installed wheel’s `dailies` on PATH. Look for **Installed backup, overwrite refusal and recovery passed**. Each runner restores its own file. Testing an encrypted workspace or transferring a backup between systems requires separate exercises.

## Encrypted recovery across a policy change

In the **Check native key custody** step on Ubuntu and macOS with Python 3.13,
look for **Two publisher retirements survived recovery and signed rollback.
Event publication remains disabled.** Each CLI command runs the installed
wheel in a fresh process on a disposable runner.

1. Back up a synthetic workspace at rollout 41 with one retired publisher.
   Apply different rules at 42, retire a second publisher and save both decisions.
2. Remove the original workspace key. Check that the original is locked.
   Restoring with the new checkpoint alone must leave no published workspace.
3. Supply the matching records too. Verify the issue is readable and the
   restored policy is on hold. Presenting 41 against checkpoint 42 must fail.
4. Apply signed rollout 43 with the rules from 41. The policy hold should clear,
   both publishers should remain retired and event publication should stay disabled.

This drill retains the backup key in the same native service. The runner
simulates separate custody of the records and checkpoint. Loss of the entire
key service and recovery on another machine remain untested here.

## Native team snapshot checks

The Python 3.13 jobs on Linux, macOS and Windows each use the installed wheel to publish two synthetic revisions. Each reports artifact contains two public JSON reports and a binary proof for the second report and expires after one day. The reports are grouped by the wheel artifact ID so a retry uses reports from the same build. Three fresh runners each read all six reports and three proofs with the same wheel. The required CI check depends on all three readers.

Each reader should show one shared task, three contributors and one completion. An interrupted copy must leave revision one readable after reopening. Retrying with duplicate copies must count the task once. A late first revision must raise a warning and keep revision two in the running reader. The check also compares local file contents before and after reading.

[Issue #195](https://github.com/troylar/dailies/issues/195) adds a sender check to the native drill. Each publisher generates an ephemeral signing key and uploads only the public key and signature alongside the reports. The publisher step prints its public fingerprint and supplies it to the readers through job outputs. All readers must reject a changed report, accept the original once, recognize a retry and verify it after reopening.

To replay a CI run, extract the six JSON files and three proof files for the same wheel into one new directory without renaming them. Set the following variables from the matching publisher step logs. A missing or mismatched fingerprint stops verification. Never derive the expected value from the download. Use the same installed wheel as the original job with the `encrypted-team` extra (`cryptography>=51`).

```sh
export LINUX_PIN='<linux_pin from the Linux publisher>'
export MACOS_PIN='<macos_pin from the macOS publisher>'
export WINDOWS_PIN='<windows_pin from the Windows publisher>'
python -I tools/installed_exchange.py receive /path/to/reports
```

Each publisher also runs `python -I tools/installed_publish.py` in the installed environment. The drill ends a disposable child process immediately before and after replacing a snapshot. It opens the same tracker again, records another task, publishes and checks both generations. A process exit leaves the operating system running.

### Protected folder rehearsal

The macOS and Ubuntu Python 3.13 jobs run `python -I tools/installed_progress.py` inside
the disposable runner’s native key service session. A regular publisher and a
SQLCipher receiver each track their own issue with the same key. The installed
CLI opens a new process for every command. Only encrypted batches enter the
temporary folder. No files from this rehearsal are uploaded.

| Delivery | Accepted through | Expected observation |
| --- | --- | --- |
| 3 | 0 | Wait for 1 and withhold comparison |
| 1 | 1 | One open task, waiting for 2 |
| 2 | 3 | One completed task and a matching comparison |
| 2 again | 3 | Identical progress, three distinct observations |
| Conflicting 2, then 3 | 1 | Hold both later positions and preserve the local issue |

The receiver records a higher disabled epoch while a separate publisher
copy is offline. That copy can still produce a replay and new work. The
receiver must hold both, reject an earlier grant after restart, and keep its
local issue and event history intact.

The original publisher then confirms a higher disabled epoch. Sending new work and
replaying a queued batch with the old grant must both fail without changing
the folder. Suspension is exercised separately on each host.

### Cross-platform progress checks

Two separate jobs exchange **public test data** in the encrypted format.
The installed reader checks the received plan against the synthetic
publisher's second comparison code and rejects the earlier code without
printing tasks. Look for “Verified publisher history at pickup and refused
an outdated code.” on both platforms.

The installed reader also checks a truncated delivery, replacement with
the complete file and duplicate replay. Look for “Verified incomplete
delivery, repair and duplicate replay.” on both hosts. This uses synthetic
files and does not exercise a cloud sync client.

On macOS and Linux, `python -I tools/installed_progress.py publish` signs a
new synthetic stream with a fresh disposable publisher key. The one-day
`progress-<wheel artifact ID>-<OS>` artifact contains ten named files. Four
count batches travel with a synthetic grant and reference. Two plan batches
travel with `plan-grant.yaml` and `plan-expect.json`. Anyone can reconstruct
the test recipient key. Use only public synthetic data. The signing key,
vault, databases and key files stay on the originating runner.

Each fresh reader downloads the **other** platform’s vector and runs
`python -I tools/installed_progress.py receive` using the verified wheel,
SQLCipher and its native key service. Check both reader logs for
`passed replay and conflict checks`. Each must reproduce the table above,
including the conflicting second position and unchanged local history.

In that same vault, each reader receives plan revisions **2, 1, 1**. The
visible position advances from a gap to 2 and stays at 2 on replay. The
reader compares the pin and full plan digest with the publisher preview,
checks the nested tasks and scoped dependency, and excludes the private
condition. Applying a disabled grant at epoch 2 withdraws the view. The
local APP-1 history must stay unchanged throughout. Check for both lines.

- `Plan linux to darwin verified gap, pin, scoped dependency, duplicate and withdrawal.`
- `Plan darwin to linux verified gap, pin, scoped dependency, duplicate and withdrawal.`

Each reader also creates protected backups before and after suspending the plan.
The older backup passes offline inspection with its original grant checkpoint and
fails with the latest one. The newer backup passes, restores to a fresh vault and
refuses the old grant when the original files reappear. Check both reader logs
for `Suspended plan stayed unavailable after restore and stale replay.`
The restored local issue history must match the original. The encrypted backups
stay on the reader and rely on its key service. This exercise cannot establish
independent recovery or test an actual file synchronization provider.

The plan grant explicitly allows process pipes. The publisher sends revision 1
through stdout and replays it into a folder. Revision 2 starts in the folder
and is replayed through stdout. Each pair must match byte for byte. The
separate counts grant stays folder-only.

After checking the dashboard below, the second vault receives the same
plan through two routes. Revision 2 arrives first in a folder. A truncated
revision 1 through stdin must leave the cursor at zero and the plan hidden.
Retrying the complete batch through stdin must advance to 2 and match the
approved pin and digest. Replaying both files must advance zero positions.
After suspension, sending revision 2 under the old grant must fail and the
plan must stay hidden. Check both reader logs for these additional lines.

- `Mixed plan linux to darwin verified interruption, pipe retry, folder replay and withdrawal.`
- `Mixed plan darwin to linux verified interruption, pipe retry, folder replay and withdrawal.`

Each process pipe is local to its runner. GitHub Actions carries the synthetic
files between runners. This rehearsal does not qualify a live connection between
devices, a sync provider, production trust or protected Windows workspaces.

The same readers open a second disposable vault for a saved dashboard.
Look for **Pinned and project dashboards counted one upstream task and
withheld disputed progress.** Revision 1 pins WEB-1. Revision 2 selects
the project, including WEB-2 and WEB-3 added after the layout was saved.
WEB-1 and WEB-2 have different conditions on the same upstream issue.
WEB-3 depends on WEB-2.

| Arrival | Expected result on both platforms |
| --- | --- |
| 1 | One open upstream task. The pin covers one issue and the project covers three. |
| 3 before 2 | Both views withhold counts. The terminal withholds local conditions. |
| 2 and a retry | One completion, unchanged on replay. The project shows two direct dependents and one indirect dependent. Delivery remains unknown. |
| A different 2, then another 3 | Both views withhold counts again. No local issue event changes. |

The dashboard check compares the current report with the saved selection,
never a remote dependency graph. Rerun all jobs if the one-day test data
has gone stale or the grants have expired.

Anyone can decrypt these examples. The recipient bytes are deliberately public,
and the comparison and grant travel together for reproducibility. Never reuse
this setup for private work. It tests interoperability only. Real teams must
generate private recipient keys and verify the grant independently. Cloud
sync, confidential delivery between devices, protection of publisher storage,
offline revocation and power-loss recovery remain separate qualifications.
Windows currently exercises only the public report exchange.

## Windows CLI check

The Windows runner uses the default encodings of a normal Windows computer for the CLI check and a set of everyday tests. Do not set `PYTHONUTF8` there, or a character that Windows cannot print goes unnoticed.

The Windows runner checks the packaged wheel against its SHA-256 manifest and installs it outside the checkout. It creates a temporary database in a path containing spaces and non-ASCII characters, pauses and resumes a task, and verifies its completion after reopening. It checks a milestone snapshot, invalid input and two processes contending for a local state lock.

To match the Windows runner, use a disposable Python 3.13 environment.

On Windows, watch commands print one snapshot. Background web commands require macOS or Linux. The Windows job also installs Playwright 1.57.0 and runs `python -I tools/installed_dashboard.py` against the installed wheel in Edge. It tests a foreground CLI and browser round trip at phone and desktop widths. On macOS or Linux, install Playwright’s Chromium browser to repeat the same checks. Service management, protected storage and cross-device synchronization need separate qualification.

### Windows encrypted database rehearsal

The Windows CLI job runs the same synthetic SQLCipher exercise as
Linux and macOS against the installed Dailies wheel. To repeat it in a
disposable Windows x64 CPython 3.13 environment, install the candidate wheel
and run these commands in PowerShell from the repository root.

```powershell
python -m pip install --only-binary=:all: --require-hashes -r tools/storage-drill-requirements.txt
if ($LASTEXITCODE) { throw "SQLCipher installation failed" }
python -I tools/storage_drill.py
if ($LASTEXITCODE) { throw "Storage rehearsal failed" }
```

Require **Synthetic storage rehearsal passed** and a successful exit.
The drill checks the restored event history in a separate process, rejects
the wrong key and plain SQLite, interrupts replacement before and after the
rename, and checks writer contention and journal files. The keys and data
are temporary. This tests the database driver only. Windows vault access,
account permissions, key custody and encrypted team delivery remain
unqualified.

### Windows account key rehearsal

Only the disposable GitHub-hosted Windows runner should run
`tools/windows_keys.py`. Leave the runner guards intact. The step uses the
Windows keyring backend with local machine persistence for the runner
account and random test names. Each new Python process requests its own
key from that backend. The drill accepts no workspace or key arguments.

Check the step **Verify temporary Windows key custody across processes**.
SQLCipher exports the synthetic database to a copy with an independent
key. That copy must still open after the first key is replaced and then
deleted. A fresh process verifies absence after cleanup, including an
injected exception. No key or database is uploaded.

Look for **Verified private Windows directory and inherited database, WAL,
SHM and backup permissions** in the same step. Before creating either database,
the drill uses CI-only pywin32 to check the protected access list on a fresh directory created with
[Python 3.13 mode 0o700](https://docs.python.org/3.13/library/os.html#os.mkdir).
It expects full control for SYSTEM, Administrators and OWNER RIGHTS. It checks
that the owner is the runner account or Administrators and that each file
inherits exactly those grants. The live write-ahead log and shared memory
file are inspected before the connection closes. A mismatch fails the job.
The drill never changes permissions to make a check pass.

The two copies are synthetic. This checks one runner session and its local
filesystem. It does not qualify access from a second account, reboot
persistence, real backup recovery or the Dailies vault.
An interrupted runner may never reach cleanup. Never run this in a user
profile or on a self-hosted machine.

### Diagnose a dashboard startup failure

The installed test pins an issue at 1366 pixels, then opens an independent
375-pixel context. It keeps the 15-second heading assertion. A separate
phone context returns HTTP 503 for the work feed until the offline notice
appears. It restores the route and requires the normal refresh to show
the same pinned issue without reloading or changing issue history.

If opening a page fails, read the stage, script error count, first response
status for each resource and the last 16 events in milliseconds from startup. The labels identify the
document, application script and work feed. A status records response headers.
A finish records transfer completion. Neither guarantees a successful render.
Look for a missing request, a failed transfer or a script error before
investigating the heading. Empty or incomplete evidence cannot identify a
root cause. The startup summary omits addresses, response bodies, page text
and exception messages. Keep real data out of the disposable workspace.

## Refresh terminal and browser captures

```sh
python -m pip install playwright==1.57.0
python -m playwright install chromium
python -m tools.screens --refresh
python -m tools.screens
```

The capture script uses the built-in demo, a fixed UTC clock, in-memory stores and the dashboard’s own ANSI output. The managed policy screen also uses the checked-in team profiles and a disposable signing key. Its fixture should agree with [step 4 of the rollback walkthrough](policies.md#4-preview-a-new-requirement). Chromium renders the terminal cells and the default HTML report. The web captures use the packaged frontend and deterministic responses from the web view, served to Chromium through a local route fixture. Review the generated terminal, report, desktop and mobile captures for clipping and readability. The command prints the number of screens checked. Commit the changed images and `tools/screens.json` together.

The normal check compares both the rendered source and the image bytes with the manifest. It needs no browser. A new dashboard layout, different demo text or a changed report invalidates the matching snapshot. Visual review still matters for font rendering and layout.

## Update the reference and examples

Feature pull requests do not regenerate the reference, release notes or screenshots. They add a fragment under `changes/` and the integrator runs the checkpoint described in [Release Dailies](releases.md#checkpoint-pending-changes). Until then `python -m tools.reference --check` and `python -m tools.screens` print how many fragments are pending and which generated files are stale, and exit 0. They still fail on generation errors, such as a CLI command missing from `GROUPS`. With no fragments pending they compare strictly. The rest of this section describes the checkpoint review.

Reinstall the checkout after changing application code so the installed CLI and the checked-out parser agree. Run `python -m tools.reference` after changing the parser. Review the resulting `docs/commands.md`. This also syncs the packaged skill from `SKILL.md` and renders the repository, handbook and web notes from `dailies/changelog.py`. The checkpoint writes the first entry’s `date`, in YYYY-MM-DD format, from `--date` or today’s UTC date. This date appears next to the version in the footer and stays fixed across installs, time zones and PyPI checks. Each fragment supplies an issue number, a useful action and a command for each change. The checkpoint preserves every previous entry, including its date and status, and prepends the new one in descending numeric order. Only the latest stable build can pass the tag check. Refresh the screenshots and run the checks above. Mark a runnable shell block with `<!-- walkthrough -->` immediately before its fence to exercise it in CI. The walkthrough runner executes trusted repository examples in temporary working directories. It checks selected outcomes as well as exit codes. Keep network calls and real work data out of these examples. Add a final assertion to `CHECKS` in `tools/walkthroughs.py` for any new guide. Exercise both the returned status and the contents of the JSON response for expected gate failures.

Review the [dashboard tour](tour.md) and [first feature](start.md) and the six shortcut labels and captions in `docs/guide.js` when editing the demo. A changed percentage or task name can affect the surrounding explanation even if a screenshot has been refreshed.

## Match assistant assets to each build

The checkpoint writes the full package version, including any `.devN` suffix, in the root skill metadata and heading. It increments the preview number, copies `SKILL.md` to `dailies/SKILL.md`, writes `dailies/opencode.ts` as a `// Dailies plugin X` version line followed by the root `opencode.ts`, computes the SHA-256 digests of the final skill and plugin files and prepends them with the exact version to `SKILL_VERSIONS` in `assistants.py` and `PLUGIN_VERSIONS` in `integrations.py`. Old entries stay. Edit the prose of the root `SKILL.md` or the plugin source in the root `opencode.ts` in a feature pull request, but leave the version lines and maps alone. `dailies/SKILL.md` and `dailies/opencode.ts` are generated from those files: a feature pull request never edits them, and the checkpoint pull request must contain exactly the copies that `apply` writes. The packaged copies therefore match a digest in the maps at every commit, so installed copies stay recognized and upgradeable between checkpoints. The integration test requires both digests even while fragments are pending. The integration tests compare the bundled assets with the package, CLI and release notes. `python -m tools.walkthroughs` runs the OpenCode hook probe against both the installed plugin and the root `opencode.ts`, so a broken edit to the source fails before it reaches a checkpoint. A version label alone never authorizes replacement.
