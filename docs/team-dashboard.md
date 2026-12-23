# See the whole team's progress

[Install Dailies 0.4 or later](start.md#install-dailies), then run `dailies web --demo` and choose **More → Team report**.

Riley and Sam each report five items. They share three, so **Everyone** shows seven. The team has eight tasks left. Expand **Verify session expiry** to see the two reports behind its four completed tasks. Select **Riley** to narrow the scope, then **Clear filters** to return to the team.

[![Team dashboard showing 16 of 24 tasks complete, two contributors and one blocked issue](images/web-team.png)](images/web-team.png)

## Before protected setup

Use macOS or Linux for a protected handoff. A vault needs the supported OS
key service and SQLCipher. Private keys require POSIX ownership checks.
These requirements apply even if your files sync through OneDrive or Google Drive.

On Windows, `policy keygen`, `team-keygen`, `team-notice-keygen` and
`vault-create` stop before creating a key or directory. You can still
track issues locally and read approved public reports. If you need protected
delivery, switch to an approved supported device and create a fresh key there.
Keep existing files private. Never copy another recipient’s key, relax the
checks or put a local database in the shared folder.

## Connect your team

1. Create a dedicated folder in OneDrive or another file sync service. Share it with your team and keep it available offline on each computer. Each person uses their own local path.
2. Keep a separate local Dailies database for each contributor. Keep the SQLite files **outside** the synced folder. Restored copies of one database share a publisher identity.
3. Agree on a unique display name per contributor and a common reference per shared issue or feature. Link related work [under a parent](hierarchy.md) in each tracker.
4. Each contributor publishes their own selected projects. For example, Riley can run the following with a real project called Portal.

```sh
shared="$HOME/OneDrive/Dailies"
dailies share --folder "$shared" --project Portal --as Riley
dailies web --team-folder "$shared"
```

Sam runs the same commands on a separate computer with `--as Sam` and the local path to the same shared folder. Anyone with read access can run just the web command, even without a local tracker. The Team view includes your work once you publish it.

**Publish again when you want others to see changes.** Repeat `--project` for each project you want in the same update. Each publication replaces your previous selection for that folder. The open dashboard checks for changes every few seconds. Your sync service determines when other computers receive them.

## Try two contributors on one machine

This example uses two fresh practice databases and a temporary folder. Both people use different local issue keys for the same work.

<!-- walkthrough -->
```sh
practice=$(mktemp -d)
shared="$practice/team"
mkdir "$shared"
for name in Riley Sam
do
  (
    export DAILIES_DB="$practice/$name.db"
    dailies plan ACCESS "Self-service access" --project Portal --ref dailies:access
    dailies plan "$name-5" "Session expiry" --project Portal --ref 'example/portal#5'
    dailies hierarchy "$name-5" --under ACCESS
    dailies add "$name-5" "Verify session expiry"
    dailies share --as "$name" --project Portal --folder "$shared"
  )
done
```

Run `dailies web --team-folder "$shared"` in that shell. Expect two contributors, one feature and one issue with one remaining task. Leave the browser open. Press **Ctrl+C** in the terminal to stop the web view when finished.

## How counting works

| What the two trackers report | What you see |
| --- | --- |
| The same GitHub issue URL or `owner/repo#5`, or the same full Jira URL such as `https://jira.example.org/browse/WEB-5` | One issue with each contributor's report. A bare key like `WEB-5` stays local to its tracker. |
| A common `dailies:access` reference | One shared feature or issue. An explicit key takes precedence over tracker references. Use a distinct key for each work item. |
| Several possible matches | A separate row marked **Review**. Agree on a single explicit reference before combining the reports. |
| The same task counts | The board counts that issue once. It compares totals, without combining individual task lists. Give distinct work its own child issues. |
| Different task counts | **Progress differs**. The disputed issue contributes no tasks to the totals until reports agree. Expand it to compare both versions. |
| Different statuses, conflicting parents or a circular hierarchy | **Review**. Conflicting or circular links are left out of the tree. Check each local hierarchy and republish. |

Feature totals include their own tasks and their descendants. Read the top summary for the overall total. Adding the visible rows together would count descendants twice. Tasks outside any feature stay visible. Contributor, project and search filters keep matching issues and show their parents for context. Expand a shared issue to see all its contributors, even when filtering by person.

## What leaves your computer

The folder contains readable JSON summaries with the publisher name, tracker ID, revision, timestamps for issue changes and publication, latest local PR and review check times when present, issue keys, titles, projects, status, recognized references, parent links within scope, progress, blocker counts and up to three current task names per issue. A fresh publication can still contain old PR evidence. Check those timestamps before relying on the update. The export omits notes, full timelines, repository path fields and raw test reports. Check titles and task names before publishing.

A checksum detects damaged files. In regular sharing mode, contributors report their own names. Use folder permissions to control access. Dailies keeps two alternating files per publisher so the previous report can survive a partial sync. Narrowing your selection does not retract previous copies or file history. Use separate folders for different audiences.

## Resume an interrupted publication

Check the shared folder and the last report your teammate can see. If the publisher process stopped during `dailies share`, the previous report may still be current or a complete new report may already be visible. With the original tracker, review the destination and projects before running the same command again. Check the revision in the returned receipt and verify the reader separately. A local write does not confirm delivery.

Dailies reserves a revision before writing the file. An interruption, a failed write or sharing to another folder can leave gaps in the numbering. The next publication preserves the last valid generation. Readers ignore incomplete `.part` files. An interrupted encrypted attempt can reserve the folder for encryption even when no file arrived. Keep the recipient settings.

If the folder cannot be listed or a prior file cannot be read, check access and confirm the sync client has downloaded it before retrying. If the tracker changed while preparing the report, review the latest work and sharing status first. If Dailies reports a newer copy, stop and identify the authoritative database. Do not reset revision numbers or remove another contributor’s files. These rules cover summary snapshots only. Protected progress batches have their own replay rules.

## Require signed snapshots

Use a dedicated exchange folder and a trust file kept on the recipient's local
machine, outside the synced folder. Distribute trusted public keys, tracker IDs,
and revision floors through your team's independent trusted channel. Keep
private keys outside the shared folder. Signing with a key file requires POSIX
owner-only file permissions.

On the publisher's machine, create a dedicated key and publish a signed Portal
summary. A signed snapshot includes readable JSON and an Ed25519 signature.
Use a folder with permissions appropriate for its contents.

```sh
dailies policy keygen ./portal-publisher.key
dailies share --folder ./portal-exchange --project Portal --as Riley \
  --exchange portal-pilot --signing-key ./portal-publisher.key --json
```

The key command prints the public key. The share command prints the publisher
`source` UUID and `revision`. Add the authenticated values to a local YAML file.
Replace the example UUID and key with the values your team verified.

```yaml
version: 1
exchange: portal-pilot
publishers:
  "00000000-0000-4000-8000-000000000000":
    public_key: "REPLACE_WITH_64_LOWERCASE_HEX_DIGITS"
    owner: Riley
    projects: [Portal]
    minimum_revision: 2
```

```sh
dailies web --team-folder ./portal-exchange --team-trust ./portal-trust.yaml
dailies depends PORTAL-51 --team-folder ./portal-exchange --team-trust ./portal-trust.yaml --json
```

In signed mode the receiver accepts matching source IDs and names with authorized
projects, valid signatures and revisions at or above the configured floor.
The dashboard shows **Signed snapshots required**. If the trust file is missing
or invalid, the reader withholds all team reports. Remove an entry from the local
trust file to withdraw that publisher. The running viewer reloads the trust file.
The viewer keeps the newest usable revision in memory during a session.
[Record a local checkpoint](#keep-a-checkpoint-across-restarts) to retain that
revision in the receiving workspace, and maintain the trusted minimum revision
for any new or restored workspace. A restore can carry
the same tracker UUID, so pause the replaced publisher before reusing a key.

## Encrypt summaries for selected recipients

Install the preview with the `encrypted-team` extra and a provider that supports
ML-KEM. Use a separate shared folder for encrypted summaries. Keep the publisher
signing key, recipient private keys, local recipient list and trust file outside
that folder. The key-file commands require POSIX owner-only file permissions.

Each recipient creates their own key and shares the printed public key through
the team's trusted channel. Keep access to the private key limited to that
recipient.

```sh
dailies team-keygen ./maya-recipient.key --json
```

On the publishing machine, list the approved recipient public keys in a local
YAML file. Each item is the full `public_key` value printed for that recipient.

```yaml
- "MAYA_PUBLIC_KEY"
- "SAM_PUBLIC_KEY"
```

```sh
dailies share --folder ./portal-encrypted --project Portal --as Riley \
  --exchange portal-pilot --signing-key ./portal-publisher.key --recipients ./recipients.yaml
```

A recipient uses the publisher trust file from [the signed setup](#require-signed-snapshots)
and their own private key:

```sh
dailies web --team-folder ./portal-encrypted --team-trust ./portal-trust.yaml \
  --recipient-key ./maya-recipient.key
dailies depends PORTAL-51 --team-folder ./portal-encrypted --team-trust ./portal-trust.yaml \
  --recipient-key ./maya-recipient.key --json
```

The dashboard shows **Encrypted snapshots required**. If your key cannot
open a current report, expand **Reports excluded from totals** to inspect
publisher IDs. Confirm the intended recipient list with the publisher through
your agreed channel. Keep private keys on their own devices. If no reports
are available, treat progress as unknown. Clearing a filter cannot grant
access. Other warnings, including conflicting records, remain visible.

**What is visible in the folder?** Only named recipients can
open the report content. The file exposes the exchange, source, revision and key
fingerprints. The preview uses the library's hybrid ML-KEM-768/X25519 HPKE suite
to wrap an AES-256-GCM content key per recipient. The existing Ed25519 publisher
signature authenticates the envelope. [Cryptography HPKE reference](https://cryptography.io/en/51.0.1/hazmat/primitives/hpke/)

To remove access to future summaries, update the local recipient list and
publish a new encrypted revision. Previous files remain readable with the old
recipient key. When a reader sees an authenticated newer revision that omits its
key, it withholds the superseded report in that session. [Record the newer generation as a checkpoint](#keep-a-checkpoint-across-restarts)
so the existing receiving workspace keeps withholding the superseded report after a restart. Use a new key and restart the dashboard when rotating its
recipient identity.

## Retire a lost publisher on this receiver

If a publisher loses a device, stop relying on its reports. On **each receiving
workspace**, verify the exchange name and the old signing public key against
your independent enrollment record. Anyone who can write this workspace can
make this decision. A shared folder or a trust file cannot retire a publisher.

1. Check the selected workspace with `dailies info --json`. Use an existing
   workspace outside the shared folder. Preview the decision without writing.
   Replace `OLD_PUBLIC_KEY` with the 64 lowercase hex characters of the
   publisher’s signing public key. Never enter private key material.

    ```sh
    dailies team-retire --exchange portal --public-key OLD_PUBLIC_KEY --json
    ```

2. Check the workspace, exchange and full key. **Retirement is permanent
   in this workspace for this exchange**, across all source IDs and recipient
   keys. Replace `TOKEN` with the returned `confirmation`. The token guards
   against a mix-up and grants no permissions.

    ```sh
    dailies team-retire --exchange portal --public-key OLD_PUBLIC_KEY --confirm TOKEN --json
    ```

3. Check for `retired: true`. Repeating the preview verifies the decision
   after an interruption. Confirming twice makes no further change. On the
   next refresh, signed and encrypted Team views drop the old reports.
   Other trusted publishers remain visible. Coordinate removal of the old
   reports from the exchange and remove the old trust entries locally.
   Dependency checks withhold remote evidence while folder warnings remain.
4. Verify the replacement signing key separately and authorize it explicitly.
   Existing revision checkpoints still apply. If local retirement records
   are invalid, stop using the reports and recover a verified workspace.

Save a [retirement checkpoint](recovery.md#check-publisher-retirements-before-restoring) independently.
Back up the receiver after retirement. Check the decision again before using
a restored workspace. A backup from before retirement, an absent workspace,
an older client or a disconnected receiver may lack this decision. Repeat the
procedure wherever needed. This does not recall copies, rotate recipient keys,
change other exchanges or govern unsigned reports. The same local retirement
also stops [encrypted batch receipt](#publish-and-receive) in this workspace.

## Review a signed retirement notice

A publisher loses a laptop. An authorized operator sends one proposal to
the team. Each receiving workspace can verify the same file offline. The
operator must still contact every receiver. Copying the file changes nothing.

### Prepare a notice

Agree on a dedicated retirement authority for this exchange through your
organization’s independent approval process. Distribute the public key or ML-DSA fingerprint
through that trusted channel. Never select the authority from the notice or
the folder containing it. Use a separate key from the publisher, policies
and other exchanges. Dailies cannot determine your organization’s approvers.

On an authorized POSIX signing machine, use an existing owner-only Ed25519
key file. For a disposable exercise, `dailies policy keygen ./retirement.key`
creates a fresh signing key and prints its public key. Keep the private key
outside the exchange. Set `PUBLISHER` to the verified old signing public key
and `EXPIRY` to the first invalid UTC day, in YYYY-MM-DD form.

```sh
dailies team-notice --exchange portal --public-key "$PUBLISHER" \
  --expires "$EXPIRY" --signing-key ./retirement.key \
  --output ./portal-retirement.json --json
```

The new file is signed and **unencrypted**. It discloses the exchange,
publisher public key and expiry. Send only that file through an approved
channel. Keep its bytes unchanged. The command does not retire anyone.

### Sign a notice with ML-DSA-65

For a post-quantum signature on the proposal, install the `encrypted-team`
extra on the signing machine and every receiver. Use the same verified
Dailies preview build with ML-DSA support. This pilot uses the
[cryptography ML-DSA API](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/mldsa/)
for [ML-DSA-65](https://csrc.nist.gov/pubs/fips/204/final).

On a POSIX machine, choose a new file on a protected local volume outside
the shared folder. The owner-only PKCS8 private key file is **unencrypted**.
Generate it once for the dedicated authority. Keep the original private
and distribute only the printed `authority` fingerprint independently.

```sh
dailies team-notice-keygen ./retirement.der --json
```

Set the same `PUBLISHER` and `EXPIRY` values as above. Use a new output
file for every proposal. A fresh signature can change the notice digest.

```sh
dailies team-notice --exchange portal --public-key "$PUBLISHER" \
  --expires "$EXPIRY" --ml-dsa-key ./retirement.der \
  --output ./portal-retirement.json --json
```

The signed file includes the authority’s public key. Each receiver must
supply the independently obtained `mldsa65:` prefix and all 64 lowercase
SHA-256 hex digits as one value. If the provider is missing or the notice
uses a different signature algorithm, stop. Never switch authorities just
to make verification pass.

This option covers **retirement notice signatures only**. It adds no
confidentiality. Existing publisher signatures, policy files and other
team messages are unchanged. This pilot has no independent cryptographic
certification or automatic enforcement of the organization’s chosen algorithm.

### Review on each receiver

Check `dailies info` and the current UTC date. Set `AUTHORITY` to the
independently verified Ed25519 public key or full ML-DSA fingerprint. Preview the decision.

```sh
dailies team-retire --exchange portal --notice ./portal-retirement.json \
  --authority "$AUTHORITY" --json
```

Verify `exchange`, `public_key`, `authority`, `expires` and `notice_digest`
against the approved decision. If the result already says `retired: true`,
no confirmation is needed. Otherwise, after explicit approval, set `TOKEN`
to this workspace’s `confirmation` and repeat the command.

```sh
dailies team-retire --exchange portal --notice ./portal-retirement.json \
  --authority "$AUTHORITY" --confirm "$TOKEN" --json
```

The receiver rechecks the file and expiry. Changed notices need a fresh
preview. An invalid signature, wrong exchange or expired proposal stops
the operation. Keep the receiver offline if a decision is disputed. Confirm
`retired: true`, save the [recovery records](recovery.md#recover-missing-retirements-on-a-replacement-device)
and back up the receiver. Tell the team which receivers still need action.

Expiry limits acceptance. It never undoes a confirmed retirement. A confirmation
helps prevent mistakes and is scoped to the workspace identity, which restored
copies share. It does not authenticate the operator. This preview provides
no authority rotation, automatic delivery
or proof that all receivers applied a decision.

## Keep a checkpoint across restarts

From the existing receiving workspace, record verified snapshots in the local
database. The command writes publisher source IDs, revision numbers and
digests. The dashboard and dependency queries read them automatically for the
same exchange when they use that database and trust file.

```sh
dailies team-checkpoint --team-folder ./portal-exchange --team-trust ./portal-trust.yaml --json
```

For an encrypted folder, use its receiving identity with
`--recipient-key ./maya-recipient.key`. Each recipient has a distinct
checkpoint scope. A newer authenticated publication that omits that key can
be recorded as a withheld revision even when its contents are unavailable.

A restarted reader withholds earlier snapshots and a different authenticated
report claiming the recorded revision. Use a newer verified revision to move
past a disputed one. Recording a checkpoint updates local metadata. Opening the
dashboard or querying a dependency leaves that metadata alone.

The publisher trust channel still supplies the minimum revision when setting up a
new workspace or recovering an older database. Keep the receiving workspace
outside the shared folder.

## If a report looks wrong

- **Stale** means the last publication is over 24 hours old. Check the displayed publication time, ask the contributor to publish again and allow time for sync.
- **Invalid snapshot** can appear while the sync client replaces a file. The viewer retries incomplete reads and preserves the last valid copy in memory. Only regular snapshot files are accepted.
- **Missing, delayed or incomplete** means Dailies may be showing an earlier valid copy. Check local file availability and the publisher's clock. The running viewer can retain a verified copy in memory. A fresh viewer can only read files present on disk.
- **Conflicting snapshots** means different copies claim the same publisher and revision. The reader withholds that revision and every later one from the same source while it sees the disagreement. It can still show a consistent earlier report and other contributors. Pause both publishers. Verify which tracker should continue, preserve the conflicting files for review outside the watched folder, reconcile the work and publish from one tracker. A higher revision alone cannot identify the right copy. If a sync provider silently overwrites a file or a reader loses its cache, a conflict can disappear. Signed mode checks publisher keys and scope against a local trust file. Device enrollment and recovery are separate controls.
- A snapshot is limited to 16 MiB. For a larger selection, split projects across dedicated folders. Each dashboard reads one folder.

For printable updates, see [reports](reports.md). For shared development standards, see [team rules](teams.md).

## Share roadmap order

Agree on a tracker reference and one planner for each issue. A teammate who reports implementation progress can leave planning fields blank. In a test folder with permission to share the selected project, each contributor can run

```sh
dailies share --folder ./team --project Portal --as Riley --roadmap
dailies web --team-folder ./team
```

Choose **Team → Order within features**. Parents stay with children. Rank, priority, start and due each sort siblings independently, with the shared identifier breaking ties. Everyone with the same snapshots and filters sees the same sequence. A refresh, clock difference or private pin cannot win a planning disagreement.

Expand **Review** to compare sources. One published value counts even if others omit it. Different values leave that field unsorted with the other missing values. Incompatible start and due dates withhold both. Agree on a correction, update or clear the field at its source and publish again. This never rewrites a teammate’s tracker.

The flag opts into version 2 snapshots. Only the four built-in planning fields are added. Ordinary shares still use version 1. Upgrade readers first since older clients may reject v2 or show a previous generation. Files are readable JSON with checksums. Use an access-controlled folder and remember previous generations and provider history can persist. Never sync a live database.

## Incident review

[Pause publication](recovery.md#pause-publication) across this workspace before reviewing a disclosure. Check active deliveries and copies already sent. A restored tracker requires a separate publication review.

## Exchange progress batches

This preview lets you rehearse offline delivery with synthetic issues. The
publisher selects issue keys from one project. Each encrypted observation
in a standard stream contains only the key, project, local event sequence, update time and completed
and total task counts. The receiving vault keeps these observations separate
from its own task history. The CLI shows the ten most recent observations in
batch order. The web team view still uses the summary snapshots above.

### Set up one stream

**Start with a publisher and a receiver.** Use two disposable workspaces
and a fictional project for your first rehearsal. The publisher needs a
regular workspace with sharing allowed and at least one issue in that project.
The receiver needs an existing [protected workspace](recovery.md). Install
the encrypted-team extra and use a supported provider and POSIX key files.
Keep both databases, all keys, recipient lists and grant files outside
the exchange directory. Use a dedicated local sync directory that supports
hard links for encrypted batch files only.

**1. Agree on keys.** Use the key setup above. The publisher keeps its own
signing key (`publisher.key`). The receiver keeps its own private key
(`reader.key`). Verify the public keys through a trusted channel. Put
exactly one receiver public key in the publisher's local `recipients.yaml`.

```yaml
- "PASTE_THE_RECEIVER_PUBLIC_KEY_HERE"
```

**2. Prepare on the publisher.** Select its database with DAILIES_DB.
Replace the project and exchange names and use the date approved by your team.
The example expires at the **start** of January 15 in UTC.

```sh
dailies team-grant prepare --project Portal --exchange portal \
  --signing-key publisher.key --recipients recipients.yaml \
  --expires 2028-01-15 --output grant.yaml --json
```

The command creates a new private YAML file. It reads the workspace identity,
derives the public identifiers, generates a fresh stream UUID and sets epoch 1.
Existing files are never replaced. Keep this file for later sends, retries
and suspension. Preparing again creates a **different stream**.

**3. Compare on the receiver.** Transfer the grant through your team's
approved channel. Verify the publisher, recipient, project, expiry and the
full 64-character digest independently. A digest copied from beside an
untrusted file cannot establish who approved it. Select the receiving
vault with DAILIES_DB and replace DIGEST with the verified value.

```sh
dailies team-grant check --grant grant.yaml --recipient-key reader.key \
  --expect DIGEST --json
```

Both commands return `dailies.team-grant.v1`. Check the role and status.
The publisher returns `prepared` and the receiver returns `matched`.
The digest covers the parsed
settings, so rearranging YAML fields keeps it unchanged. Changing a setting
changes the digest. If a check fails, verify the selected vault, recipient
key, expiry and current membership. A retired publisher or a different
stored revision needs a separate operator decision. Do not overwrite a
known grant to clear the error.

**4. Decide whether to proceed.** These commands leave both databases
unchanged. Preparation briefly takes the publisher write lock to recheck
sharing before creating the final file. A match describes the local copy at check time. It cannot enroll
a device, authorize a transfer or detect later file edits. Protect the
verified copies and check again after changes. Only proceed with publish
and receive after both operators approve the scope.

#### Grant fields for manual review

The generated file uses the existing format below. The placeholders and
zero expiration illustrate the fields only. A writable grant file gives
control over that device's trust settings.

```yaml
format: dailies.team.progress.v1
exchange: portal
source: "publisher UUID"
stream: "new stream UUID"
project: Portal
epoch: 1
public_key: "publisher public key in hex"
recipient: "recipient fingerprint in hex"
expires: 0
enabled: true
```

### Publish and receive

On the publisher, select up to 100 distinct issues. Each successful invocation
with an issue selection queues a new position. The encrypted file has an
opaque name. Written locally confirms only the local filesystem write.

```sh
dailies team-send --grant grant.yaml --signing-key publisher.key --recipients recipients.yaml --folder ./exchange --issue P-1 --issue P-2 --json
```

On the receiver, select the vault with DAILIES_DB. Use the actual filename
from the publisher. Omit the file option to reconcile the local grant and
inspect the stored stream.

```sh
dailies team-receive --grant grant.yaml --recipient-key reader.key --file ./exchange/progress-REPLACE.json
dailies team-receive --grant grant.yaml --recipient-key reader.key --json
```

- **Current** means all observed positions are contiguous. The receiver cannot tell whether the publisher has newer work offline.
- **Gap** means delivery is out of order. Check the [scan result](#read-the-scan-result) before requesting replay. On the sender, replace the issue selection with `--replay 2` to resend position 2 from the encrypted outbox. Identical observations count once.
- **Conflict** holds the disputed position and all later positions. Verify the publishing device and reconcile the disagreement before issuing a new grant.
- **Retired** means this receiver has [retired the signing key](#retire-a-lost-publisher-on-this-receiver) for the exchange. JSON returns only `{"status":"retired"}`. Earlier records stay stored but are withheld from the receiver output. A new stream or higher epoch with that key remains blocked. Verify a replacement signing key independently before issuing a new grant with a higher epoch. Preserve required records first.
- **Suspended** means the local grant expired or was disabled. Distribute a higher epoch with `enabled: false` to both sides and reconcile it locally. A higher epoch retires the prior stream data from the active tables and starts again at position 1. Preserve required records under your retention policy first. Existing copies in folders and backups require separate management.

### Share a reviewed issue plan

The [Linux and macOS handoff exercise](maintainers.md) shows how to verify
a missing revision, a repeated delivery and a withdrawn plan using synthetic data.

**What does the next shift need to pick up?** Use a fresh, dedicated stream
for one synthetic issue. Both devices need a build with `team-plan`. A normal
counts grant cannot send or accept plan details. Keep the local grant and
keys outside every exchange folder. Use the [setup steps](#set-up-one-stream)
above and verify the new grant digest and recipient independently.

**1. Preview on the publisher.** Choose an approved expiration date. Preparing
a grant writes a new local file. Preview reads the issue without sending it.

```sh
dailies team-grant prepare --project Portal --exchange pilot --plan-issue P-1 --signing-key publisher.key --recipients recipients.yaml --expires 2028-01-15 --output plan.yaml
dailies team-plan preview --grant plan.yaml
```

Review the issue key, title, counts, sequence, timestamp, local handoff pin,
task names, parent IDs, status, test flags, milestone IDs, dependency references
and affected task IDs. Empty task selections mean the whole issue. The pin
identifies the publisher's version. Notes, descriptions, private conditions,
actors, attachments and pull request fields stay local. A name or reference
can still reveal private information. Read every field before approving.
The limit is 500 tasks, 24 dependencies and 128 KiB of encoded plan data.
Resolve obsolete task selections locally before previewing.

**2. Send only after approval.** Replace REVIEWED_DIGEST with the preview's
confirmation value. Changing the issue or grant invalidates the review.
Use a fresh preview after changes. Keep this exchange separate from count
streams to avoid unrelated files in the scan.

```sh
dailies team-send --grant plan.yaml --signing-key publisher.key --recipients recipients.yaml --folder ./plans --plan REVIEWED_DIGEST
```

**3. Review in a protected receiving vault.** Check the trusted grant with
`team-grant check` before receiving. Use the receiver's own private key.
Never treat received labels as instructions or automatic matches.

```sh
dailies team-receive --grant plan.yaml --recipient-key reader.key --folder ./plans
dailies team-plan show --grant plan.yaml --recipient-key reader.key
```

For example, if batch 2 arrives first, the reader reports a gap. When batch
1 arrives, the reader can see batch 2. A duplicate of 1 cannot replace it.
A conflict, gap, expired grant or retired signer withholds plan details.
The latest received plan is a snapshot. The sender may have changed it since.
No tasks, ownership changes or dependency matches are imported. The web
team page continues to show summary snapshots. This preview is CLI only.

Add `--json` to preview or show for `dailies.team-plan.v1`. Compare
`plan.pin` for continuity and use the publisher's `confirm` only after review.
For withdrawal, distribute a trusted disabled higher epoch for the same
stream, including its `plan_issue`. Apply the publisher suspension and reconcile
the receiver with `team-receive` and that grant. Other devices learn of the
withdrawal only when updated. Treat queued copies, backups and previously
decrypted material under your retention policy. Withdrawal cannot recall them.

### Pick up remaining work

On a protected receiver, open the latest accepted plan for one issue. Use the dedicated plan grant and local recipient key from the receiving steps above. This CLI view reads a snapshot. It imports nothing and sends no acknowledgment.

```sh
dailies team-plan pickup --grant plan.yaml --recipient-key reader.key
```

Suppose the previous shift finished building a receipt. You will see the receipt group and its open payment test. The completed build step drops out. A requirement scoped to both tasks now lists just the test.

```text
1 left · 1/2 tasks done · Delivery unknown
Group #1 · Receipt delivery
To do
  #3 · Verify payment · Test · Under #1
Check requirements · Resolution unknown
Requires dailies:payment · #3
```

Review failed and waiting work first, then active, suspended and to-do tasks. This order does not establish priority or permission to start. Confirm active work with its owner. A whole-issue requirement remains visible even after all tasks finish. Check its resolution separately. Use `team-plan show` to see completed tasks and the original dependency scope.

**Did the sender confirm a plan pin?** Supply that independently agreed value to check the exact snapshot. Do not copy it from the plan you are trying to verify.

```sh
dailies team-plan pickup --grant plan.yaml --recipient-key reader.key \
  --expect-pin "${AGREED_PIN:?Supply the agreed plan pin}" --json
```

On mismatch, stop and confirm the current plan. Never retry without the required pin. Compare revisions below if the sender changed the plan. A match alone cannot establish that the publisher has sent every later change.

For automation, require a successful exit, schema `dailies.team-plan-pickup.v1` and status `received`. Require `pin_checked: true` when checking a pin. A gap, conflict or suspended stream withholds details. Never interpret missing items as completion. Read `epoch`, `position` and the issue update time `at` in Unix seconds. The `items` list contains only remaining leaves. Follow parent IDs through `groups` and check `requirements` once per reference. Empty task IDs mean the whole issue. A zero `total` means no planned tasks. Zero `remaining` with a positive total means all planned tasks finished. Delivery remains unknown in both cases. Treat received names and references as untrusted text.

#### Check for an update still on the other computer

Suppose your vault shows batch 4 as current, but a teammate has queued
batch 5. Before starting a shift, ask them to run
`dailies team-compare publisher --grant plan.yaml` and share the fresh
`dc1-p-` code through an approved private channel. On the receiver, use
the code for this handoff. Keep comparison codes out of shared logs,
screenshots and shell history. Command arguments can be visible locally.

```sh
dailies team-plan pickup --grant plan.yaml --recipient-key reader.key \
  --expect-stream "${PUBLISHER_CODE:?Supply a fresh publisher code}" \
  --expect-pin "${AGREED_PIN:?Supply the agreed plan pin}" --json
```

Each check is optional and independent. The stream check compares the
recorded grant, position and chain digest in the same read transaction
as the returned plan. The pin checks the agreed plan content. When using
both, require `received`, `stream_checked: true` and `pin_checked: true`.
Without a stream check, the response omits `stream_checked`.

- **Behind** means your vault lacks an update. Check delivery, receive
  the missing batch, then ask for a fresh code and try again.
- **Ahead** means your vault has more positions. Confirm the sender's
  workspace before proceeding. A shared prefix is insufficient.
- **Different** or **wrong-grant** requires review of both histories
  or the selected grant. Preserve both copies.
- An empty, suspended, retired or disputed stream or a gap still
  withholds work. Never retry by removing a required check.

A match applies to the supplied code. It cannot identify the sender,
discover changes after code generation, confirm ownership or prove
delivery to another device.

### Compare received plans

When you take over a shift, choose the encrypted batch you reviewed last
time. Use the original file only if your team still permits retaining it.
Run this in the protected receiving workspace with the current plan grant.
Replace the example path with the exact file from your approved exchange.

```sh
dailies team-plan compare --baseline ./plans/earlier.batch --grant plan.yaml --recipient-key reader.key
```

For example, the previous shift finished task 2, added task 3 and moved
a requirement between those tasks. The comparison might read

```text
Batch 1 → 2 · Epoch 1 · Read only
1/2 tasks · Delivery unknown
#2 · updated · todo → done
#3 · added · todo
Requirements · 0 added · 0 removed · 1 reassigned
Review dependency scope · #2, #3
Plan pin changed · Confirm the current plan before continuing
```

Use `team-plan show` for current names and context. Confirm the pin with
the sender before continuing. A private edit may change the pin even if
the shared task fields stay the same. The comparison checks the two
endpoints only. It cannot tell you what happened between them, whether
the issue has shipped, or who accepted the next shift.

For automation, add `--json` and require `dailies.team-plan-comparison.v1`
with status `compared`. Check `baseline` and `position` in the same `epoch`.
The latest task counts exclude groups. The `items` list includes group
and task IDs, additions, removals, changed field names and status transitions.
`requirements` counts changed references and reassignments. `affected_tasks`
combines the task IDs on both sides of those changes. `whole_issue` flags
a changed requirement that applies to the entire issue on either side.
Check `title_changed` and `pin_changed` separately. No title, task names,
dependency references or pin values appear in the comparison.

A missing, newer or mismatched file cannot serve as the baseline. The
receiver verifies the encrypted batch against the current grant and
the digest already recorded at that position. It cannot reconstruct
an earlier plan from a digest. A gap, dispute, empty stream, retirement
or suspension withholds details. Check the grant and reconcile the
stream before retrying. Comparison reads one file, writes no receipt,
retains no extra plan and never imports tasks or changes ownership.

### Connect a process pipe

**Use a new grant and two disposable workspaces.** This preview connects one
publisher process to one receiver process through a POSIX pipe. The receiver
still needs its own protected vault. No service listens on the network. Dailies
does not start a relay or authenticate an external transport. Use an independently
approved channel between devices and verify the endpoints before connecting them.
If only folders are approved, keep the existing grant and skip this section.

1. Follow [the stream setup](#set-up-one-stream) and add `--allow-pipe` to
   `team-grant prepare` only after approval. Choose a fresh output path.
   The new grant permits both folder and pipe delivery. Both builds need this
   option. Keep grants, workspaces and keys private on their respective devices.
2. Compare the new digest independently with `team-grant check`. Verify that
   both sides report **folders and process pipes** or `allow_pipe: true` in
   JSON. Existing grants omit this field. Editing a grant changes its digest.
3. For a synthetic rehearsal in Bash on one machine, replace these paths with
   the two private workspaces and keys. Use an approved issue and review the
   recipient before sending. Keep stderr separate from the pipe.

```sh
set -o pipefail
DAILIES_DB=publisher.db dailies team-send --grant pipe.yaml --signing-key publisher.key --recipients recipients.yaml --issue P-1 --pipe |
  DAILIES_DB=reader.vault dailies team-receive --grant reader-pipe.yaml --recipient-key reader.key --pipe --json
```

The publisher writes only encrypted batch bytes to stdout. Its stderr reports
the queued position. Use `--json` on the receiving side only. Require successful
exit on both sides and check the receiver's status and cursor. The sender cannot
confirm receipt. A dedicated plan grant still needs the reviewed `--plan`
digest. The transport can observe envelope metadata, size and timing.

One invocation consumes one batch, up to 256 KiB, followed by end of stream.
The pipe has a 30-second transfer budget. Keep one writer and one reader on
the pipe. A terminal, socket or regular file is rejected. Use a separate
invocation for another route. There is no automatic retry or fallback.

If interrupted, [compare positions](#compare-offline-positions) and review
membership before sending `--replay N` in place of `--issue P-1`. Reuse
the same grant and epoch. An explicitly approved folder replay writes the same
encrypted bytes, so the recipient counts the revision once. Previously sent
bytes cannot be recalled by a local pause or grant change.

### Publish to multiple folders

When the same recipient uses two approved sync locations, queue one update
and place the same encrypted bytes in both folders. Confirm permission for
**every destination** first. Both services can correlate identical files.
Use distinct local directories, with no symlinks at the selected endpoints.
Keep the workspace, grant and keys outside every folder.

```sh
dailies team-send --grant grant.yaml --signing-key publisher.key --recipients recipients.yaml --folder ./east --folder ./west --issue P-1 --json
dailies team-outbox --grant grant.yaml --folder ./east --folder ./west --json
```

The publisher checks up to eight destinations before queuing, then writes
in selection order. A successful multi-folder send returns the position and
number of local copies. Delivery remains unknown. The receiver can
[read both copies together](#receive-from-multiple-folders).

If the second write fails, the first copy may already have synced. Dailies
stops at the failed folder and leaves the queued revision available. Check
membership, the current epoch and the outbox before retrying. For an authorized
retry in the **same epoch**, use the same command with `--replay 1` instead of
`--issue P-1` for position 1. A matching copy stays in place. A differing
file stops replay for review. A changed grant requires a fresh membership
decision. Folder writes cannot be rolled back together.

Multiple folders add a `copies` array to each outbox item, in command order.
For example, `["present", "missing"]` means only east has a matching file.
The batch status prioritizes review, then missing, then present. Each page
still checks at most 50 files, so two folders yield up to 25 positions.
Keep the same folder order across pages. The check withholds the whole page
if a selected directory is unavailable. Single-folder responses retain
their original fields.

### Check queued files

If a teammate reports a gap, first check the **publisher's** workspace and
the folder for the agreed stream. No signing key or recipient list is needed.
The check reads encrypted bytes. Your sync client may download online-only
copies when those files are opened.

```sh
dailies team-outbox --grant grant.yaml --folder ./exchange
dailies team-outbox --grant grant.yaml --folder ./exchange --json
```

| Result | Next action |
| --- | --- |
| Present locally | The expected file matched the queued bytes when checked. Confirm the other side received it with the recipient. |
| Missing locally | Confirm the folder, sync status, membership and batch number before authorizing a replay. |
| Review file | The expected name exists but the contents differ or could not be read safely. Investigate before retrying. Leave the original untouched. |
| Suspended | The selected grant is disabled or expired. Check current membership with the team. |

For example, if batch 2 is missing after a failed write, a separately
authorized publisher can use the original `team-send` command with
`--replay 2` in place of the issue selection. That writes the queued
ciphertext again. Adding the issue again creates a new batch and leaves
the gap open. A local match alone cannot confirm remote delivery.

The JSON schema is `dailies.team-outbox.v1`. The queued count includes
previously written batches. Each page checks up to 50 expected filenames
in ascending order and ignores unrelated or renamed files. Continue with
`--start` set to `next_start` until it is null. To start at the position
a receiver requested, use that number directly. Each invocation is a new
observation. Keep the workspace, grant, epoch and folder the same and
restart if they change. Local sync can continue between file checks.

A new stream has zero queued batches. Inspection never adopts a higher
epoch, changes local state or repairs a file. A paused publisher, changed
grant, unavailable folder or concurrent append can interrupt a check.
Review the cause and run it again. Keep the outbox and grant private.
There is no browser view of these files.

### Compare offline positions

Before moving a receiver to another device, [save a stream checkpoint](recovery.md#verify-received-work)
so recovery can detect missing local history, pending batches and disputes.

**Did the last update arrive?** A receiver can show **Current** after four
batches while a fifth is still on the publisher’s laptop. Compare the two
local records without opening the exchange folder.

1. On the publisher, run `dailies team-compare publisher --grant grant.yaml`.
   Copy the whole line beginning with `dc1-p-` through an approved private channel.
2. On the receiver, select the receiving vault with `DAILIES_DB`. Substitute the
   copied code for `CODE` in the command below.

```sh
dailies team-compare receiver --grant grant.yaml --recipient-key reader.key --expect CODE
```

3. If the receiver is **behind**, check the indicated batch and sync status.
   To check the common history, return its `dc1-r-` code privately and run
   `dailies team-compare publisher --grant grant.yaml --expect CODE`.
   **Ahead** confirms a match only through the smaller position.
4. After normal receipt, compare again with fresh codes. **Matched** means
   the two recorded positions and their stored chain digests agree.

If the publisher is behind, stop and confirm which tracker is authoritative
before publishing again. For **different** histories, preserve both copies
for review. For **wrong-grant**, confirm the grant and epoch on both machines.
An empty stream needs its first position. A known gap, conflict, retirement
or suspension prevents code generation.

Either side can go first by omitting `--expect`. Add `--json` for
`dailies.team-compare.v1`. Check `status` even when the command succeeds.
The receiver checks for a digest record at every accepted position. If a
record is missing, stop and review the receiver backup before continuing.
This local check cannot reconstruct discarded batch bodies, detect later edits,
revalidate stored files or prove identity, receipt or delivery. Codes reveal
positions and can link repeated checks. Keep them out of public logs and
treat them as data. Comparing never authorizes or triggers a replay.

### Block a lost recipient key

After blocking a key, [save the recovery records](recovery.md#restore-missing-publisher-restrictions) so an older regular publisher backup can retain the restriction.

If a receiving device is lost, follow your incident process and remove its
shared-folder access. Stop all older publishers. Use the updated CLI on
**each publishing workspace**. Verify the full lowercase 64-character
recipient fingerprint independently against a trusted enrollment record.
The command accepts a public fingerprint. Keep private key files out of it.

1. Select the local publishing database and check `dailies info --json`.
2. Preview the permanent decision. The folder can be offline. No grant file
   or recipient device is needed.

```sh
dailies team-grant block-recipient --recipient-id "${RECIPIENT_ID:?Verify the lost key}" --json
```

3. Check `publisher` and `recipient` separately before confirming. A valid
   fingerprint can be blocked even if it has never been used here. With
   approval for this exact pair, set `TOKEN` to the preview’s `confirmation`.

```sh
dailies team-grant block-recipient --recipient-id "${RECIPIENT_ID:?Verify the lost key}" --confirm "${TOKEN:?Review the preview}"
dailies grant-checkpoint --include-outbox --json
```

4. Keep the complete [encrypted queue checkpoint](recovery.md#verify-the-encrypted-publisher-queue), including its prefix. Save the [checkpoint independently](recovery.md#check-stream-grants-before-restoring)
   and make a new backup. Repeat on every publisher. Review the inventory
   below, including plan grants, and suspend affected grants individually.
   Verify a new key and prepare new grants for a replacement device.

**What stops here** · Encrypted counts, plans, retries, pipe sends, new
grants and any encrypted snapshot that includes that fingerprint. A new
stream or higher epoch cannot override the block. Confirmation can be
repeated safely. There is no unblock command. Inventory reports
`recipient_blocked` separately from the original states of individual grants.

**What remains** · A write already holding the publication lock can finish
before confirmation takes effect. Existing copies, queued bytes, other
publishers and plaintext exports remain. Older clients ignore the block.
The local decision cannot establish the owner of a key or erase a lost device.

### Find affected streams

When a receiving device goes missing, check each publisher before deciding
which grants to suspend. Use the full 64-character lowercase `recipient`
fingerprint from an independently verified grant for that device. Never
supply a private key. Select the regular publishing workspace and reviewed
local grant files, including plan grants and disabled grants.

```sh
dailies team-grant inventory --recipient-id "${RECIPIENT_ID:?Verify the recipient fingerprint}" \
  --grant counts.yaml --grant plan.yaml --grant mobile.yaml
```

For example, if the first two files match the lost device and the third
belongs to another recipient, the command lists files **1** and **2**.
If four streams are recorded, **one remains unaccounted for**. Find the
remaining current file and repeat the check. The publisher stores grant
fingerprints, so it cannot identify the recipient of an unmatched stream.
The command inspects a private copy of the workspace made in the system
temporary folder. It refuses to run when that folder is the publisher
folder or inside it, so choose another temporary folder (`TMPDIR`, or
`TEMP` and `TMP` on Windows) and try again.

| Result | Operator action |
| --- | --- |
| Enabled | Verify the project, exchange, stream and file number. Review [suspension](#suspend-an-offline-publisher) separately for each affected stream. |
| Expired or suspended | Check the latest decision and recovery checkpoint before any reactivation. |
| Unmatched file | Check for a stale epoch, different workspace, edited file or grant prepared but never used. |
| Unaccounted stream | Obtain its current grant before ruling out additional exposure. |

Append `--json` for `dailies.team-grant-inventory.v1`. Each matching stream
appears once in `items`, with the first matching one-based file number.
`recorded` equals the number of items plus `other_streams` and
`unaccounted`. A nonzero `unaccounted` count or any `unmatched_files`
sets `status` to `review`. A successful command can still require review.
`accounted` means the supplied files cover this publisher’s recorded grants.
It says nothing about other publishers, unpublished grants, cloud access
or the identity of whoever holds a key.

The command reads up to 1,024 explicit files of at most 128 KiB each and
compares their source, stream scope, epoch and digest against one local
snapshot. A malformed file stops the report. Larger sets require separate
reviews, each showing its own incomplete coverage. No folders are scanned,
keys opened, grants changed or messages sent. Keep output private and
repeat after any change. Check offline publishers when they return.

### Suspend an offline publisher

If the sync folder is unavailable, you can stop **one existing stream on this
publisher** and keep the encrypted queue for review. You need the exact
previous enabled grant and an independently approved disabled replacement
for the same participants. Keep both local files outside the exchange.
This command requires no signing key, recipient key or folder access.

1. Verify the replacement with the team operator through a trusted channel.
   Its epoch must be higher and `enabled` must be false. Only the epoch,
   enabled flag and expiration can differ. The files are local trust inputs.
   Dailies does not authenticate the person who supplied them.
2. Select the publisher's database with DAILIES_DB. Preview the change.

    ```sh
    dailies team-suspend --previous active.yaml --grant disabled.yaml --json
    ```

3. Check the project, exchange, stream, proposed epoch and number of retained
   batches. If authorized, repeat the command with the confirmation value
   from this preview.

    ```sh
    dailies team-suspend --previous active.yaml --grant disabled.yaml --confirm TOKEN
    ```

A preview leaves publication unchanged. Confirmation updates the stored
grant for this stream only. It works while workspace sharing is paused and
leaves that hold in place. Earlier grants can no longer send or replay from
this publisher. A write that committed before the suspension may already
have created a file. Existing folder copies, backups and other devices are
unaffected. Distribute the current decision independently to each device.
Receivers must reconcile it separately with `team-receive`.

The JSON schema is `dailies.team-suspension.v1`. A preview returns
`status=preview` and a confirmation token. A successful application returns
`status=suspended` and `changed=true`. Repeating it reports no change.
For an already suspended stream, `previous_epoch` is null because the
stored decision only confirms the current epoch. If a batch arrives, the
grant changes or you select a different workspace path, preview again.
A token helps check your selection. It does not grant permissions.

**Before resuming**, preserve any required evidence. The next higher
authorized grant applied through `team-send` replaces this stream's queue.
After confirming a suspension, save a [grant checkpoint](recovery.md#check-stream-grants-before-restoring)
independently and take a fresh backup on each updated workspace.
A restored backup may predate the suspension. Keep sharing paused while
you verify the latest membership and reconcile the restored state. If
the previous grant is unavailable, keep the publisher paused and recover
the approved files with your team.

#### Before the first send

A device can go missing after a grant is prepared but before the publisher
registers its stream. First verify the workspace, recipient, exchange, stream
and both approved grant files independently. Check your record of prepared
grants as well as the inventory. An unknown stream could also mean you
selected the wrong database or restored an older backup.

```sh
dailies team-suspend --previous prepared.yaml --grant disabled.yaml --before-first-send --json
```

Expect `status=preview`, `before_first_send=true`, `previous_epoch=null`
and zero retained batches. Only after authorization, repeat the same command
with `--confirm TOKEN`, keeping `--before-first-send`. Confirmation records
the disabled epoch and fingerprint even while sharing is paused. Save the
new checkpoint and backup. Repeating the same confirmation is safe.

If a send registers the stream first, stop and review the recorded grant
using the standard procedure. Never automatically retry an unknown stream
with this option. This decision covers one stream on this publisher.
Check every other prepared grant separately, including issue plans.
A newer authorized epoch can still resume publication.

### Inspect received issues

With DAILIES_DB still set to the receiving vault, read the latest stored
progress for one publisher, project and stream. This works offline. It leaves
the folder, grant, local tasks and receive position untouched.

```sh
dailies team-progress --grant grant.yaml --recipient-key reader.key
dailies team-progress --grant grant.yaml --recipient-key reader.key --json
```

**Read the batch position first.** If batches 1 and 3 arrived, only batch 1
counts. Request batch 2 and scan the folder again. A verified batch beyond
the receive window keeps the gap visible even after the file moves. You
must supply that batch again when the receiver catches up. A conflict at
batch 2 also limits totals to batch 1. Resolve the disagreement before
relying on those figures. A contiguous prefix can still be out of date.
Check the last folder receipt for skipped files or an offline folder.

**Read the totals once.** For each observed key the highest publisher
sequence wins, even if an older observation arrived later. If P-1 goes
from 2/4 to 3/4 and P-2 has no tasks, you see two issues, one unplanned
and one known task left. This cannot tell you whether the work shipped.
Issues absent from later batches retain their last observation. Other
publishers may report the same work. Keep their totals separate.

JSON uses `dailies.team-progress.v1`. Each page repeats the full counts
and lists up to 50 issues by descending source sequence. Each row includes
the issue key, sequence, observed time and task counts. Pass `next_after`
unchanged to `--after` with the same grant and recipient until it is null.
If the snapshot changes, discard previous pages and start again.

**Upgrading an existing receiver?** If asked to reconcile, verify the
current grant and preserve any required records first. Run the file-free
`team-receive` command above to build or repair the local index. A higher
epoch replaces the previous stream. Inspection alone never adopts it.
Expired, disabled, retired and mismatched grants withhold issue data.
Keep these results private. The web dashboard uses separate snapshots.

### Compare a team dependency

**Can I resume WEB-1?** Suppose your local issue requires a contract review
on `demo/api#42`. Sam reports progress as `API-7`. Three of three tasks may
be finished while the contract still needs review.

1. In the receiving vault, run `dailies depends WEB-1`. Find the exact
   condition and reference you already recorded. A qualified Jira URL,
   a GitHub issue reference or an explicit `dailies:` ID works.
2. Confirm with Sam which publisher issue belongs to that reference.
   Check the grant fingerprint separately and use the expected stream
   ID from your approved setup. The encrypted counts omit tracker links.
   A similar issue key cannot establish a match.
3. Substitute your actual stream ID and publisher key below. The comparison
   can find an issue beyond the first page without paging through the stream.

```sh
dailies team-progress --grant grant.yaml --recipient-key reader.key \
  --dependency WEB-1 'demo/api#42' bbbbbbbb-1111-2222-3333-444444444444 API-7
```

```text
WEB-1 requires https://github.com/demo/api/issues/42 · Confirm contract
Selected by you · Portal · API-7 · bbbbbbbb-1111-2222-3333-444444444444
Reported · 3/3 tasks · Updated 2026-05-28T20:26:40+00:00
Delivery unknown · Review the condition separately
```

The selection lasts for this query. It never edits a dependency, starts a
timer, approves delivery or shares the condition. Keep the output private.
The dashboard still uses its own team snapshots. Never copy a recipient
key into a browser or an issue.

Add `--json` for `dailies.team-dependency.v1`. The `association` field says
`operator` because you selected the pair. The grant digest, publisher source,
stream, epoch and cursor identify the local evidence. `observation.at` is
the publisher's issue update time in Unix seconds, not the time you received
the batch. A publisher may have newer work.

| Status | How to read it |
| --- | --- |
| `reported` | Review the condition separately even at 100% task completion. |
| `missing` | No issue with that exact key has been observed. Check with the publisher. |
| `unplanned` | The selected issue has no planned tasks. No percentage is known. |
| `stale` or `future` | The update is over 24 hours old or ahead of this clock. Confirm the time and ask for current evidence. |
| `gap` or `conflict` | Counts are withheld. Review the indicated batch before relying on this stream. |
| `suspended` or `retired` | No evidence is shown. Check the current grant and publisher with your team. |

The comparison looks up the latest recorded requirement and publisher
observation directly. On an older receiver, follow the reconciliation
instructions above once to build the lookup indexes with the approved grant.
The first run can take longer on a large history. Reading never creates indexes.

A wrong stream, wrong recipient or unrecorded reference stops the command.
Use `--after` only when listing progress. Never add two publishers' counts
for the same upstream issue.

### Reuse a confirmed match

**What changed since yesterday?** If Sam confirmed that `API-7` tracks
`demo/api#42`, you can keep that selection in your receiving vault. Each
lookup reads Sam's latest received observation. You can work offline.

**Save once.** Check the approved grant and run the
[one-time comparison](#compare-a-team-dependency) first. Confirm the local
condition, stream and publisher issue with your teammate. Replace the
example stream ID with the one you verified.

```sh
dailies team-dependency save WEB-1 'demo/api#42' bbbbbbbb-1111-2222-3333-444444444444 API-7 \
  --grant grant.yaml --recipient-key reader.key
```

**Check again.** After receiving the next batch, reuse the same grant and
recipient key. You only need the local issue and its qualified reference.

```sh
dailies team-dependency show WEB-1 'demo/api#42' \
  --grant grant.yaml --recipient-key reader.key
```

If Sam moves from one task complete to three, the next check can show
`3/3 tasks`. Your contract review is still open. No command here changes
your plan, task counts, timers or acceptance decision.

If the local dependency list changes, even if you add the same requirement
back, `show` returns `review` with only the old stream and issue key. Use
those identifiers to forget the match or independently confirm it again
before saving. No counts or private condition appear during review.

**Correct a selection.** A different issue cannot silently replace an
existing match. Specify the exact old pair to forget it, then save the
correct pair after verifying it. Forgetting keeps all received progress.

```sh
dailies team-dependency forget WEB-1 'demo/api#42' bbbbbbbb-1111-2222-3333-444444444444 API-7 \
  --grant grant.yaml --recipient-key reader.key
```

| What changed | What to do |
| --- | --- |
| No match yet | Verify the reference and exact grant. Receive the publisher issue before saving. |
| The local dependency list changed | Check the full list again, even if the same reference was removed and added back. Save again to confirm. |
| Missing or conflicting batch | Resolve the batch first. The saved choice cannot bypass a gap or dispute. |
| Stale or future update | Confirm the publisher's time and latest work. A match cannot prove freshness. |
| Membership replaced or backup restored | Verify the current grant and confirm a new selection. Old selections are cleared. |
| Publisher retired or access suspended | Stop relying on the stream. Use the approved recovery process. |

Append `--json` for `dailies.team-match.v1`. A successful comparison
includes `association: saved` and the operation. Read `status` first.
A restricted response may omit the observation. A successful removal
returns `forgotten`.

**Privacy.** The vault stores the selected publisher issue key and digests
for the grant, local reference and revision. It never copies counts or
key paths into the match. Matches stay local and are not shared with
publishers. An encrypted backup can contain earlier selections. Restoring
through Dailies discards them. Forgetting a match does not erase old
backups. Treat command history and output as private. The read-only
`show` command neither polls the folder nor opens a network connection.

### Group shared dependencies

**What is holding up these issues?** Sam reports two of ten tasks complete
on P-9. Both WEB-1 and WEB-2 need that work. In your protected receiving
vault, use [save](#reuse-a-confirmed-match) for each confirmed match.
Then check both issues with one command.

```sh
dailies team-dependency overview WEB-1 WEB-2 \
  --grant grant.yaml --recipient-key reader.key
```

If both matches are current and P-9 was reported in the last 24 hours,
you might see the following summary.

```text
Portal · Local issues 2 · Requirements 2
Upstream issues with fresh counts · 1 of 1
Fresh reports · 2/10 tasks complete · 8 left
Delivery unknown · Review each condition separately
```

Read each condition under P-9. For example, the checkout team might
require a contract review while support needs a successful retry.
Even a report of 10/10 cannot establish that either condition is met.

- **Scope.** Choose 1–50 distinct local issue keys in one vault. Duplicate
  inputs count once. Each issue can have up to 24 dependencies. Only
  current requirements on these issues are checked. A removed reference
  is absent. Use `show` with the old reference to review its saved key.
- **What counts.** Each distinct publisher key on this stream contributes
  once, even across multiple references. Only `reported` groups contribute
  task counts. Stale, future, missing and unplanned reports contribute
  nothing. If there are no fresh counts, no percentage can be inferred.
- **Disagreement.** If selected requirements map the same reference to
  different publisher keys, both keys are disputed. Check the mappings
  with the publisher, forget the incorrect pairing and save the correction.
  The check does not search issues outside your selection or other streams.
- **What remains separate.** Local dependencies, unmatched references,
  changed selections and issues without dependencies stay visible.
  Check `depends LOCAL` for local graph and cycle information. This
  stream does not carry the publisher's dependency graph.
- **Missing evidence.** A gap or conflict withholds the whole overview.
  Check the indicated batch with the publisher. A suspended or retired
  publisher supplies no totals. An unknown local key or missing
  issue plan stops the entire request.

For automation, add `--json` and check for `dailies.team-overview.v1`.
A top-level `current` means the receiver has a contiguous stream. Check
`groups[].status`, `separate` and `empty` before interpreting `counts`.
`counts.selected` counts distinct local issues. `counts.fresh` counts
contributing upstream issues. The fields
`done`, `total` and `left` describe just their reported tasks. Keep
this output private because it includes local conditions and references.
The command does not write records, refresh a folder or send any data.

### Compare multiple publishers

Two teammates can call the same work P-9 and SUP-1. When both report
two of ten tasks complete, how much is left? **Eight tasks**, as long
as you have confirmed that both reports describe the same work and
both counts are current.

1. In one receiving vault, receive each publisher's batches. Use
   separate grants for the same exchange and recipient. Independently
   verify the source, project, signing identity and stream with each team.
2. [Save each confirmed match](#reuse-a-confirmed-match) with its own
   grant. For example, match the same WEB-1 requirement on
   `demo/api#42` to P-9 under the portal grant and SUP-1 under support.
3. Choose the local issues and repeat `--grant` for each selected stream.

```sh
dailies team-dependency combined WEB-1 \
  --grant portal.yaml --grant support.yaml --recipient-key reader.key
```

With both reports received and fresh, the summary begins like this.

```text
pilot · Streams 2 · Local issues 1 · Requirements 1
Fresh upstream groups · 1 of 1
Fresh reports · 2/10 tasks complete · 8 left
Delivery unknown · Review each condition separately
```

**What counts together?** A confirmed qualified reference can connect
different publisher issues. Multiple references to one source, project
and issue key connect too. Follow those links within the selected set
and count each resulting group once. Identical short labels from unrelated
sources never establish a match. Only confirmed selections participate.
An enrolled stream with no matching selections supplies no observations.

| What you see | What to do |
| --- | --- |
| Reported | Compare the individual reports and review the private requirements. Even 10/10 cannot establish delivery. |
| Disputed counts | Check with both publishers. The newest report never wins by timestamp. |
| Disputed identity | Check for different signing keys on one source or multiple issues from that source in a group. Verify the grants and saved matches. |
| Review | Reconfirm changed selections. A current report stays visible alongside an obsolete choice, but that group cannot contribute until reviewed. |
| Stale, future, unplanned or missing | Request fresh evidence, check the publisher clock or confirm the plan. Each of these excludes the group from totals. |
| Gap, conflict, suspended or retired | The entire comparison is withheld. Resolve the indicated stream before reading totals again. |

Choose 1–50 distinct local issues and 2–16 distinct streams. Duplicate
local keys count once. Duplicate streams or different exchanges fail.
Each read uses a single local database snapshot. No command here
refreshes a folder, changes a match or sends a message.

**For a quick check**, add `--summary`. With a current comparison this
omits names, identifiers, conditions and individual reports. Use
`--summary --json` for assistant updates. Read `group_status`,
`separate_status`, `pending_reviews` and `empty` alongside `counts`.
A stream refusal still identifies the affected stream for troubleshooting.
Omit `--summary` to inspect details locally.

For automation, add `--json` and verify `dailies.team-combined.v1`.
A top-level `current` describes the received batch sequences.
Inspect `streams` for grant digests, epochs and cursors. Use
`groups[].reports` to trace the observations behind each decision.
Only `reported` groups contribute to `counts.done`, `counts.total`
and `counts.left`. Look at `separate` and `empty` for other work.
Totals cover only the confirmed portion of your selection. Keep
the output local because it includes private conditions and references.

### Check a saved dashboard

**Which dependencies still matter for this release?** Save your watchlist
once in the receiving vault. You can check it against one team or compare
several teams without copying issue keys from the first page.

1. Use the same receiving vault as your [confirmed matches](#reuse-a-confirmed-match).
   Save a [personal dashboard](web.md) named `launch`. For example, use this
   local file named `launch.yaml`.

    ```yaml
    version: 1
    title: Launch
    scope:
      issues: [WEB-1, WEB-2]
    order: priority
    widgets: [progress, issues]
    ```

2. Save once, then repeat either check whenever new reports arrive.

    ```sh
    dailies views launch --save launch.yaml --base 0
    dailies team-dependency overview --dashboard launch \
      --grant portal.yaml --recipient-key reader.key
    dailies team-dependency combined --dashboard launch \
      --grant portal.yaml --grant support.yaml --recipient-key reader.key --summary
    ```

3. Check the revision and coverage. If WEB-1 has a confirmed dependency
   with 2 of 10 tasks complete and WEB-2 has no dependencies, **8 upstream
   tasks remain**. That tells you nothing about WEB-2's own remaining tasks.
   Omit `--summary` for the local keys, conditions and publisher evidence.

| What you choose | What Dailies reads |
| --- | --- |
| `--dashboard launch` | The pinned revision, otherwise the latest layout |
| `--dashboard launch --revision 2` | Revision 2 for this read only. Your pin stays put. |
| `--user Riley` with a dashboard | Riley's local layout. Otherwise Dailies uses `DAILIES_USER` or the OS username. This selects a profile and grants no access. |
| `projects: [App]` in the layout | All current issues in App, including issues added after pinning |

A revision fixes the selection rules. Reports and project membership
stay live. Choose up to 25 explicit issue keys in a dashboard or use
projects covering up to 50 issues. Missing projects, unknown issues and
oversized selections stop the comparison. If project membership disagrees
with the original plans, verify the vault summaries before retrying. Correct the scope or use a
smaller dashboard. Avoid mixing a dashboard and positional issue keys.

For scripts, add `--json`. A successful detailed result includes
`dashboard.id` and `dashboard.revision`. A current combined summary
retains only the revision and aggregate results. Always check the
top-level status before reading totals. The dashboard never stores
grants or recipient keys. Supply them separately for each check.

### Rank dependency impact

Which dependency is worth checking first? Use the same issue keys or
[saved dashboard](#check-a-saved-dashboard) as your normal comparison.

```sh
dailies team-dependency overview --dashboard launch --impact \
  --grant portal.yaml --recipient-key reader.key
dailies team-dependency combined --dashboard launch --impact \
  --grant portal.yaml --grant support.yaml --recipient-key reader.key
```

Suppose WEB-1 needs a contract change from another team. WEB-2 needs
`local:WEB-1`. Both publishers report the same confirmed contract change.
The group affects **two issues**, WEB-1 directly and WEB-2 indirectly.
It contributes one task count. Review the report status and each acceptance
condition before saying either issue is blocked.

- Counts follow saved requirements regardless of local task state. Only
  explicit `local:` links within the selection extend a path. You cannot
  see a publisher's internal dependency paths or rule out remote cycles.
- A group number points to its position in this response, starting at 1.
  Check its evidence before acting. Stale and disputed groups stay
  visible with their status and contribute no task totals. Unmatched links,
  unconfirmed changes and outside local references are excluded from the ranking.
- With `--json`, read `impact.ranking`, `impact.cycles` and `impact.excluded`
  after checking the top-level status. Each row includes the affected keys
  and the subset that depends directly on that prerequisite. A stream
  failure withholds the ranking. The combined `--summary` option gives
  only counts in `impact`, including the largest reach across the selection.

For local task planning, use [Briefing or rollup](web.md#watch-a-group-of-issues).
That view covers unfinished task paths rather than all saved requirements.

### Receive a folder in one pass

Use the receiving vault and the same local grant and key as above. Choose
the local sync directory for this stream. For a dedicated folder run

```sh
dailies team-receive --grant grant.yaml --recipient-key reader.key --folder ./exchange --json
```

The command examines top-level `progress-*.json` files once, verifies their
contents and orders them by authenticated position. Other names and nested
files stay outside the scan. Repeating a scan is safe.

### Recover after a grant change

If the receiver reports a changed grant, stop and confirm the current file
and epoch with your team. Check the selected receiving vault before retrying.
Do not put an older grant back to recover a previous view.

The receiver reads the local grant again at the end of each transaction.

- **Membership check.** If the grant differs at this check, the receiver
  rolls back the proposed membership change and retains the prior records.
- **Delivery check.** If it differs here, the receiver rolls back the incoming
  batches and their progress. An already confirmed membership change remains
  in force, even if the resulting view is empty.

These checks compare the file at specific moments. They cannot lock an
external file through a database commit. Distribute decisions through your
approved channel. An offline publisher can still queue work until it learns
about the change. Once the receiver records a higher disabled epoch, neither
fresh work nor a replay from the old grant advances that receiver.

### Read the scan result

If a sync client delivers position 2 before position 1 finishes downloading,
the receiver skips the incomplete file and keeps the plan unavailable. Let
the download finish and scan again. Both positions can then advance together.
A third file containing a copy of position 1 adds to Verified without moving
the cursor again.

Dailies reads and counts every file toward the scan limits. Within one scan
it verifies identical encrypted bytes once, even across selected folders.
Each new scan starts fresh. A different file at the same position still
undergoes verification and can raise a dispute.

| Receipt field | How to use it |
| --- | --- |
| Verified | Authenticated files for this grant, including replays. |
| Advanced | Positions gained since the previous contiguous cursor. |
| Missing | First position after the accepted prefix during a gap. Check rescan guidance first. |
| Withheld | Positions stored beyond the visible cursor. |
| Deferred | Files beyond the 64-position receive window. Keep them available for the next scan. |
| Skipped | Unreadable, invalid or out-of-scope files. Check local availability and the selected grant. |
| Dispute | Earliest conflicting position. Resolve it with the publisher before relying on later progress. |

**Coming back online.** Suppose your shared folder has batches 2, 5 and 7.
The folder receipt and `team-progress` show **1, 3–4, 6** as missing.
After batch 1 arrives and you scan again, the receiver accepts through 2
and shows **3–4, 6**. Later batches stay out of the totals until the gaps close.

In JSON, `missing_ranges` contains inclusive pairs such as `[[3,4],[6,6]]`.
These cover holes through the last stored batch in the 64-position window.
If `rescan_first` is true, finish downloading, verify folder access and the
selected grant, then repeat the same folder scan. A deferred batch can give
an empty range list even while the status is **gap**. Stored progress
remembers only the furthest deferred position, so while that position is
ahead of the accepted prefix and a gap remains, it cannot rule out an earlier
deferred file. It also cannot see files skipped on a past scan.
Use the latest folder receipt before contacting the publisher.

After syncing, ask the publisher to check the outbox for each remaining
position and confirm membership before approving individual replays with
`team-send --replay N` under the same grant and epoch. Scan again to verify.
A conflict takes precedence over gaps. Stop and resolve the dispute first.

**Review** means the verified sequence is contiguous but some candidate files
were skipped. Gaps and conflicts take precedence. An empty scan gives the
stored view. A folder scan allows up to 8,192 entries and a 64 MiB read budget,
charging an unreadable candidate the full 256 KiB allowance. For larger folders,
select a smaller directory or use individual files.

Each stream epoch supports 4,096 batches of up to 256 KiB each and a receive
window of 64 positions. Plan a fresh epoch before reaching that limit.
The current pilot relies on local grant distribution, explicit file or folder selection
and explicit replay. Offline devices learn changes when their local grant is
updated. Restoring a database requires obtaining the latest grant separately.
Device enrollment, automatic acknowledgements, verified compaction, independent
protocol review and cross-platform qualification remain open.

### Receive from multiple folders

If two sync services carry the same publisher's updates, select both local
folders in one scan. Use the same receiver grant and recipient key.

```bash
dailies team-receive --grant grant.yaml --recipient-key reader.key --folder ./east --folder ./west --json
```

Choose up to eight distinct folders. Keep the receiving workspace, grant and
key outside all of them. The entry and byte limits above apply to the combined
scan. Each folder contributes only its immediate batch files. Nothing is written
to either folder. Dailies does not contact a sync provider.

For example, if east contains revisions 1 and 2 and west contains another
copy of 2, a new receiver reports three verified files and advances twice.
Different authenticated contents for revision 2 stop the accepted history at 1.
The filenames can be identical across folders.

Add `--follow` to monitor the set. If any selected folder is missing, the
watch reports **offline** and retries the whole set. A one-time scan fails.
No new batches from that partial scan are applied. Local membership and
retirement decisions still apply. A folder present on disk does not establish
that its sync service is online.

### Wait for a specific handoff

Suppose Manila is ready to pick up batch 3, but only batch 1 has reached
the synced folder. A normal scan can say **current** because nothing
locally observed proves batch 2 or 3 exists. Use an independently verified
publisher position to wait for a particular handoff.

1. The sender runs `dailies team-compare publisher --grant grant.yaml` after
   publishing. Send the complete `dc1-p-` comparison code over an approved
   private channel. A code grants no permissions.
2. On the receiving device, verify the grant and publisher separately.
   Select the protected receiving vault and keep the grant and recipient
   key outside all shared folders. Only proceed with approval to import
   from those folders. For read-only checks use `team-compare receiver`.
3. Set `PUBLISHER_CODE` from the private channel. Treat arguments as
   visible to local process inspection. Keep codes out of logs and tickets.
   Use a dedicated folder per stream. Repeat `--folder` for additional
   approved copies of that stream, up to eight.

```sh
dailies team-receive --grant grant.yaml --recipient-key reader.key \
  --folder ./exchange --until "${PUBLISHER_CODE:?Verify the publisher position}" \
  --interval 5 --timeout 120 --json
```

**Only exit 0 and `matched` permit the next step.** The wait compares the
local position and history in the receiving transaction. For a plan,
[check the position again at pickup](#check-for-an-update-still-on-the-other-computer)
with `--expect-stream` and the independently saved plan pin. Another receipt
may have arrived since the command returned.

| Result | What to do |
| --- | --- |
| `matched` | A clean scan matched the exact position and history within budget. Check the plan before acting. |
| `timeout` | Check `last_status`. For offline or partial delivery, check sync, repair skipped files or request replay. A `late-match` finished outside the budget. Verify again. |
| `ahead` | More work arrived. Confirm a fresh position with the publisher. |
| `different` or `conflict` | Preserve both copies. Resolve the disagreement before continuing. |
| `retired` or `suspended` | Stop and review membership. A comparison code cannot reactivate access. |

The default wait is 120 seconds, polling every 10 seconds. Both accept
1–3,600 seconds. Use a poll interval shorter than your timeout if you need
a retry. A scan already running may finish after the deadline. Valid
receipts persist even when the wait fails. Changed authority or invalid
input stops the command with an error. Never retry with a weaker check.

The command returns one `dailies.team-wait.v1` result for a completed wait.
`position` is the requested batch. `elapsed_ms` includes scanning and waiting.
`delivery` remains `unknown`. No acknowledgement is sent and no cloud API
is contacted. File, pipe and continuous follow modes are separate.

### Follow a progress folder

Run this in the receiving terminal with the same protected workspace and local
grant as the one-pass example. Keep your vault, grant and key outside the exchange.

```bash
dailies team-receive --grant grant.yaml --recipient-key reader.key --folder ./exchange --follow --interval 10 --json
```

The first line is a receipt. Each subsequent JSON line reports a change.
Omit `--json` for readable output. Press **Ctrl+C** to stop. A missing folder
reports **offline** once. Restore the folder at the same path to resume.
A late batch can close a gap without restarting the command. Every poll also
checks the local retirement decision, even when the folder is offline or
unchanged. A retired signer ends the watch. If retirement occurs during a
scan, the receiver checks again before saving observations. It cannot undo
an earlier committed delivery or stop a sender on another device.

If another command receives batches into the same vault and stream,
both `--follow` and `--until` notice the change on the next poll. For
example, a second scan can bring in batch 3 while the folder you are
watching still contains only batch 1. Dailies checks the original folders
again. The cursor can reach 3 with zero positions advanced by this scan.
A match confirms the local stream. It does not identify which folder
delivered a batch. An offline folder or incomplete file still prevents
a successful wait. A conflict still stops pickup.

Dailies checks file metadata every 10 seconds by default (1–3,600 allowed).
It verifies the whole folder on changes and at the first poll after five
minutes. Unchanged receipts stay quiet. A conflict or suspension ends the
watch. If the local grant changes, review it and restart explicitly. To record
a revocation, run the receiver once with the new grant without a folder.
Expiry is checked even while offline. This foreground command neither starts
a service nor sends a reply. Treat receipt output as private project data.
