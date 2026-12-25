# Release Dailies

A version tag identifies a single commit. The Release workflow builds the distributions, runs the same checks as a pull request, then waits for approval before uploading those files to PyPI.

## What runs

| Event | Result |
| --- | --- |
| Feature branch push | Check issue references for new commits |
| Pull request, merge queue or main push | Run CI and report **Dailies CI** |
| Manual CI run | Verify the selected revision without publishing |
| New annotated `vX.Y.Z` tag on a commit reachable from main | Run CI, wait for the `pypi` reviewer and publish the approved files |

In a merge queue, CI also checks that the queued pull requests' fragments are valid together (for example, that no two use the same release label) and that a queued checkpoint still replays from the current target.

CI checks issue references, workflow syntax, formatting and the release version. It builds a source archive and then builds the wheel from that archive. For both distributions, the verifier checks the package name, version and Python requirement, rejects missing, duplicate or unexpected files, and compares every file under `dailies/` byte for byte with the checkout. A separate smoke test runs the installed CLI.

Linux jobs install that same wheel on Python 3.11 through 3.15. macOS runs Python 3.13. The Linux 3.13 job enforces 100% package line and branch coverage and checks the handbook, examples, CLI and 100,000-task fixture. The [scale report](maintainers.md#read-the-scale-report) shows timing and peak process memory in the Actions summary. Only configured performance limits block the run.

The aggregate check fails if any dependency fails, is cancelled or is skipped. After the workflow first runs, make **Dailies CI** a required check for main in the repository rules. Keep the issue reference in the final squash or merge message.

## Verify the installed handoff

The Linux and macOS Python 3.13 jobs run the [offline folder pilot](pilot.md#rehearse-a-handoff-in-two-folders)
from the installed wheel. Reproduce the check from the repository root
using a disposable CPython 3.13 environment with the candidate wheel installed.

```sh
python -m pip install --only-binary=:all: --require-hashes -r tools/storage-drill-requirements.txt
python -I tools/installed_pilot.py
```

The check requires isolated mode, enabled assertions, the matching installed
package files and both pilot tests. Missing SQLCipher makes the check fail
even if the test runner reports skipped tests as OK.

The replacement exercise receives batch 3 before 1 and 2. It checks that
the missing range shrinks from 1–2 to 2 and disappears after repair.
An encrypted backup taken while batch 2 is missing still matches the
permissions after repair. The [full stream checkpoint](recovery.md#verify-received-work)
must reject that copy during both offline verification and restore.
The same copy must pass with its original checkpoint in isolation.
The replacement must recover the repaired checkpoint before accepting new work.

The exercise also checks the [grant inventory](team-dashboard.md#find-affected-streams)
before suspension and after the first replacement delivery. The stale
grant must leave a stream unaccounted for. The two current files must
identify a suspended stream for the old recipient and a separate stream
for the replacement.

Record the exact candidate commit and both platform results. This check
uses synthetic folders and simulated key custody. Real tenant permissions,
provider delivery and independent key recovery require separate evidence.

## Rehearse an upgrade

On Linux and macOS, the Python 3.13 jobs install the public 0.5.0 wheel in a fresh virtual environment, create two issues and back up their history. The check replaces that installation with the candidate and verifies the active task, the original events and backup, and a new pause. It refreshes managed skills and hooks twice in a temporary home to catch unexpected changes on retry. This checks configuration files. Verify discovery inside each assistant separately.

The same job reinstalls the pinned 0.5.0 wheel in the disposable environment and uses a separate home with the original assistant files. It restores the pre-upgrade backup, finishes the previously active task, checks that restoring over those edits fails, and retries in a fresh database. Both the candidate pause and the recovered edits must survive. A rollback recovers only the backup point. Keep the newer database and its matching CLI separately for later reconciliation. Never point an older CLI at a newer store. For local instructions see [Back up and restore](recovery.md).

### Keep both histories after rollback

Before rolling back, make a **second backup** with the candidate CLI in a
different private location. Keep both backups, their matching installers
and the corresponding assistant configurations. Record which version
created each backup. If you later return to the candidate, select its
profile and restore its backup into an unused destination. Verify the work
on both copies before choosing where to continue. Edits made during rollback
remain on the rollback copy. Dailies does not combine diverging histories.

The installed rehearsal creates a nested test waiting on Taylor after
upgrade. After finishing separate work on the rollback copy, it reinstalls
the candidate, restores the second backup and checks the task identity,
parent, test flag, wait owner, start time and reason. Starting the restored
test must close the wait. Both backups, the source database and the
rollback edits must retain their recorded histories. Look for
**Recovered post-upgrade work** in both jobs. These checks use disposable
SQLite workspaces. Protected vaults require their own recovery procedure.

To repeat locally, start with one candidate wheel in `dist/` and an empty baseline directory. This needs access to PyPI for the public wheel and dependencies.

```sh
python -m pip download --only-binary=:all: --no-deps -d baseline dailies-tracker==0.5.0
version=$(python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
python -I tools/installed_upgrade.py baseline/*.whl dist/*.whl "$version"
```

If the public wheel digest differs, stop and verify its provenance. When adopting a new baseline, review the pinned digest in `tools/installed_upgrade.py`, the workflow download, and these instructions together.

## Configure once

1. In GitHub, restrict the `pypi` environment to tags matching `v*`. Require a reviewer and disable administrator bypass. Restrict release tag creation to maintainers and block tag updates and deletions in repository rules.
2. In the [existing project’s PyPI publishing settings](https://pypi.org/manage/project/dailies-tracker/settings/publishing/), add a GitHub trusted publisher. Set owner `troylar`, repository `dailies`, workflow `release.yml` and environment `pypi`. Use the filename only. Confirm the saved entry before tagging.
3. Keep publishing credentials out of the repository. Only the gated publish job requests an OIDC token. It downloads the artifact by ID without checking out project code or building again. See [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/adding-a-publisher/) and [GitHub environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments).

## Checkpoint pending changes

Feature pull requests add a fragment under `changes/` and never change the version, release notes, digest maps, generated references or screenshots. A checkpoint converts every pending fragment into one version. Run it from a clean, current main checkout by the person integrating, in its own branch and pull request.

```sh
python -m tools.checkpoint preview            # version, title, fragments and files, no writes
python -m tools.checkpoint apply              # next devN, today's UTC date, screenshots included
python -m tools.checkpoint apply --version 0.6.0 --title "Plan with milestones" --date 2026-12-31
```

- `apply` writes one `RELEASES` entry for all pending user-facing fragments. Each change is ordered by its own issue number, then by file name and then by its position in the fragment, so a fragment with changes for several issues is split into that order. When fragments have different titles, pass `--title`. When only internal fragments are pending, `--title` is required and the release has a title and no entries: the terminal shows it with 0 entries, and the dashboard’s **What’s new** list leaves it out. Without `--version`, a preview `X.Y.Z.devN` becomes `devN+1` and a stable version needs `--version`. A version that does not sort after the current one, or does not use plain `X.Y.Z` or `X.Y.Z.devN` numbers without leading zeros, is refused, as is a `--date` that is not a calendar day. Both are checked before any file is written.
- It exits 1 and writes nothing when no fragment is pending, when only internal fragments are pending and no `--title` is given, or when a commit that the last checkpoint did not release cites an issue that no fragment covers. The boundary is the commit that brought the current `[project]` version onto the branch, so a `version` setting in another table does not move it, so a merge commit that repeats a checkpoint's references counts as released, while work merged while the checkpoint was open still counts. A fragment covers its `issue` values and every number in `fixes`. Add or extend a fragment for the missing issue. The checkpoint pull request check repeats this test against the real history of its base, so a checkpoint cannot approve work that has no fragment. Commits that reached the branch before the commit that brought `changes/` onto it, by merge or squash, are not counted, even when the adopting branch started earlier.
- It writes the version files, release notes, link table, skill and plugin copies, digest maps, `CHANGELOG.md`, `docs/changelog.md`, `dailies/static/releases.json`, `docs/commands.md` and the guide marker, verifies them with `tools.release`, refreshes the screenshots with `tools.screens --refresh` and moves the consumed fragments aside last. A second run reports that there is nothing to release. The generated Python uses the quotes and line breaks `ruff format` chooses, and the check reads existing entries by value.
- A fragment that reuses an existing label must reuse its link in `tools/updates.py` exactly, including an older link to a whole page. A new label must link to a prose page under `docs/` and a section on it, never to `commands.md` or `changelog.md`, which the checkpoint regenerates, so link to the prose page that describes the feature. The link is checked against the documentation the pull request would produce on its target, so a feature can add the page it links to and a section removed on the target since the branch started is caught. The check renders the page with Python-Markdown and the extensions in `mkdocs.yml`, after the `toc`, `tables` and `fenced_code` extensions MkDocs always loads, and accepts any element `id` in the result. A heading id or a `{#custom}` id counts, and so does the `id` of an HTML element, including one inside a heading such as `## Guide <span id="start">Start</span>`. A heading inside a code block, an HTML comment or a raw HTML block such as `<pre>` does not. Install `docs-requirements.txt` to run the check. Feature CI reports either problem against the fragment, and `apply` refuses it too. Feature CI also requires exactly one new fragment and valid UTF-8, and that the pull request's own new fragment covers every issue its own commits cite, so the next checkpoint will not refuse them. A fragment merged earlier does not count for this pull request. The fragment and link checks run on the proposed merge with the current target, so a fragment that clashes with one merged since the branch started, such as a repeated label, fails until it changes. A pull request that does not merge cleanly fails until the target is merged into it. If an invalid fragment has already merged, the integrator who owns the checkpoint opens a repair pull request that edits or deletes only that fragment. CI allows this edit when the fragment fails its checks at the base, including a broken link or invalid UTF-8, and nothing else may change in a fragment. CI also refuses a repair that would leave an issue cited since the last release without any valid fragment, because the next checkpoint would refuse it. Keep or replace a fragment that covers the issue, or delete only a fragment another one already covers. A repair pull request that also changes any other file needs its own new fragment like any feature.
- Run `apply` with the pinned Playwright browser installed. Browser captures are not reproducible byte for byte in CI, so the checkpoint check compares every generated file except `tools/screens.json` and `docs/images/` by content instead. The base checkout lists its screens with `python -m tools.screens --sources`, which renders nothing. The manifest must list exactly those screens with matching source hashes, every screen needs a PNG that matches its manifest entry, and a changed or new PNG must be a complete image. An image outside that list stays an ordinary asset that a checkpoint cannot change. Review the refreshed images before committing. A feature that adds a screen to `tools/screens.py` passes `python -m tools.screens` while a fragment is pending: the new screen has no PNG or manifest entry until the checkpoint, and the check says so. Any other missing PNG, or none pending, fails. Without the browser, `apply --no-screens` skips the capture and prints the `python -m tools.screens --refresh` step to run before committing.
- `apply` holds a lock on the checkout, so a second `apply` started in the same checkout exits 2 until the first finishes. It removes a fragment from `changes/` only when the file still has the bytes the release was made from, and it moves the file aside instead of deleting it. The moved files stay in a `.checkpoint-*` folder that ignores itself in Git, because a writer that still has a fragment open can save into the moved file at any time. Review the checkpoint, then delete the folder with the `rm -r` command that `apply` prints once nobody can still save a fragment. If a fragment is edited, added or removed while `apply` runs, for example during the screenshot refresh, it exits 1, names the file and deletes no fragment, so the edit stays. The last directory check runs after the fragments are moved aside, so a fragment added or recreated at any point before it is caught and every moved fragment is put back. A save that lands after that check stays in the `.checkpoint-*` folder. An unreadable fragment or a failed lock exits 2 with nothing written.
- Recovery after a failure, including a failed generator or screenshot refresh, a fragment that changed during the run or a file that cannot be written or deleted: `apply` exits with the original error, puts back every fragment it moved aside without writing over any file, and says whether every fragment is present. A fragment that cannot be put back safely, for example on a file system without hard links, or whose path was saved again, stays in the `.checkpoint-*` folder the message names. The message and the `rm -r` cleanup command name only the folder that run created, never a folder an earlier run left behind. Copy it back with the `cp` command in the message, or keep the newer file in `changes/`. Run `git checkout -- . ':(exclude)changes/' && git clean -fd docs/images/` to discard the generated files and keep every fragment, including an edited one. If the message names a fragment it could not put back, restore it with `git checkout -- changes/NAME`. Fix the cause and run again.
- Commit the result with `Refs #A, #B` for every issue in the release. CI runs `check-pr` on the checkpoint pull request. A pull request that changes generated files must start from the current target, so start the checkpoint again when main moves, and must contain only the output of `apply` from that target, plus the deleted fragments, and may also refresh `tools/screens.json` and `docs/images/`.

Use `python -m tools.checkpoint check-pr --base SHA --head SHA [--json]` to check any pull request. Exit codes are 0 for a pass, 1 for a rule violation and 2 for a usage or git error. A checkpoint's changed screenshots are decoded with Pillow, so install it first (`python -m pip install Pillow`). A feature pull request may not add a screenshot that the generator on the target, on the branch or at the merge base registers.

## Prepare a release

Use a release issue. First merge any installation and upgrade instructions as an ordinary feature pull request with its own fragment. Then run the checkpoint with the stable version and a title to set the same version in `pyproject.toml`, `dailies/__init__.py` and the first entry of `dailies/changelog.py` and to mark that entry `Released`.

```sh
python -m tools.checkpoint apply --version X.Y.Z --title "Release title"
```

Promotion creates a new entry from the pending fragments. With user-facing fragments pending, the entry lists their changes. With only internal fragments pending, such as the release issue's own fragment, `--title` is required and the entry has no changes. The notes of earlier previews stay under their own `devN` entries. Keep previous entries intact. Development versions such as `0.3.0.dev0` must remain `Preview` and cannot publish.

On Python 3.13, follow [the documentation checks](maintainers.md), check the reference and captures, and build into a new directory. Use uv 0.13 or newer. Older versions write GNU tar headers, which PyPI plans to refuse, and `tools.release` rejects them.

```sh
python -m tools.reference --check
python -m tools.screens
out=$(mktemp -d)
uv build --out-dir "$out"
python -m tools.release --dist "$out"
```

Merge the reviewed release change. Confirm the exact commit on main is a finished checkpoint (no pending fragments, and the tag check refuses a commit that still has them or cites work with no fragment), has passed CI and verify that the version is unused on PyPI and GitHub. Set `VERSION` to the approved stable version and `ISSUE` to its Dailies issue number. From a clean checkout of that commit run the following commands.

```sh
git fetch origin main --tags
test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" &&
  git tag -a "v${VERSION:?}" -m "Dailies $VERSION (Refs #${ISSUE:?})" &&
  python -m tools.release --tag "v$VERSION" &&
  python -m tools.issues --head "$(git rev-parse HEAD)" &&
  git push origin "refs/tags/v$VERSION"
```

`tools.issues` checks every commit in the history, as the release run does. Pull request checks read only new commits. The command needs a signed-in GitHub CLI. If it stops, nothing has been pushed: delete the local tag, fix the cause and start again.

## Approve and verify

Open the **Release** run. Check the commit, annotated tag, CI results and artifact SHA256SUMS. Review the package contents and changelog. Approve the `pypi` environment only when ready. The job checks the tag object again, verifies both checksums, and publishes with attestations. A separate **Verify public PyPI files** job polls the public index and compares both reported digests with the CI manifest. It retries temporary errors and partial listings for a bounded period. An unexpected file or hash mismatch fails immediately.

If CI fails, inspect the failed job before approving anything. If publishing fails, check which files are already on PyPI. Retry a transient failure only after verifying nothing was uploaded. For a partial upload, compare digests with the approved bundle and resolve the missing file separately. If a published package is incorrect, prepare a new patch release. Never move a published tag or reuse a published filename.

## Retry public verification

If **Publish** passed and **Verify public PyPI files** timed out, the package upload is complete. Re-run only **Verify public PyPI files** in GitHub Actions while the verified bundle is retained. GitHub reuses the successful CI and Publish job outputs. [Re-run a specific job](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs#re-running-a-specific-job-in-a-workflow).

If you saved the CI manifest, verify from a checkout of this guide without requesting an upload.

```sh
python -m tools.verify_publication 0.4.0 /path/to/SHA256SUMS
```

Use your actual release version and its approved manifest. Keep the manifest with the release record so you can verify after GitHub's artifact retention expires. An unexpected filename or digest requires investigation before taking any further release action.

## Historical baseline

[Version 0.2.0](https://github.com/troylar/dailies/tree/v0.2.0) predates this workflow. Its annotated tag points to commit `2af54655110137446597f6b3c5672bdb700bcc8c` on the original milestones branch. Both rebuilt files matched [the published distribution](https://pypi.org/project/dailies-tracker/0.2.0/#files). The tag records their SHA-256 digests. No package was republished.

## Check a retired publisher after rollback

Install the candidate wheel in a disposable Python 3.13 environment. From
the candidate checkout on Linux or macOS, run
`python -I tools/installed_recovery.py` to exercise encrypted reports locally.
Signing requires POSIX file permissions. CI also runs a cross-platform
exercise using signed public reports. Each command opens a fresh process.

```sh
# On Linux, generate the synthetic public fixture in a new file.
python -I tools/installed_recovery.py --publish recovery.json
# Copy only recovery.json to the test receiver. Run on Windows, Linux or macOS.
python -I tools/installed_recovery.py --receive recovery.json
```

The fixture contains public keys, synthetic signed reports and signed policy
packages. CI transfers this file alone for this check. The Windows receiver
does not sign or use private key files. All receivers follow the same steps.

1. Enroll the receiver, change the review source from human to CI and back up
   the workspace before retiring a publisher.
2. Take the original receiver offline. The stale backup alone must fail against
   the saved retirement checkpoint and leave the destination unused.
3. Restore with the matching records. The publication hold must survive a
   mismatched policy checkpoint. Confirm the earlier human review rules under
   a newly signed, higher rollout before resuming.
4. Verify the retired publisher stays excluded even after the receiver accepts
   a separately trusted replacement and reopens the old trust file.

A failed check blocks the release. Keep the affected receiver offline and
[review the recovery records](recovery.md#recover-missing-retirements-on-a-replacement-device).
Each receiver uses a disposable SQLite database and simulates separate
operator inputs on one runner. Independent custody, physical device
loss and retirement on every other receiver require separate verification.

## Recovery and sustained activity

From the candidate checkout, run `python -m tools.soak` for a disposable
200-event smoke check. The tool uses a temporary local database, a second
read connection and a separate restored copy. It checks each visible revision,
the count, order and content of acknowledged events, rebuilt summaries and
the publication hold on the restored database. Existing work stays untouched.

For the full exercise, use a dedicated awake runner with ample free temporary
space. Record the candidate commit, Python version, platform and runner
configuration with the output of `python -m tools.soak --soak`. This writes
one event per second for 72 hours, creating an issue every 100 events and
cycling through task creation, start and completion. Collect the hourly JSON
and final result. A ten-second scheduling tolerance allows brief jitter.
Discard interrupted runs. Short runs cannot qualify a release.

### If a drill stops

Keep at least 1 GiB free beyond the temporary data. The drill checks free
space before creating its database and before every event. After the
checkpoint it budgets two database copies for backup and restore, then
checks again for one copy before restoring. These checks sample free space.
Other processes can still consume it, and SQLite may need extra scratch space.

Capture standard error alongside the hourly output. A handled failure exits
with code 1, or 130 for a keyboard interrupt. The error JSON includes
`stage`, `observed_events`, `error`, and the most recent `free_bytes` and
`required_bytes` when available. A fixed drill diagnostic may also include
`reason`. For example, if the backup stage needs more bytes than are free,
make space or choose a larger local temporary volume and restart from zero.

The count shows the last revision seen by the second connection. It cannot
be used to resume or certify a partial run. A hard kill or power loss may
leave no error report. Require a successful exit and the final 72-hour
result with the replay digest before accepting endurance evidence.

Compare read and write p95, final bytes per event, sampled WAL peak,
checkpoint time and backup plus restore time across comparable runners.
The growth figure includes the initial schema. A summary lookup measures
database visibility only. Keep the web scale exercise as a separate gate.

Before launch, also exercise upgrades from supported versions, clean installs,
mixed clients, offline recovery, lost devices, key rotation, managed desktops
and policy rollback. Track outstanding reviews and rerun failed gates on the
candidate. The local exercise covers a single SQLite workload. It cannot
establish encrypted storage recovery, sync correctness or pilot acceptance.
