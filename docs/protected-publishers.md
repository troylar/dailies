# Publishing from a protected workspace

**Proposed design · [#329](https://github.com/troylar/dailies/issues/329) · Awaiting review**

Can the next shift see that two of three tasks are done while the sender keeps
its local issue encrypted at rest? **Today, no.** A protected workspace can
[receive encrypted progress](team-dashboard.md) and keep a queue recovered
from an ordinary database. It cannot prepare a sending grant or publish.
Keep private work in the vault. Do not export it to an ordinary database to
get around that restriction.

This proposal would allow a named device to share selected counts. It adds
no commands, network access, trust settings or permissions today.

## One issue across two shifts

Sam selects Checkout issue APP-1 on laptop A. The approved scope permits
counts for APP-1 to one verified Manila receiver. The selection shows
**2 of 3 tasks done**. The receiver may have its own APP-1.

| Decision | Expected result under this proposal |
| --- | --- |
| Sam reviews what leaves | Show the project, issue key, counts, revision, update time, recipient fingerprint, expiration and destination before confirmation. Treat identifiers and times as sensitive. |
| Sam confirms exactly that revision | Recheck the scope and revision. Queue one encrypted batch. A change since preview requires another review. |
| A second shift receives it twice | Count the source once. The receiver's local APP-1 stays separate. A gap or conflict prevents a claim of current progress. |
| A laptop is lost after publication | Hold new sends and replays. Inspect the last independently confirmed position before assigning a replacement. Already delivered data may still be readable. |

The first version would permit only the existing count fields
`project`, `key`, `done`, `total`, `seq` and `at` inside a signed,
encrypted stream. Reject unknown fields and selections outside the approved
list as a whole. Never include titles, notes, plans, attachments, paths,
agent details or other projects. Show what the transport can reveal,
including envelope size, timing and routing metadata. Use opaque filenames.

## Who can authorize a sender?

1. **Team administrator** establishes the team's verification key through
   an independently verified channel. Pin it outside the sync folder and
   restorable database. A changed root requires a new trust ceremony.
2. **Delegated project approver** signs a limited authorization after
   verifying device possession and the recipient fingerprint. Bind the team,
   project, allowed issue IDs, counts schema, workspace ID, sender key,
   recipient key, stream, approved folder route, authority revision and
   validity interval. Delegation may only narrow the parent scope. Require
   separate administration and approval for replacement.
3. **Local operator** checks the scope, selects a private local folder
   mapping for the route and confirms the exact preview. A synced file
   cannot provide a destination path or enable an assistant, hook or script.
4. **Receiver** verifies the pinned authority, sender, recipient, scope and
   current stream generation independently before accepting a batch.
   Its own issue ownership and permissions remain unchanged.

Teams may rename roles, require more reviewers, shorten validity or disable
the route. A self-reported user, repository role, editable YAML, shared file
or local assistant cannot grant permission. If trust, role or policy
versions disagree, keep working privately and show who must review.

## Separate data recovery from permission to send

Keep the vault key, backup key and device signing authority independent.
Use a supported device-bound signing provider with proof of possession and
a non-restorable device binding. Require independent review of the provider
and signing format before enabling a platform. A working SQLCipher keyring
alone does not demonstrate device binding.

Keep the current general publication refusal in `sharing.permit`. A future
counts-only operation needs a separate authorization check at queue time
and immediately before output, including retries. Do not enable general
sharing, reports, exports, hooks, pipes, plan publication or remote access.
An existing vault starts receive-only. Restored and converted copies always
start receive-only, even on the original host.

| Interruption or change | Required behavior |
| --- | --- |
| Local pause, suspension, expiration, missing keys or invalid authority | Stop the worker. Reject queue and replay. Keep local data and ciphertext. A pause followed by resume still invalidates the old worker. |
| Offline or uncertain authority freshness | Allow private edits. Default to no release of ciphertext without a fresh, independently verified authorization for this operation. Do not automatically flush after reconnect. |
| Two workers select the same revision | Serialize the final checks and queue transition. Bind a single-use authorization to the reviewed digest and expected predecessor. Persist exactly one position or refuse. |
| Crash before queue commit | No published file. Reopen and require a fresh preview if work changed. |
| Crash after commit or during transfer | Reconcile the stored position and digest. Never reuse a position for different bytes. After fresh approval, retry only the original ciphertext into a new or identical destination. Never overwrite a disagreeing file. |
| Destination changes during transfer | Revalidate the approved directory using platform-safe handles. Refuse links, redirects and ambiguous paths. Stage privately outside sync, then expose a complete file atomically without replacement. Unsupported filesystems stay disabled. |

A disconnected peer cannot discover every new revocation. A file-only
deployment can deliver previously approved batches late. It cannot promise
instant revocation or exclusive offline signing by two disconnected devices.
For the first pilot require an independent authority that serializes
one-use send decisions and records a durable high-water mark outside the
workspace. The operator can carry a signed request and response through
approved files. No direct connection between developers is required.
Bind the response to a challenge, short deadline, stream generation and
batch digest. An authorization already issued may remain usable through
its deadline. Refuse if time, freshness or non-reuse cannot be established.
No unattended offline publishing is proposed.

## Lost device and replacement

Suppose the last verified position is 17. A backup ends at 15, and two
folders contain different candidates for 18.

1. **Contain.** Remove the lost device's folder access. Freeze issuance,
   revoke the old generation and notify receivers through a separately
   trusted route. Wait for outstanding approvals to expire or be accounted
   for. Quarantine receivers that cannot verify the cutoff.
2. **Recover private work.** Follow [offline conversion](recovery.md#offline-conversion)
   and [backup verification](recovery.md#confirm-a-protected-backup).
   Preserve the original and both publisher tables, grant epochs and queued
   ciphertext byte for byte, as required by
   [#232](https://github.com/troylar/dailies/issues/232). Reject missing
   table pairs and incompatible schemas. Never copy the old signing key.
3. **Reconcile.** Compare signed history, grant decisions, holds and the
   independent checkpoint. Restore missing verified history through 17
   before considering either 18. Preserve competing copies for review.
   Neither timestamps nor majority file counts decide. Missing proof
   keeps publication on hold. Require an explicit recorded resolution.
4. **Replace.** After reconciliation, issue a fresh device key and a
   successor generation anchored to the approved predecessor. Commit
   the change once at the independent authority. Competing claims must
   fail. Receivers persist the cutoff outside restorable workspace state
   and reject revoked generations even after rollback. Unsupported or
   outdated receivers must be excluded before cutover.
5. **Verify.** Send one new reviewed observation. Check one accepted
   successor at the receiver and refusal of the old sender, a replay
   and a second replacement. Keep private work recoverable on failure.

A fresh workspace cannot recover information that was never backed up
or independently retained. Report missing work explicitly.

## What must pass before enabling this

Use synthetic records. Compare the same reason, safe next action and
verified position in CLI text, JSON and web. Keep task progress distinct
from delivery. Show **Queued** until a verified receipt exists. Never
infer delivery from file appearance. Distinguish **Receive only**,
**Approval required**, **Paused** and **History conflict**. Give operators
a way to review the reason without exposing keys or file locations.

- Exercise ordinary receiving, converted and restored vaults. Each must
  refuse publishing without a grant, queue change or output file.
- Inspect decrypted test payloads for the exact six fields. Include a
  second project, private notes, title markers and wrong-recipient tests.
  Check logs, temporary files, backup content and interrupted writes.
- Race two sends, two replacement claims and a pause during transfer.
  Interrupt before and after each durable transition. Test stale policy,
  delayed revocation, expired approvals, clock rollback and provider loss.
- Rehearse the 15/17/18 case on native key services. Verify rollback of
  both sender and receiver, including stale authorization files. Test
  recovery without the original device and refusal without backup custody.
- Require independent architecture review, complete statement and branch
  coverage, passing PR checks and scale budgets. Test keyboard access,
  narrow screens and both themes. Compare failure states with the CLI.
- Qualify macOS and Linux separately. Keep Windows publication disabled
  until its native provider and filesystem behavior pass the same tests.
  Require an approved two-device pilot for each supported sync provider.
  A shared machine or public CI fixture cannot establish that result.

**Decisions still open.** Who operates and backs up the independent
authority? Which native signing providers meet the device requirement?
What approval lifetime and revocation delay will the team accept?
Who may resolve divergent history? Keep the feature disabled until those
decisions and the pilot evidence have been reviewed.
