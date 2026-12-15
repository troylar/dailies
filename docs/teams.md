# Team rules and review

Share a YAML file in your repository so each developer can create features under the same process while keeping local histories separate.

The examples here use **optional profiles** on unmanaged projects. A developer chooses a profile for each new plan. If your team distributes signed packages, use the [managed enrollment instructions](rollouts.md#enroll-once) instead. To compare the two approaches, see [how to share rules](rollouts.md#choose-how-to-share-rules).

## Choose a team

Run this exercise from the Dailies checkout with a fresh database. The included `examples/teams.yaml` has two profiles. Web has three stages. Platform adds design, QA and production plus a factory workflow.

<!-- walkthrough -->
```sh
dailies config --config examples/teams.yaml
dailies plan WEB-8 "Make the editor keyboard accessible" --config examples/teams.yaml --team web
dailies delivery WEB-8
```

To use a team repeatedly, set `DAILIES_CONFIG` to an absolute path and `DAILIES_TEAM` to the profile name. Explicit flags win. When a file contains one team, you can omit the team name.

## Read the policy

This is the web profile in compact YAML. Save a copy under your own project to start customizing it.

```yaml
version: 1
teams:
  web:
    revision: "1"
    stages: [build, review, release]
    review:
      stage: review
      checks:
        tests: {source: ci, weight: 50}
        accessibility: {source: human, weight: 20}
        code-review: {source: human, weight: 30}
```

Use a quoted revision and distinct ordered stages. An optional `workflows` mapping assigns each lane a list of distinct step names. The optional review stage must exist in the stage list. Weights are integers from 1 to 1,000. Duplicate keys, aliases, unknown settings and executable directives are rejected.

Each plan stores the selected profile, revision and digest. File edits apply to future plans. Compare `dailies show WEB-8 --json` with `dailies config --config examples/teams.yaml --team web --json` before expecting a rule change to apply.

### What changes when a profile becomes managed?

Signing selects one complete team profile. It requires a review gate. The first application binds the project and may affect existing open issues. Later edits to the YAML file have no effect until a new signed package is applied. Managed projects reject local overrides and clear active review evidence on a new rollout. [Try that change on a sample issue](policies.md).

## Verify a specific revision

Use these fictional results only in the exercise database. For real work, obtain the full 40- or 64-character head hash and evidence from the provider. A review is always tied to the reported revision.

<!-- walkthrough -->
```sh
head=1111111111111111111111111111111111111111
dailies stage WEB-8 build
dailies pr WEB-8 team/web#83 review --head "$head"
dailies review WEB-8 team/web#83 tests pass --source ci --head "$head" --evidence "Demo job 125"
dailies review WEB-8 team/web#83 accessibility pass --source human --head "$head" --evidence "Demo keyboard walkthrough"
```

At this point `dailies gate WEB-8` shows **70%** and exits with status **1**. One required check remains. An AI suggestion can be recorded with `--source ai` and stays advisory.

<!-- walkthrough -->
```sh
dailies review WEB-8 team/web#83 code-review pass --source human --head "$head" --evidence "Demo review 126"
dailies gate WEB-8 --json
dailies stage WEB-8 review
dailies delivery WEB-8
```

A PR marked `changes` blocks the gate by default, even with a 100% checklist score. Requesting another review on the same commit keeps the objection open. Report an observed approval or merge to resolve it. A different commit starts with no check evidence. A team that treats requested changes as advisory can set `block_changes: false` beside `stage` under `review` in its YAML before creating a feature. Required checks still apply.

A passing gate exits with status **0**. At least one eligible PR needs to exist. All required checks must pass on every tracked PR except closed ones. Merged PRs still count. A changed head clears current evidence for that PR. Earlier reports remain in the timeline.

## Distinguish review from release

[![Demo PRs with a merged web change and an API draft](images/prs.png)](images/prs.png)

Use `dailies pr` to record the observed merge separately. Confirm `dailies stage WEB-8 release --note "…"` only when the release actually happened. Manual stage confirmation can mark delivery while a PR is still open. A new head can invalidate checks without automatically reopening a completed delivery. The attention queue still flags requested reviews, requested changes and PRs with invalidated checks, including the revision when known. Check the current gate and use `dailies stage WEB-8 review --reopen` when the new work needs review.

[![Delivery history with two stages confirmed and four left](images/delivery.png)](images/delivery.png)

On an unmanaged project without a team file, `dailies defaults Portal build review ship` sets stages for future Portal features. Use `dailies stages KEY build review ship` on a feature with no existing stages. Record a delay with `dailies stage KEY review --wait "Awaiting reviewer"` and use `--resume` when the wait ends.

[Why a stage is blocked](help.md) · [Share a status report](reports.md)

## Preview workflow schemes

Suppose Checkout and Payments both require peer review, while the Checkout documentation repository can go straight from building to release. Try the following from the repository root. The example uses fictional roles and checks.

<!-- walkthrough -->
```sh
dailies scheme examples/schemes.yaml Checkout
dailies scheme examples/schemes.yaml Checkout --repo studio/docs
dailies scheme examples/schemes.yaml Payments --move build review --role developer --evidence scope-reviewed --evidence tests --evidence coverage
```

The first command shows the **reviewed** scheme. The second shows **standard**. The third rehearses a move to peer review. Omit `--evidence tests` to see the missing check. A failed rehearsal returns exit code 1.

**Preview only.** The command reads the named YAML files without opening your Dailies database. Role and evidence names are hypothetical. No identity is verified, no gate is granted and no work moves. Passing the preview cannot deliver an issue. Current managed policy and delivery checks continue to apply.

### Share one vocabulary

Copy `examples/schemes.yaml` and edit it as a team. Keep files in UTF-8 within 64 KiB. Use explicit values and unique keys. Quote IDs that YAML would interpret as booleans, numbers or dates.

| Field | Meaning |
| --- | --- |
| `version`, `revision` | File format 1 and a team revision such as `studio-2` |
| `schemes` | Reusable named sets of states and permitted moves |
| `states` | Stable keys with editable labels and a category of `ready`, `in-progress` or `done` |
| `moves` | One source and destination, eligible roles and all required checks |
| `minimum` | Required checks added to every move, even with a repository override |
| `default`, `bindings` | Team default, project assignments and project-specific repository overrides |

Use exact names. Every move into a state in the done category also needs `delivery-receipt` in the simulation. A board column can group several states. Board layout, task completion, timers and waiting signals have no effect on the scheme. The existing `flow` command still describes timed work steps.

Repeat `--repo` for work spanning repositories. Each repository falls back to the project's assignment, then the team default. If the resulting schemes disagree, preview each separately. Try `--repo studio/docs --repo studio/app` with Checkout to see the conflict. A project with two different assignments also fails.

### Compare a revision or rehearse rollback

Make a copy called `candidate.yaml`, set its revision to `studio-2` and rename the state ID `review` to `peer` in the reviewed scheme and its move endpoints. Keep its reporting category. Compare from the same project and repository scope.

```sh
dailies scheme candidate.yaml Checkout --previous examples/schemes.yaml --map review peer --json
```

Review `migration.changed_moves` and `migration.removed_moves` before sharing. The comparison checks every state in the previously selected scheme. It does not inspect live issues. Unchanged IDs map automatically. Use one `--map OLD NEW` per rename. Missing states, category changes, duplicate destinations and dropped minimum checks require resolution. A label-only change can keep the same ID.

To rehearse rollback, copy the old content under a fresh revision, retain the current minimum checks and compare against the current file with the reverse mapping. The comparison checks only the two supplied revisions. JSON includes SHA-256 digests of their exact bytes for review. A digest alone provides no approval or proof of authorship. `authorized` is always false.

## Apply a workflow to a local issue

Use `dailies workflow CHECK-7` to see the current state, possible moves, missing checks and the issue event count. Add `--json` to read the same information in a script. The issue header and `dailies show CHECK-7` show the recorded workflow label alongside native progress. A workflow is separate from timed steps, delivery stages and board columns.

**Scope.** This is opt-in for an existing issue in an unmanaged local project. The person who first binds it chooses the trust anchor. Do this yourself on a trusted machine before giving anyone write access. A managed project blocks local workflow changes. A local signature proves access to a key. It cannot authenticate a teammate across machines or prevent a database owner from replacing or restoring the entire database. Keep using managed policies for mandatory delivery gates.

### Example with two roles

On a Mac or Linux machine, generate **dedicated** signing keys with `dailies policy keygen PATH --json`. Each signer keeps their own private file outside repositories, shared folders and assistant workspaces. Only the returned public values belong in the grants file. Windows does not support these owner-only signing files.

For this example, a lead confirms scope and a developer starts work. Replace the placeholders with the respective 64-character public keys. Review the permissions before signing. Limit each YAML file to 64 KiB, the resolved scheme with grants to 256 KiB and minimum checks to 128. Grants are a snapshot, so changing the file later has no effect on an existing issue.

```yaml
authority: "LEAD_PUBLIC_KEY"
members:
  "LEAD_PUBLIC_KEY":
    roles: [reviewer]
    checks: [scope-reviewed, approved, changes-requested]
  "DEVELOPER_PUBLIC_KEY":
    roles: [developer, release]
    checks: [tests, coverage]
```

Start with an existing Checkout issue. Run the following steps as the indicated signer. Replace each count with the fresh `expected` value after reviewing the latest work. The example assumes one planning event and no intervening work.

```sh
dailies workflow CHECK-7 --json
dailies workflow CHECK-7 --bind examples/schemes.yaml --initial ready --repo studio/app --grants grants.yaml --signing-key "$LEAD_KEY" --expected 1
dailies workflow CHECK-7 --approve build scope-reviewed --reference review-42 --signing-key "$LEAD_KEY" --expected 2
dailies workflow CHECK-7 --move build --signing-key "$DEVELOPER_KEY" --expected 3
```

The developer now sees **Building**. Until the lead confirms scope, the move fails without changing the issue. Each approval is a signed assertion for one check and destination. The reference identifies evidence for human review. Dailies does not fetch it or infer a test result. Use short, non-sensitive IDs. Public grants, issue history and references remain in local event data and backups.

An intervening note, timer, test or other issue event clears prior approvals. A successful move or migration clears them too. If the count changed, inspect the issue again before deciding whether to reapprove. A move into a done category requires a completed native delivery plan. You cannot attest `delivery-receipt` yourself. Reopening a delivery stage changes native delivery immediately. The workflow label describes the last signed state. Include a return move in the catalog for teams that need rework.

### Migrate an issue or revoke a grant

Use the comparison above before applying a new catalog. Only the original authority can migrate. The project and repository scope stay pinned. Pass a replacement `--grants` file with the same authority to remove a signer or change their permissions. Repeat intentionally for each affected issue.

```sh
dailies workflow CHECK-7 --migrate candidate.yaml --map review peer --signing-key "$LEAD_KEY" --expected 4
dailies workflow CHECK-7 --migrate rollback.yaml --map peer review --signing-key "$LEAD_KEY" --expected 5
```

Use a fresh revision for each change, including rollback. The previous state IDs must map one-to-one within their reporting categories. Retain all minimum checks. The original receipts remain in `dailies timeline CHECK-7 --json`. Keep a private recovery copy of the authority key. There is no local override for a lost authority.
