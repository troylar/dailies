# Run a local pilot

Can someone pick up yesterday’s work, verify the right plan and recover it
after a failure? Use this rehearsal before bringing real project data into a
pilot. Run it in Bash with Python and the preview CLI in the same environment.
All three steps use one temporary workspace.

## Rehearse a handoff in two folders

Can the next shift trust a plan after a sync delay? This independent exercise
runs in temporary folders on one Mac or x86-64 Linux machine. It uses
synthetic work, fresh signing and recipient keys, SQLCipher and simulated key
services. It needs no personal Dailies database, account or cloud folder.

From the repository root in a disposable CPython 3.13 environment on macOS or
x86-64 Linux with glibc 2.28 or newer, use the same test provider as CI.
The installation steps may download packages. The test itself runs offline.

```sh
python -m pip install ".[encrypted-team]"
python -m pip install --only-binary=:all: --require-hashes -r tools/storage-drill-requirements.txt
python -m unittest -v tests.test_folder_pilot
```

Look for **Ran 2 tests** and **OK**. A skip means the storage provider is
missing and the rehearsal did not run.

| What arrives | What the receiver should see |
| --- | --- |
| Updates 3, 1, 2, 2 | Wait for missing history, catch up once, ignore the duplicate. |
| A different update at position 2 | Hold the conflict and preserve the local issue with the same ID. |
| Plan revision 2, a partial revision 1, then the repaired file | Withhold the incomplete plan. After repair, verify the pin, two remaining tasks and their dependency. |
| A suspended grant followed by a stale replay | Keep the plan unavailable after restore. |
| A replacement workspace without access to backup keys | Refuse recovery and leave the destination absent. |
| The same archive with separate simulated backup custody | Restore the original issue and grant checkpoint with publication disabled. |

The first test also verifies that a folder-only plan cannot be sent through a pipe.
It removes both original synthetic folders before the successful replacement
restore. The private recipient key is never copied into the replacement.

### What the hosted replacement check proves

On disposable Linux and macOS runners, CI repeats the second scenario
using the installed CLI in a fresh process for each command. The runner
removes the synthetic workspace key from its OS key service. Opening the
original must fail. An independently keyed backup must restore the exact
stream checkpoint, preserve local work and leave publication disabled.

The publisher blocks the old recipient, verifies a new grant with the
replacement and sends a fresh update. The first delivery advances once.
A retry advances zero times. The original recipient key cannot read the
new update and the replacement key cannot read the old one.

In the **Check native key custody on the disposable runner** step, look
for **Native recipient replacement passed** on both platforms. The check
removes temporary workspace, staging and backup keys. A terminated runner
might never complete cleanup. Keep this mode off personal and self-hosted
machines.

Both folders use one temporary account. The test keeps the original
recipient file only to check that the new data excludes it. It cannot
demonstrate physical device loss, independently held recovery keys,
managed cloud delivery or deletion of previously received data.

### Check both upgrade orders

Upgrade receivers before using `team-receive --until`. The dev58 receiver
supports pickup with a verified plan pin and stream code. It rejects the newer
wait option. Keep an exact wait failure visible. Never retry it automatically
without the code.

CI runs both directions on macOS and Linux with the installed candidate and
a pinned dev58 source checkout. To repeat it, use the disposable environment
above, install the candidate wheel outside the checkout, then run the following
from the candidate repository. The baseline must be a fresh, clean clone
including no ignored files.

```sh
git clone --no-local . ../dailies-dev58-pilot
git -C ../dailies-dev58-pilot checkout --detach 7b0bae4c2479cfc6e865ed6e2c9c32b550e4f4b4
python -I -B tools/rolling_handoff.py ../dailies-dev58-pilot
```

Look for both **Verified candidate to dev58 pinned pickup and restore** and
**Verified dev58 to candidate exact wait and upgraded publisher recovery**.
The recovery case upgrades the original publisher before checking its inventory,
blocking the lost key and sending to the replacement. The test uses temporary
folders and simulated key custody. It cannot establish cloud delivery or
enforcement by an older publisher.

### Resume updates after losing a receiving device

The second test receives batches 3, 1 and 2. It checks the shrinking gaps
and waits for all three batches before taking a backup. The publisher stays
available. The replacement restores the local issue, creates a fresh key
and receives one new batch twice. The count stays at **1 of 2 tasks done**.
The local issue with the same ID stays separate and publication stays disabled.

For a real incident, follow your organization’s device response process.
The rehearsal models these operator decisions for **one counts stream**.

1. Remove the lost device’s access to the shared folder. Identify every
   publisher and stream that used the key, including separate plan grants.
   [Block the verified lost key](team-dashboard.md#block-a-lost-recipient-key)
   on every updated publisher. Keep older clients offline.
   [Check the local grant inventory](team-dashboard.md#find-affected-streams)
   on each publisher and investigate every unaccounted stream.
   [Suspend each affected grant](team-dashboard.md#suspend-an-offline-publisher)
   and save updated publisher checkpoints. Confirm the old grant can no
   longer send or replay. Account for offline publishers before resuming.
2. Restore a verified protected backup with independent key custody. Confirm
   the saved backup ID and grant checkpoint. Keep publication disabled.
   Generate a new recipient key on the replacement with `team-keygen`.
   Keep the private file outside all shared folders.
3. Verify the replacement owner and public key through a separate trusted
   channel. The publisher uses `team-grant prepare` with only the new public
   key to create a fresh stream. Verify the approved digest independently
   with `team-grant check --expect` before sending any new work.
4. Send one authorized issue to a fresh folder. Scan twice with the new
   grant and confirm the cursor advances only once. Save fresh checkpoints
   and backups. Keep earlier records separate to avoid double counting.

The old key cannot open the new batch and the new key cannot open the old
batch in this exercise. Anyone who already has old ciphertext and its key
can still read that history. Recovery of a backup can also restore previously
received records. Suspension does not erase a lost device or update another
publisher automatically.

For the next shift, [wait for a specific handoff](team-dashboard.md#wait-for-a-specific-handoff)
with the publisher’s comparison code. The installed plan exercise verifies
the exact position before pickup, including after incomplete file delivery.

**Before a team pilot**, repeat the handoff on two approved devices using
a real sync provider and independently managed backup custody. This local
test cannot verify cloud behavior, identify the human behind a key or recover
an archive after every copy of its key is lost.

## Team file isolation

**Team file receipt remains disabled on every platform.** The existing
`attach` command manages local evidence. Never use it as a sync importer.
Reports and issue plans do not authorize attachment delivery.

The installed exchange drill runs on macOS, Windows and Linux. Each
publisher signs its second synthetic report with a temporary ML-DSA-65 key.
Each reader checks the public key against a separate CI job output, signs a
local permission decision, refuses a modified copy and stages the original
exactly once. It verifies the stored revision again after reopening. These
nine checks exercise the installed wheel within one CI run. They do not
establish trust between people or grant access to a real folder.

A separate crash test stages all six public report bodies as opaque bytes
using locally generated test identities. It stops a child process after insertion and
before commit, checks that no partial row survived, retries, verifies
every revision after reopening and checks that a nearby edit is intact.
It then revokes the sender, reopens the store and rejects a delayed duplicate.
It also restores a pre-revocation backup and checks that access stays revoked.
A separate crash drill stops between the two database commits and verifies
that a retry repairs only the original revision.
Run `python -m unittest tests.test_quarantine` with the `encrypted-team` extra
for the storage and permission checks.

| Boundary | What the internal storage code does |
| --- | --- |
| Input | Accepts bytes, a local scope, an opaque revision ID and an expected SHA-256 digest. No sender filename, output path, URL or renderer enters the interface. |
| Authority | A trusted local caller pins a separate ML-DSA-65 authority at creation. Its signed decision selects one sender for a locally assigned scope and epoch. Without a decision, writes fail. |
| Sender | The sender signs the scoped decision digest, immutable revision ID and content digest. The writer checks that the same decision is current under the database lock and checks expiry against the local clock. |
| Revocation | A higher signed epoch with no sender stops new deliveries and retries. Older or conflicting decisions fail. Previously held revisions remain verifiable. Earlier unsigned test stores support verification only. |
| Storage | Requires a dedicated, trusted local SQLite database and a separate random 32-byte key supplied by the caller. AES-GCM binds the encrypted body to its scope and revision. IDs, sizes and row counts stay visible. |
| Capacity | Applies explicit local limits for individual bytes, total payload bytes and revision slots inside the write transaction. Physical space for journals and database overhead is additional. |
| Retry | Verifies the held content before accepting a duplicate. A conflicting digest, incorrect key or failed verification stops the operation. Verification returns no file contents. |

The synthetic keys demonstrate local authorization, not human identity.
The caller must bind a unique scope to the intended workspace and recipient.
An offline machine cannot know about a revocation until it receives the
decision.

**Recovery in the offline drill** requires a second trusted local SQLite
file outside the holding database backup set. It commits the encrypted
permission decision and revision digests first. After restoring the holding
database, replay the current signed decision or a newer one. Missing revisions
block new work until an authorized sender supplies identical copies. If the
record is missing or its freshness is uncertain, stop. Restoring both files
together can silently undo revocation. There is no automatic recovery.
Stores created before independent recovery records allow verification only.

The internal recovery inventory compares up to 200 opaque revision IDs
with the independent record. It lists present and missing IDs without
decrypting any file bodies. A present ID alone says nothing about file
integrity. If the permission decision is behind, reconcile it first.
To check one file, the broker authenticates the selected revision against
the independent digest and returns only its byte count. This check works
after sender revocation and confers no permission to view or export.
Neither check repairs data or detects a simultaneous rollback of both stores.

### Local export review drill

The internal broker checks a proposed export without writing a file.
Each native reader supplies a temporary local signing key, a policy digest
and a new empty file in a private test directory. The broker takes an open
handle from the local caller. It never chooses a path from a received name.
It checks the named file against the handle before and after consent,
including the file identity, link count and size. The review also binds the
observed identities and modes of the directories from the root to the parent.
A changed ancestor stops the review even if the same empty file and its
immediate parent are back at the same path. The fixture uses a resolved
local test directory. It rejects observed symbolic links, reparse points,
parent traversal and paths over 128 components. Unrelated sibling edits
do not invalidate a selection. Local edits remain intact.

| Native reader | What the offline drill verifies |
| --- | --- |
| macOS and Linux | Open each directory relative to its parent, starting at the root, without following symbolic links. Keep the directory descriptors open through consent. Check the file name relative to the selected parent. Repeat the walk from the root before accepting the decision. |
| Windows | Open each existing directory by its local path from the root down. Hold the handles through consent, reject observed reparse points and compare the volume serial and 128-bit file ID on a second walk. The native drill reads all held identities during cancellation and verifies successful handle closure. |

Each platform stops if a required directory cannot be opened or identified.
Windows requires a filesystem that supplies these IDs. Its opens use full paths,
so this check does not establish directory-relative confinement.
There is no metadata-only fallback. The caller still supplies
the original reservation. Open handles preserve the observed directories,
but names can move and change between observations.

1. Verify the current sender grant, revision proof, independent recovery
   record and held bytes. Refuse a sender or grant issuer acting as approver.
2. Present the exact scope, permission decision, revision, digest, byte
   count, destination, policy and approver fingerprint for local review.
   Every request has a new random challenge. The decision expires at the
   earlier of five minutes or the sender grant deadline.
3. Release database transactions while the local operator decides. Check
   the signature and recheck storage, permission, destination, policy and
   expiry before accepting the review. If anything changes, start again.

A successful check returns no content or reusable permit. The temporary
test signer simulates consent. The check only covers the
observed path at two points in time. It does not establish human approval, a trusted
parent directory, protection after review or OS confinement.
The drill does not install a picker, open a viewer or enable export.

The installed reader also stops a separate process during simulated approval,
after it signs the request and saves a local edit. On restart the test preserves
that edit, rejects the old signature and requires a fresh review. It checks
both databases byte for byte. This covers a process exit before export.
Power loss and interrupted writes of received content remain untested here.

Before enabling receipt, independently verify identity and
decision distribution, key custody, rollback protection, native process and filesystem
isolation, retention, and explicit approval bound to an immutable revision
and destination. No viewer or export path connects to the holding area.
The [local revision comparison](web.md#file-history) uses a separate
interpreter for small text files. The native jobs verify that local
comparison works and that protected comparisons return metadata only.
These checks do not certify a sandbox for files received from teammates.

## Support matrix

| Area | Evidence available | Still requires validation |
| --- | --- | --- |
| CLI | CI targets Linux Python 3.11–3.15 and macOS 3.13 | Other operating systems, managed desktops and your installed assistants |
| Dashboard | Local browser with synthetic work | Your browser, device policy and accessibility requirements |
| Shift verification | A pinned plan and receipts in one local database | Identity verification and communication between devices |
| Shared folder | Read-only views of published summaries | Transport permissions, freshness and authenticity |
| Local attachment revisions | Linux, macOS and Windows CI publishers reopen two local revisions, export each to a new file and check that edits survive a repeat export. The shared summaries exclude the local attachment names and IDs. | Receiving team attachments remains disabled. These checks cover local files only. |
| Recovery | SQLite backup and restore to a new path | Protected storage, key loss and device replacement on your fleet |

These rows describe test scope. Check CI for the actual candidate commit.
Keep production acceptance and support commitments with your pilot owner.

### What happens if a local attachment save stops?

Each CI publisher uses a disposable database to interrupt a replacement after
staging its history, before commit. On reopen, the original must still be current.
The check compares the stored bytes, revision records and event history, then
retries and exits immediately after commit. A second reopen must show exactly
one replacement and its original parent. Both revisions must be readable.

The publisher also exits after writing three bytes of a local export. The
requested filename must still be absent. Retrying and exiting immediately after
publication must leave exactly the selected bytes at that name. The disposable
test directory contains any abandoned staging files.

This covers abrupt process exit on local storage. Power loss, synced folders
and incoming team files remain outside this check.

## 1. Leave a decision for the next shift

The first shift has finished the copy change. The next person must verify it.
Expect one of two tasks complete. Read the pending task before proceeding.

## 2. Verify the same plan

Sam requests verification. Maya receives and accepts the request, returns
the result and Sam acknowledges it. Each command uses the previous receipt.
The labels simulate two people on one machine. No message leaves it.

Sam remains accountable. Verification leaves task completion as a separate
decision. If a receipt is stale, inspect the [handoff](web.md#local-handoff-drafts)
and reconcile changes before acting.

## 3. Recover after an interruption

Recover a snapshot to a new path and confirm the receipt survived. Leave
publication paused. Verify the last review still names Sam as owner.

## Run all three steps

Copy the entire block into Bash. The subshell keeps your normal workspace
selection intact. The expected final refusal reads **Publication paused**.

<!-- walkthrough -->
```sh
(
set -euo pipefail
unset DAILIES_TEAM DAILIES_CONFIG DAILIES_SESSION DAILIES_FEATURE
pilot=$(mktemp -d)
# Step 1 · Leave a decision
export DAILIES_DB="$pilot/work.db" DAILIES_USER=Sam DAILIES_CONTINUITY=1
dailies plan PILOT-1 "Explain empty carts" --project Store
dailies add PILOT-1 "Write the empty state"
dailies add PILOT-1 "Check the empty cart on a phone"
dailies start PILOT-1 1
dailies done PILOT-1 1 "Copy ready to verify"
dailies show PILOT-1
dailies show PILOT-1 --json | python -c 'import json,sys; d=json.load(sys.stdin); assert (d["done"],d["total"])==(1,2)'

# Step 2 · Hand off the same plan
pin=$(dailies handoff PILOT-1 --json | python -c 'import json,sys; print(json.load(sys.stdin)["pin"])')
receipt() {
  python -c 'import json,sys; print(json.load(sys.stdin)["current"]["receipt"])'
}
r1=$(dailies shift PILOT-1 request --mode verify --to Maya --pin "$pin" --message "Verify empty cart" --json | receipt)
r2=$(dailies shift PILOT-1 receive --user Maya --receipt "$r1" --json | receipt)
dailies handoff PILOT-1 --pin "$pin"
r3=$(dailies shift PILOT-1 accept --user Maya --receipt "$r2" --pin "$pin" --json | receipt)
r4=$(dailies shift PILOT-1 return --user Maya --receipt "$r3" --pin "$pin" --message "Synthetic verification passed" --json | receipt)
dailies shift PILOT-1 ack --receipt "$r4" --pin "$pin"
dailies shift PILOT-1

# Step 3 · Restore and verify
dailies backup "$pilot/snapshot.db"
export DAILIES_DB="$pilot/restored.db"
dailies restore "$pilot/snapshot.db"
dailies shift PILOT-1 --json | python -c 'import json,sys; state=json.load(sys.stdin)["current"]; assert state["operation"]=="ack" and state["owner"]=="Sam"'
dailies sharing status --json | python -c 'import json,sys; assert json.load(sys.stdin)["publication"]=="paused"'
if dailies events --feature PILOT-1 > "$pilot/feed"; then exit 1; fi
test ! -s "$pilot/feed"
echo "Recovery verified. Synthetic files remain in $pilot"
)
```

## If something goes wrong

If a publisher backup predates a device loss, [restore missing publisher restrictions](recovery.md#restore-missing-publisher-restrictions) before considering any further sends.

1. Stop affected writers and publishers. Confirm the path with `dailies info`.
   Run `dailies sharing pause` outside assistant sessions and retain its ID.
   Already shared copies need separate handling by their custodians.
2. Notify your designated incident owner privately. Give the UTC time,
   candidate commit, platform, last confirmed action and impact. Keep database
   files, private messages and raw logs out of public issues.
3. Follow the [recovery guide](recovery.md). Compare receipts, task counts
   and later work before choosing a copy. Keep the original for reconciliation
   under your retention policy.
4. Have the responsible operator review each pause and downstream destination
   before resuming. Record who approved recovery and which checks passed.

For signoff, record the candidate revision, environment, operator, each
observed result, unresolved risks and the pilot owner’s decision. A passing
rehearsal leaves [release qualification](releases.md#recovery-and-sustained-activity)
open.

## Rehearse records failures offline

From a source checkout, run `python -m tools.records_drill`. The exercise
uses separate temporary publisher, team and archive files for one fictional
stream. Folder, relay and direct are labels. It accepts no files or credentials
and makes no connections.

| Exercise | Expected observation |
| --- | --- |
| A direct attempt encounters folder-only policy | The attempt is denied. Nothing silently switches routes. |
| Update 3 arrives first | Updates 1 and 2 are missing. A complete team view cannot fill an archive gap. |
| The same update arrives by another route | The archive recognizes one duplicate and reconstructs three updates after reopening. |
| The team receives competing versions of update 2 | The team view withholds reconstruction. The separate archive projection stays unchanged. |
| One of two holds is released | The remaining hold still blocks disposition review. |
| The publisher and team files are gone | The archive alone reconstructs draft, review and withdrawal in order. |
| Both holds are released | The complete archive needs owner review. Nothing is deleted. |
| A conflicting update arrives after review eligibility | The next check reads the archive again and returns **retain**. |

The model assumes a known final sequence. An unseen final update cannot be
detected without an independent expectation. The rehearsal removes the
source and team files before reopening the archive on the same computer.
This exercise cannot establish independent custody, network delivery,
issuer identity, protected storage or deletion from backups.
Before any enterprise pilot, obtain tenant and records-owner approval for
the exact data, destinations, roles, retention schedule and recovery process.

### Rebuild records on a fresh runner

The native CI exercise follows one fictional story from draft through review
to withdrawal. Each Linux, macOS and Windows publisher removes its scratch
workspace first. It then reads its surviving archive and writes one small JSON
file containing the publisher label, three ordered records and the names of
two holds. CI retains these public fixtures for one day. No database, notes or
attachment contents travel with them.

Open **Read all native reports** in GitHub Actions and expand **Rebuild three
synthetic archives and check retention decisions**. Each of the three reader
jobs should report a result for each publisher, nine combinations in all.
A reader checks the exact fixture before replaying each event twice in reverse
order. It closes and reopens the reconstructed database before testing holds.

| If you see | What to check |
| --- | --- |
| A missing or unexpected fixture | Check all three publishing jobs and the artifact set from the same package build. |
| An incomplete history or missing hold | Keep the exercise failed. The final withdrawal and both holds must be present. |
| A changed review decision | One remaining hold must still block review. Releasing both permits owner review only. A late conflict requires retention. |

To repeat the reader check from the same source revision, put only the three
public test files in a new directory named `records` and run
`python -m tools.native_records read records`. The reader accepts the exact
synthetic examples only. Keep real data out of this directory.

The exercise demonstrates reconstruction in fresh jobs. It cannot establish
custodian identity, signed receipt validity or compliance with a tenant's
retention policy. No record is approved for deletion.

### Verify an archive receipt

From a checkout with the encrypted-team extra, run
`python -B -m unittest tests.test_custody`. The fixture encrypts three records,
delivers the second first, then removes the source file and reopens the archive
read-only. A separate test submits eight concurrent retries of the same record.

The experimental Python component `dailies.custody` requires a separately
provisioned, trusted SQLite database. Call `initialize(db)` once on a fresh
database. Use a dedicated idle connection for each writer. Never give it
your Dailies database. The caller must authorize submissions, encrypt the
records, protect the archive and provision a dedicated ML-DSA-65 key.
Store the raw public key and expected count independently of the archive.
Use unique opaque archive and stream labels of up to 64 lowercase ASCII
letters, digits, underscores or hyphens, starting with a letter or digit.
Labels, sizes and sequence numbers are visible to the storage operator.

- `submit(db, signer, authority, archive, stream, seq, payload)` returns a
  signature after commit. Retry with exactly the same ciphertext to recover
  the same receipt. Re-encrypting can change the bytes.
- `verify(authority, archive, stream, seq, payload, receipt)` checks the
  pinned public key and the exact submission. A different payload at the
  same sequence commits a signed conflict digest and raises an error.
  Further submissions there are refused. Preserve both sources for review.
- `recover(db, authority, archive, stream, expected)` returns ordered encrypted
  records only when every sequence from 1 through the external count verifies.
  Inspect `missing` and `conflicts` when `records` is absent. An invalid
  signature or unexpected sequence raises an error.

Start a new stream before exceeding 10,000 records or 64 MiB of ciphertext.
Each record may contain 1 byte through 1 MiB. Allow additional space for
signatures, conflicts and SQLite overhead. A receipt proves acceptance of
bytes. It cannot prove continued retention or detect a rollback of the whole
archive by itself. Keep receipts and recovery keys separately. This component
does not run a service, enforce holds, authorize deletion or export any data.

### Review archive holds

Run `python -B -m unittest tests.test_retention` from the source checkout
with the encrypted-team extra. The local Python preview evaluates one stream
at a time. Keep records with different obligations in separate streams.
It makes no tenant changes and has no disposal operation.

Use a dedicated trusted archive connection with the custody tables above.
Call `retention.initialize(db)` once to add the decision history.
Pin two **different** raw ML-DSA-65 public keys independently of the database.
The archive signs receipts. The records owner signs schedule changes.

The following example assumes an existing archive containing one synthetic
record, an authorized test owner key and an independently known empty decision
history. The dates and duration only illustrate the calculation.

```python
import json
from datetime import date
from dailies import retention

stream = retention.Stream("vault", "alpha", archive_public, owner_public)
rule = retention.Schedule(
    policy="demo-v1",
    jurisdiction="demo",
    classification="release",
    expected=1,
    closed=date(2024, 2, 28),
    days=2,
    place=("audit", "dispute"),
)
proposal = stream.preview(db, None, rule)
print(json.loads(proposal.body))
```

Inspect the scope, previous digest, revision, dates, releases and resulting
holds. After the records owner approves that exact preview, use the signature
and keep the returned decision digest outside the archive.

```python
signature = proposal.sign(owner_key)
current = stream.apply(db, None, rule, signature)
print(stream.audit(db, current))
print(stream.review(db, current, date(2024, 3, 1)))
```

For the next decision, pass the independently confirmed latest digest in
place of `None` to both preview and apply. Set `place=()` and
`release=("audit",)` to leave the dispute hold in force. Up to 128 opaque
hold labels may be active. Avoid names, personal data and case details.
Decision metadata and signatures are visible in the archive.

- Reapplying the same decision is safe. Refresh after a competing change.
- Closure plus the configured calendar days sets the review date. A later
  schedule cannot reduce the existing date or expected count. Reopening
  suspends review until the owner signs a new decision. Missing classification
  or closure also requires retention.
- Review verifies the decision history and the signed records in one read
  snapshot. Treat an error, stale checkpoint, gap or conflict as a reason to
  preserve records. Confirm the latest checkpoint with the owner after any
  restore. A stale database paired with an equally stale checkpoint can hide
  later holds.
- **Needs owner review** authorizes no deletion. Recheck before acting.
  Tenant enforcement, evidence across replicas, authenticated operator roles,
  clock management and independent checkpoint distribution remain separate.

### Inspect an offline archive

With the encrypted-team extra installed, try the command without any files.
It creates an encrypted sample in memory with two signed holds. It never
opens your Dailies workspace.

```sh
dailies archive-review --demo
dailies archive-review --demo --json
```

**Keep records** means a hold, missing evidence, conflict, reopened item or
retention period prevents a clean review. Follow **Next**. Even **Owner
review required** does not authorize deletion.

For a real review, obtain a trusted, closed, unchanging local SQLite archive
copy from the custodian. Use a consistent offline snapshot without SQLite
sidecars. Never manually remove sidecars. Never open a live, synced or
untrusted database. Separately obtain the latest checkpoint from the records
owner over a trusted channel. Confirm the intended archive and stream with
the owner. Do not accept a checkpoint bundled with the database.

```sh
dailies archive-review records.db --checkpoint current.json
dailies archive-review records.db --checkpoint current.json --json
```

#### Locate missing submissions

For a private reconciliation with the custodian, add `--sequences`. The default
report shows counts only. Sequence positions can reveal activity patterns.
Keep them within the authorized review.

```sh
dailies archive-review records.db --checkpoint current.json --sequences
```

For example, a stream expecting eight submissions might show these lines.

```text
Missing sequences · 2–3, 6–7
Conflicting sequences · 4
```

Ask the custodian to recover 2, 3, 6 and 7 and reconcile the competing
submissions at 4. With `--json`, the optional `sequences` object contains
`"missing": [[2, 3], [6, 7]]` and `"conflicts": [[4, 4]]`. Both ends count.
An empty list means no positions in that category. A hold can still take
priority over either finding. Repeat the review with a fresh offline copy
and independently confirmed current checkpoint after reconciliation.
This command never repairs records or releases holds.

#### Prepare the checkpoint

The owner can produce the checkpoint from the approved stream and digest in
the [hold example](#review-archive-holds). Use a new private destination.
The file contains public keys, opaque scope labels and the decision digest.
The file itself cannot authenticate its sender.

```python
from dailies.archive_review import checkpoint

with open("current.json", "xb") as output:
    output.write(checkpoint(stream, current))
```

The command checks the signed decision history and record receipts on the
current UTC date. Output includes the decision, reason, date, due date,
active hold count, missing and conflicting record counts and next action.
Missing due dates are `null` in JSON. No hold names or record contents are
printed. A zero exit code means review succeeded, including when retention is
required. Check `demo`, `decision` and `reason`. The field
`deletion_authorized` is always false. On any error, preserve the records
and obtain fresh evidence. A matching stale pair cannot reveal newer holds.
