# Build a hook

Looking for assistant callbacks? See [native hooks](assistants.md#native-hooks). This page covers sending Dailies events to other programs.

Use the JSON Lines feed to connect another program to Dailies without depending on its SQLite tables.

## Choose an integration

- Use `dailies show KEY --json`, `dailies activity KEY --json` or `dailies hierarchy KEY --json` for a local query. Pin the CLI version and check `dailies info --json` first.
- Use explicit CLI commands for changes. Check the exit status, preserve stderr and verify the result before retrying a write.
- Use the versioned event feed below for local automation. A hook inherits your environment. Only run a trusted program with the data it needs.

The web dashboard uses private loopback endpoints. Dailies 0.5 can save [personal reading positions](web.md#since-you-last-looked) outside the issue database. It can also save [your answer to a request](web.md#answer-a-request). Other task changes require `dailies web --edit`. Use CLI queries for unattended status checks. An assistant on the same computer can use [MCP](mcp.md). Dailies currently has no supported public network API. Keep the tracker local. For team use, [publish selected projects](team-dashboard.md). A skill guides the assistant's behavior. It cannot enforce access controls on a process with shell access.

Create a plan before running `dailies events --follow`. If the database is missing, the command exits with instructions so you can retry after initialization.

## Inspect a real event

Run these commands from the repository root using a fresh exercise database.

<!-- walkthrough -->
```sh
dailies plan API-12 "Address validation" --project Dispatch
dailies record API-12 example.build '{"build":42,"result":"passed"}'
dailies events --feature API-12 --kind record
```

The last command emits one JSON object per line. A record keeps a custom observation on the timeline. To change task or review state, use the corresponding CLI command with the required evidence.

| Field | How to use it |
| --- | --- |
| `schema` | Expect `dailies.event.v1` and tolerate additional fields |
| `id` | Deduplicate by this database-specific event ID |
| `seq` | Resume the source feed after this local sequence number |
| `project`, `feature`, `kind` | Select work and event types |
| `at` | Convert Unix seconds to the reader’s local time |
| `user`, `agent`, `session` | Attribute the change where available. Some fields can be null |
| `origin` | Optional update source in Dailies 0.5, such as a CLI or hook. Treat missing or null origins as unknown |
| `data` | Read the event-specific fields. For `record` look for `topic` and `payload` |

## Send only change metadata

For a dashboard that only needs to refresh when work changes, choose one approved project and use `--metadata-only`. The output is still sensitive. Issue keys, project names, timing and sequence gaps can reveal activity. The event ID can link observations from the same database. Run only a trusted local reader. The projection limits standard input and does not isolate a process from files or environment variables.

<!-- walkthrough -->
```sh
dailies events --metadata-only --project Dispatch --feature API-12 --kind record
dailies hook changes-only --metadata-only --project Dispatch -- python examples/changes.py
dailies receipt changes-only --json
```

The first command shows the record from the previous example without the build result. The second counts the plan and record together. Each `dailies.change.v1` line contains exactly `schema`, `id`, `seq`, `project`, `feature`, `kind` and `at` (Unix seconds). Use the event ID for deduplication within this subscription. Titles, notes, custom payloads, user, agent, origin and session are omitted. A record notification does not identify a withdrawal or count as acknowledgment of one.

The project is required. Use the same project, feature, kinds and format each time a named hook resumes. Changing any of them fails before delivery. A different subscription needs its own approval and starts from the beginning. Never change names to bypass a pause. Limits count scanned source events, including filtered rows. A named receipt exposes the scan position even if nothing matched.

Check `dailies hook --help` before upgrading a reader. Metadata subscriptions return `dailies.hook-receipt.v2` with `event_schema` set to `dailies.change.v1` and the same checkpoint fields as v1. Use an updated CLI to inspect these subscriptions. Older versions may mislabel the filters. Existing full subscriptions keep their v1 events and receipts. Never retry a failed metadata command by dropping the flag.

## Poll a local subscription

Use a subscription when a trusted local tool needs **new** change notifications and you want to control its scope and lifetime without having Dailies launch a command. A subscription starts after the current event. It cannot replay earlier work. Use a new, unique name and run creation and revocation outside a bound assistant session.

In the practice database above, watch new notes on one issue for an hour. Inspect the page before acknowledging it. This example verifies the note notification, then acknowledges that page.

<!-- walkthrough -->
```sh
dailies subscription create cart-watch --project Dispatch --feature API-12 --kind note --minutes 60
dailies note API-12 "Ready for review"
dailies subscription read cart-watch --json > page.json
receipt=$(python -c 'import json; p=json.load(open("page.json")); assert p["schema"]=="dailies.subscription.v1" and [e["kind"] for e in p["changes"]]==["note"]; print(p["receipt"])')
dailies subscription ack cart-watch "$receipt"
dailies subscription status cart-watch
dailies subscription revoke cart-watch
```

**Build a reader.** Use `--json` on every command. Check the envelope for `dailies.subscription.v1` and each change for `dailies.change.v1`. Create requires one project, 1–32 explicit `--kind` options and a lifetime of 1–1440 minutes. Without `--feature`, any issue in that exact project can match. Labels are limited to 128 characters. Names are case sensitive and cannot be reused within the same audience, including the default group.

1. Read a page. Up to 250 source events are scanned, including unrelated activity. `scanned_through` is the committed position. `through` is the proposed position.
2. If `receipt` is null, wait before polling again. Otherwise process `changes` and deduplicate by event ID. **An empty changes list with a receipt still needs acknowledgment** to pass filtered events.
3. Acknowledge only after saving your result. An interrupted read repeats the pending page, including its receipt. Repeating the last successful acknowledgment is safe. An older or incorrect receipt fails. If the pending projection changes, stop and review the source. There is no skip command.

**Manage subscriptions.** Run `dailies subscription list` for up to 50 names and continue with `--after NAME`. Check `publication_paused` separately from lifecycle status. A workspace publication pause blocks creation, reads and acknowledgments. You can still inspect or revoke during a pause. Resume does not revive a revoked subscription. Restoring with Dailies invalidates previous subscriptions even after releasing the restore hold. Review missed changes separately before creating a new one. The local clock determines expiry.

**Trust boundary.** These controls apply to this subscription interface only. Names and operator labels do not authenticate people. A trusted reader with shell or database access may have other ways to read data. A workspace pause cannot recall a page already read. Metadata reveals identifiers, timing and sequence gaps. Operator labels and cursor state are retained locally. Acknowledgments do not prove external processing or deletion. Protected workspaces disable this interface.

### Read current task counts

A dashboard can display progress immediately, even when no new event has
arrived. Only an operator creating a subscription for **one existing issue**
can enable `--counts`. This grants visibility into all current task counts,
including work before creation and changes outside the selected event kinds.
Review that extra visibility first. Existing subscriptions stay metadata-only.

<!-- walkthrough -->
```sh
dailies subscription create cart-counts --project Dispatch --feature API-12 --kind add --kind done --minutes 60 --counts
dailies subscription status cart-counts --json
dailies subscription counts cart-counts --json
dailies subscription revoke cart-counts
```

An empty plan returns the following result.

```json
{"schema":"dailies.subscription-counts.v1","done":0,"total":0,"delivery":"unknown"}
```

Show **No tasks** for a zero total. Count leaf tasks once. When all are
done, delivery still reads `unknown`. This view omits titles, notes, links,
identities, timestamps, issue keys and revisions. Each call reads current
counts, independently of pending pages. It never acknowledges a page.

Read once at startup, then refresh when processing changes. The event kinds
above are examples. Other actions can change scope, so also refresh periodically.
Serialize refreshes to avoid displaying an older response after a newer one.
Do not add counts from successive reads. A count is a snapshot, not a delta.

Check `counts: true` on the grant with an updated CLI. A missing field means
no confirmed permission. On failure, hide cached counts and check the grant,
publication hold and workspace summary. Never fall back to reading the full
issue. The subscription trust boundary above still applies.

### Separate subscription audiences

A local dashboard for operations and a planning report can each follow
different issues under the same subscription name. Choose a group when
approving the reader and pass the same `--audience` on **every** command.
Use 1–64 lowercase ASCII letters, digits, underscores or hyphens. Start with
a letter or digit. Choose a short public label without personal information.

Using the practice issue above, give operations its own count permission.

<!-- walkthrough -->
```sh
dailies subscription create dispatch --project Dispatch --feature API-12 --kind done --minutes 60 --counts --audience ops
dailies subscription list --audience ops --json
dailies subscription rollup dispatch --audience ops --json
dailies subscription list --audience planning --json
dailies subscription revoke dispatch --audience ops
```

Planning sees an empty list in a fresh exercise. A missing name in a rollup
stops the whole read. Keep each reader’s receipts, cached totals and page
cursors separate by database, audience and subscription name. The v1 JSON
shapes stay unchanged. Keep the requested group with each response.

**Omitting the flag selects the original unlabelled group.** Older clients
can only see that group. Never retry by dropping a label. Before downgrading,
revoke grouped subscriptions with the current CLI. List each group separately.
To change an audience, revoke the old grant and approve a fresh one.

This helps a trusted operator avoid accidental mixing. Anyone who controls
the local CLI can choose another label. Keep the database and CLI private.
A label provides no identity check or permission to share data externally.

### Review and stop subscriptions

After a handoff, start with the local audience directory. It includes groups
with expired and revoked subscriptions. A label alone tells you nothing
about current access. Review the project, issue, event kinds, expiry and
count permission using `list` or `status`. Check unlabelled subscriptions separately.

<!-- walkthrough -->
```sh
dailies subscription audiences --json
dailies subscription list --audience ops --json
dailies subscription list --json
```

Expect `dailies.subscription-audiences.v1`. Each page has up to 50 labels
in `items`, in database key order. Pass the returned `next_after` unchanged
to `audiences --after LABEL` until it is null. Restart the review if groups
changed during paging. The directory omits project and issue details.

**Revocation is permanent.** Outside a bound assistant session, choose
1–50 distinct names from one labelled audience. Only the listed names
are affected. The original unlabelled group still uses single-name
`subscription revoke NAME`. These examples create two disposable grants
in the practice database and immediately stop them.

<!-- walkthrough -->
```sh
dailies subscription create progress --project Dispatch --feature API-12 --kind done --minutes 15 --audience practice
dailies subscription create changes --project Dispatch --feature API-12 --kind note --minutes 15 --audience practice
dailies subscription list --audience practice
dailies subscription revoke-many progress changes --audience practice --json
dailies subscription status progress --audience practice
```

Check `dailies.subscription-revocations.v1` for the selected `audience`,
`revoked` names and `already_revoked` names. Retry the exact selection after
a lost response. Previously revoked grants keep their original operator and
time. A missing name cancels the transaction. Check the audience and names
before trying again. Revocation clears pending pages, works during a sharing
pause and survives a downgrade to an audience-aware client. Copies already
read by another process remain outside the scope of revocation.

### Revoke reads and writes together

When a local tool stops working on an issue, first inspect its subscriptions
and writers. A single name can refer to both. **Only the grants you select
will stop.** A read-only preview lists the audience, operator, names, roles,
projects, affected issues and pending reads. A subscription without an issue
covers its project. An audience label cannot authenticate the caller.

In the disposable practice workspace, create a reader and a writer for the
same issue. The final command only previews the change.

<!-- walkthrough -->
```sh
dailies subscription create runner --audience drill --project Dispatch --feature API-12 --kind note --minutes 15
dailies writer create runner --audience drill --project Dispatch --feature API-12 --minutes 15
dailies subscription list --audience drill
dailies writer list --audience drill
dailies revoke-access --audience drill --subscription runner --writer runner
```

After checking both rows and getting approval, repeat that exact selection
with the displayed code in place of `CODE`.

```sh
dailies revoke-access --audience drill --subscription runner --writer runner --confirm CODE
```

- Repeat either role flag to select up to 50 distinct grants in total.
  Choose one labelled group. There is no wildcard or automatic discovery.
- The code checks the selected records, their status, the operator label
  and the workspace. It grants no authority. Any change to these inputs,
  including a new pending read, requires a fresh preview. An error during
  the transaction leaves every selected grant unchanged.
- On success the tool clears selected pending reads and keeps previous
  notes and receipts. Copies already delivered remain outside Dailies.
  Existing revocations retain their operator and timestamp. New grants
  under other names can still be created. Check the lists again.
- After a lost response, repeat the **preview**. With `--json`, expect
  `dailies.access-revocation.v1`. The `items` describe the state before
  applying the operation. Status is `review` with a confirmation code,
  `revoked` after applying, or `already-revoked` when nothing remains.
  A partial prior revocation leaves only outstanding changes for review.
- Use the ordinary local CLI outside a bound assistant session. Revocation
  works during a sharing pause. Protected vaults, unlabelled grants, remote
  enforcement and a web editor are outside this command. Revocation is
  permanent. Reauthorize with new names only after a separate decision.

### Combine approved issues

A dashboard following several issues can ask for one consistent total.
Use **1–25 named subscriptions from one workspace**, each approved for
counts. Only combine data for the same authorized audience. The local
operator is responsible for checking that audience. Names identify grants
and do not authenticate anyone.

In the practice database, give the dispatch issue one finished task and
the map issue two open tasks. The dispatch subscription appears twice in
the request below. Its work counts once.

<!-- walkthrough -->
```sh
dailies plan MAP-9 "Show the route" --project Maps
dailies add MAP-9 "Draw route"
dailies add MAP-9 "Verify directions" --test
dailies add API-12 "Validate address"
dailies done API-12 1
dailies subscription create address --project Dispatch --feature API-12 --kind done --minutes 60 --counts
dailies subscription create route --project Maps --feature MAP-9 --kind done --minutes 60 --counts
dailies subscription rollup address route address --json > counts.json
python -c 'import json; assert json.load(open("counts.json")) == dict(schema="dailies.subscription-rollup.v1", issues=2, without_tasks=0, done=1, total=3, left=2, delivery="unknown")'
dailies subscription breakdown address route address --json > rows.json
python -c 'import json; r=json.load(open("rows.json")); assert r["schema"]=="dailies.subscription-breakdown.v1" and r["items"]==[dict(positions=[1,3],done=1,total=1,left=0),dict(positions=[2],done=0,total=2,left=2)]'
dailies subscription revoke address
dailies subscription revoke route
```

The result is **1 of 3 tasks done, 2 left**. The rollup sums current leaf
tasks across distinct local issues. It never averages percentages or follows
dependencies. Two separate local issues that refer to the same external
ticket still count separately. The response contains no individual rows.

Check `without_tasks` before displaying progress. An issue with no current
tasks contributes to `issues`, but adds nothing to the denominator. Label a
zero total **No tasks**. Never infer delivery from the number of finished tasks.

Every supplied grant must be valid, even when two point to the same issue.
A missing permission or inconsistent summary stops the entire read. Hide
the previous total until the original selection is available again. Do not
silently omit a failed grant. Reads use one database snapshot, so changes
committed during a read appear on the next refresh. Expiry is checked again
before returning. This command never acknowledges a notification.

### Find remaining work

Use `dailies subscription breakdown address route address --json` before
revoking the example grants above. The two remaining tasks belong to the
second input, `route`. The first and third inputs point to the same issue.

| Input positions | Done | Total | Left |
| --- | ---: | ---: | ---: |
| 1, 3 | 1 | 1 | 0 |
| 2 | 0 | 2 | 2 |

The `dailies.subscription-breakdown.v1` response includes the rollup measures
and an `items` array in first-seen order. Each row has `positions` (one-based),
`done`, `total` and `left`. A row with zero tasks has no completion percentage.
Delivery remains unknown. Match positions only against the original request.
Keep that list private. The grouping itself reveals which grants overlap.

Use the same 1–25 approved count grants for one audience. Supply
`--audience LABEL` for a labelled group. If any grant fails, discard all stale
rows and totals. This read leaves pending pages untouched. Prefer the
aggregate rollup when the consumer only needs a total.

## Post a progress note

Give a **trusted local tool** permission through this interface to add plain notes to one issue for a limited time. For example, a build runner can report a test result after a lost response without adding it twice. This does not change task state, pass a gate or start a timer.

Use the practice database above. Review the project, issue and lifetime before creating a writer. Choose a fresh name for each grant. Save the request ID, input, revision and flags before sending. This example sends the same progress note twice and verifies a single receipt.

<!-- walkthrough -->
```sh
dailies writer create build --project Dispatch --feature API-12 --minutes 30
dailies writer status build --json > writer.json
revision=$(python -c 'import json; w=json.load(open("writer.json")); assert w["schema"]=="dailies.writer.v1" and w["status"]=="active" and not w["paused"]; print(w["revision"])')
printf '%s\n' 'Tests passed' | dailies writer note build --project Dispatch --feature API-12 --request run-1 --revision "$revision" --json > first.json
printf '%s\n' 'Tests passed' | dailies writer note build --project Dispatch --feature API-12 --request run-1 --revision "$revision" --json > retry.json
python -c 'import json; a=json.load(open("first.json")); assert a["note"] and a==json.load(open("retry.json"))'
dailies writer list
dailies writer revoke build
```

**What to send.** Use a single printable line on standard input, up to 2,000 characters, followed by EOF. Keep private material out of the note and identifiers. Use `--check-in` for routine updates that should leave the order of your lists alone. Ordinary writer names, the part after `check-in:` and request IDs accept 1–64 ASCII letters, digits, underscores or hyphens. A writer allows up to 120 new notes, at least five seconds apart, for 1–1440 minutes. Names cannot be reused within the same group. Use `writer list --after NAME` after each page of 50 when `more` is true.

### Separate writers by audience

Two trusted tools can both use the writer name `build` and request ID
`run-1`. Give each tool its own label, such as `desktop` or `release`.
Check `dailies writer create --help` for `--audience` before upgrading
a tool. Every operation must send the same label. Omitting it selects
the separate unlabelled group, which may have a writer with the same name.

Use the practice workspace and an issue you are allowed to update.
Run grant creation and revocation as the local operator.

<!-- walkthrough -->
```sh
dailies writer create build --audience desktop --project Dispatch --feature API-12 --minutes 30
dailies writer audiences --json
dailies writer list --audience desktop
dailies writer status build --audience desktop --json > desktop.json
revision=$(python -c 'import json; d=json.load(open("desktop.json")); assert (d["audience"],d["project"],d["feature"],d["status"],d["paused"])==("desktop","Dispatch","API-12","active",False); print(d["revision"])')
printf '%s\n' 'Desktop build passed' | dailies writer note build --audience desktop --project Dispatch --feature API-12 --request run-1 --revision "$revision" --json
dailies writer receipts build --audience desktop --request run-1 --json
dailies writer revoke build --audience desktop
```

Expect `audience` in labelled JSON responses and `writer/desktop/build`
on the issue timeline. Unlabelled responses keep their previous shape.
The directory returns `dailies.writer-audiences.v1`, including expired
and revoked groups. Continue with `--after LABEL` using `next_after`.
Choose one label of 1–64 lowercase letters, digits, underscores or
hyphens beginning with a letter or digit. Avoid personal identifiers.

Each grant has its own rate limit and allowance. All tools updating one
issue still share the same issue revision. Recheck status after a conflict.
Revoking one writer leaves other groups and read subscriptions unchanged.
Older clients cannot list labelled grants. Revoke them with a supporting
version before rolling back. Never remove a label to bypass a refusal.

These labels prevent accidental collisions among trusted local processes.
Anyone with direct workspace access can select a different group.
They provide no authentication, encryption or isolation between OS users.

### Keep scheduled check-ins out of recent work

Choose **`check-in:daily`** as the writer name when a scheduled tool records a review. The full name includes the prefix. Its notes stay on the issue timeline without moving work up in your lists or the daily summary. The issue revision still advances. Skip unchanged issues unless a check needs to be recorded.

<!-- walkthrough -->
```sh
dailies writer create check-in:daily --project Dispatch --feature API-12 --minutes 30
dailies writer status check-in:daily --json > daily.json
revision=$(python -c 'import json; w=json.load(open("daily.json")); assert w["check_in_only"] and w["status"]=="active" and not w["paused"]; print(w["revision"])')
printf '%s\n' 'Reviewed with no change' | dailies writer note check-in:daily --project Dispatch --feature API-12 --request review-1 --revision "$revision"
dailies writer receipts check-in:daily --request review-1
dailies writer revoke check-in:daily
```

Status and list expose `check_in_only` in JSON. The prefix makes this restriction permanent for that writer. With a restricted writer, adding or omitting `--check-in` has the same effect, including during retries. An ordinary writer can still report progress or choose `--check-in` per note. Earlier versions reject the restricted name when posting. Never strip the prefix or switch writers after an error.

### Retry and audit

**After a timeout.** Repeat the original command with the same input. A successful JSON receipt has schema `dailies.writer.v1`, writer `name`, `project`, `feature`, `request`, the original `previous` revision, resulting `revision`, `note` ID and Unix timestamp `at`. The revision is a workspace sequence number for the issue and can skip numbers. An identical retry returns the earlier receipt even if other notes arrived. A changed request, withdrawn note or stale new write fails. Inspect the issue before choosing a new request. Never bypass a refusal by changing names. Replays require an unexpired, unrevoked grant and no publication pause.

**Local boundaries.** The grant, operator labels and receipts remain in the local database. A note follows ordinary timeline, withdrawal and publication rules. Revocation stops future submissions through this interface and leaves prior notes intact. Restoring a backup invalidates its grants. Check the local clock and issue a new grant deliberately. Protected workspaces and bound assistant sessions cannot use writers. A writer name identifies a source but cannot authenticate a person. Anyone with shell or database access may have other ways to change work. Do not give an untrusted process access to your workspace.

### Did the note arrive?

If a runner loses its response, check the request ID before sending any text again. The practice writer above has already been revoked. Its local history remains available for review.

<!-- walkthrough -->
```sh
dailies writer receipts build --request run-1
dailies writer receipts build --request run-1 --json > audit.json
python -c 'import json; a=json.load(open("audit.json")); assert a["schema"]=="dailies.writer-receipts.v1" and a["status"]=="revoked" and a["items"]==[dict(json.load(open("first.json")),state="recorded")]'
```

| Result | What to do |
| --- | --- |
| `recorded` | Match the writer, project, feature and request. Keep the note ID. No resend is needed. |
| `withdrawn` | Respect the withdrawal. Do not recreate the note. |
| Empty `items` | No matching record exists in this local history. Check the workspace and restore history before deciding whether a retry is appropriate. |
| Error | Stop. Verify the name and review inconsistent data with the workspace owner. |

For a chronological review, omit `--request`. Each page contains up to 25 entries ordered by revision. Pass a non-null `next_after` as `--after REVISION` on the next call. Each call reads a fresh snapshot. Later notes can appear on later pages.

The response separates the writer's current `status` and workspace `paused` flag from each note's `state`. Each entry carries the original receipt fields including Unix seconds in `at`. No title or note body is returned. Names, request IDs, timestamps and revision gaps can still reveal activity. Treat this as private operator data. The command cross-checks local event identities and receipt metadata. It cannot prove the original text, remote delivery or who controlled the process.

## Test a named consumer

<!-- walkthrough -->
```sh
dailies hook build-log --feature API-12 --kind record -- python examples/summary.py
dailies hook build-log --feature API-12 --kind record -- python examples/summary.py
```

The first invocation prints an event ID, the feature key and `record`. The second prints nothing after the first batch is acknowledged. Add another observation and run the same command again to see only the new record.

### Write your own reader

Any executable that reads UTF-8 lines from standard input can consume this feed. Save this example as `builds.py`.

```python
import json
import sys

for line in sys.stdin:
    event = json.loads(line)
    if event["schema"] != "dailies.event.v1":
        raise SystemExit("Unsupported event schema")
    data = event["data"]
    if event["kind"] == "record" and data["topic"] == "example.build":
        print(event["id"], event["feature"], data["payload"]["result"])
```

Try `dailies events --feature API-12 | python builds.py`. To continue listening, use `dailies hook builds --feature API-12 --kind record --follow -- python builds.py`.

## Follow managed reviews

On an enrolled project, inspect the sequence of events for an issue. Substitute your own key or run this in the practice shell after [the rollback](policies.md#5-restore-revision-1-with-rollout-43).

```sh
dailies events --feature WEB-8 --kind plan --kind policy --kind review --kind stage
```

| Kind | Relevant fields inside `data` | Consumer behavior |
| --- | --- | --- |
| `plan` | `profile`, optionally `profile.managed` | Keep the original policy snapshot with the issue. |
| `policy` | `profile.digest`, `profile.managed.rollout`, `expires` and `hold` inside `managed` | Refresh the feature and invalidate cached active checks. A recovery or conflict can produce an event at the same rollout. |
| `review` | `ref`, `head`, `check`, `source`, `outcome`, `detail`, plus managed `rollout` and `digest` | Match evidence to its exact revision. Keep AI advice separate. |
| `stage` | `name`, optional `decision` with `assurance`, `revision`, `rollout`, `digest` and `prs` | A managed confirmation at or beyond review records the local decision. Earlier stages, waits and reopen events may have no decision. |

A rollout can create many feature events or none when there is no open work. For project history, read `dailies policy history PROJECT --json`. A policy may expire with no event. Check the live gate before relying on a cached result. Verify the schema and extract only the fields a recipient needs. Event payloads can contain evidence, notes and local context omitted from a [published report](reports.md).

## Plan for retries

- A named hook saves its cursor only after a successful batch. A timeout or nonzero exit leaves the batch available to retry. A consumer that writes elsewhere should deduplicate by event ID.
- Use one worker per hook name. Choose a new name when changing its filters. A new name reads from the beginning.
- `--limit` bounds source events scanned, so a filtered page can contain fewer matches. For your own cursor, read the unfiltered feed and persist the last processed `seq`. A command can emit multiple events.
- A hook inherits the local environment and receives the full selected event payload. Only invoke programs you trust. Filter out events your own consumer emits to avoid loops.

After [restoring a backup](recovery.md#restart-integrations-deliberately), compare the recovered cursor and event IDs with the downstream system before restarting the worker.

[All commands](commands.md) · [Troubleshooting](help.md)

### Blocked event pages

Dailies checks each selected page [for sensitive content](recovery.md#sensitive-content) before writing it to stdout or invoking the hook. A rejected page leaves the named consumer at its preceding checkpoint. Earlier pages may already have reached the recipient. Pause the consumer and review the source locally before resuming.

### Withdrawing a previously delivered note

A local withdrawal emits a `record` with topic `dailies.withdrawal.v1`. Its `data.payload.target` is the original event envelope ID and `data.payload.note` is the opaque note ID. Keep the source identity when storing events. Consumers that filter for `note` alone will miss the withdrawal. Subscribe to `record` too.

For an authorized source, restrict the corresponding note, reconcile derived displays and remember the withdrawal before replaying old deliveries. A topic string alone cannot prove authority. Resolve any divergent copy or retention hold with the records owner. Dailies does not verify removal from external consumers.

## Check withdrawal delivery

After [withdrawing a note](recovery.md#withdraw-a-note), run `dailies withdraw APP-42 --status ID` using its original note ID. Add `--json` for the same read-only report. This command neither sends events nor advances a checkpoint.

| Status | Meaning | Follow-up |
| --- | --- | --- |
| Pending | The hook could have received the body. Its checkpoint has not reached the withdrawal. | Check whether the receiver is offline or failed. Resume the existing subscription when authorized. |
| Filtered | The subscription excludes withdrawal records or a prior attempt falls outside the original issue scope. Even a current checkpoint can skip the withdrawal. | Contact the recipient through an authorized channel. Resolve the existing copy before starting a corrected subscription. |
| Unconfirmed | The checkpoint moved past this withdrawal without a recorded acceptance. Older versions tracked only the checkpoint. | Confirm directly with the recipient. Do not assume the withdrawal was sent. |
| Hook accepted | A matching hook exited successfully with this withdrawal in its input. The receipt and checkpoint were saved together. | Confirm the recipient handled the specific withdrawal and any downstream copies. |

The local tracker records an attempted note delivery before running a named hook, even if the process later times out. It retains the first attempt time, event position, hook name and whether the note was already a marker. No additional note body is stored. Hooks first sent only a withdrawal marker are omitted. An older checkpoint with no attempt record can indicate possible prior delivery. Older failures may be missing.

Use a distinct name per destination and one worker per name. Changing a command behind an existing name makes its history ambiguous. Pause publishers and wait for running processes to stop before incident handling. An in-flight delivery may already contain the body. A restored database can only report delivery history present in that backup.

An empty list cannot establish that all copies are gone. The report excludes unnamed streams, copied text, files, backups and any untracked distribution. The JSON field `removal_verified` stays false for all hook statuses.

## Incident review

[Pause publication](recovery.md#pause-publication) across this workspace before reviewing a disclosure. Check active deliveries and copies already sent. A restored tracker requires a separate publication review.

## Delivery receipts

Run `dailies receipt build-log --json` to read a named subscription's latest
checkpoint without invoking the program. The `dailies.hook-receipt.v1` response
contains the name, project, feature, kinds and `scanned_through`. A null
project or feature and an empty kinds list mean no filter on that dimension.
Readers should tolerate additional fields and reject unknown schema versions.

A cursor of 90 means the consumer has scanned through local sequence 90.
That includes events skipped by filters. A successful exit acknowledges the
selected page. It gives no evidence that a recipient kept, processed or
deleted a particular record. Event payloads still use `dailies.event.v1`.

For an authorized consumer that deduplicates on the full event ID, add
`--attempts 3` before the command separator in `dailies hook`. After a failed
exit or timeout the worker waits one second, then two seconds before the
third attempt. The default is one attempt per page. Five attempts is the
maximum, with delays of 1, 2, 4 and 8 seconds. The timeout applies per attempt.
A failed process might already have completed some work.

Before retrying, Dailies checks the publication hold, cursor and source page.
A change stops the retry. Inspect the current scope and incident status before
restarting. A pause cannot recall data already delivered or cancel a process
already running. Stop older workers separately.

## Pause one named hook

Use this when one outbound consumer needs review and the others should keep working. Check `dailies sharing --help` for `--hook` first. Stop older workers and upgrade them before relying on the pause. Older versions do not enforce it.

1. Check the subscription and its filters with `dailies receipt build-log --json`.
2. Run `dailies sharing pause --hook build-log` outside an assistant session. Save the returned pause ID. The name must already exist.
3. Inspect `dailies sharing status --hook build-log --json`. In `dailies.hook-pauses.v1`, `active` counts open holds on this subscription and `workspace_pauses` counts global holds. Either makes publication unavailable. The protected workspace setting disables publication independently.
4. Review the consumer and any work already sent. Run `dailies sharing history --hook build-log` for local operator labels, pause IDs and release times. Labels are self-reported.
5. After approval, use `dailies sharing resume PAUSE_ID --hook build-log` for each relevant ID. Recheck status before manually restarting the consumer with its original filters. Releasing a pause does not run anything.

The checkpoint stays in place while a subscription is stopped. A worker checks before sending each page and retrying. Even a pause released during retry backoff stops that worker. A page containing only filtered events is checked again before its checkpoint commits. An invocation that has already passed its check may still run and acknowledge its page. Failed attempts can have downstream effects. Reconcile those effects before retrying.

This control covers only that exact local subscription name. Other names, exported files, assistant callbacks and readers with direct database access are outside its scope. For a broader incident, [pause publication across the workspace](recovery.md#pause-publication). Inspect the restored holds before resuming a backup. Changes made after the backup are absent from that copy.
