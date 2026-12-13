# Manage a team policy

Use a managed project when every developer should follow the same review requirements and you need to change those rules without rewriting issue history. This guide covers the **0.3.0.dev0 preview**.

[Practice with sample data](policies.md) · [Review checks and scoring](teams.md#verify-a-specific-revision) · [Upgrade safely](recovery.md)

## Choose how to share rules

| Need | Setup | Effect on existing work |
| --- | --- | --- |
| Personal task tracking | `dailies plan` with no team options | Optional stages and workflows |
| Different teams on individual features | [Optional YAML profiles](teams.md) selected at plan creation | Editing the file affects future plans |
| One team per project with tracked updates | Signed rollout applied on each machine | Open features are evaluated again on activation |
| Minimum organization rules | Enroll with a trusted `--baseline` alongside the signed package | Later packages must meet the pinned requirements |

The project name is the local binding. Use the same exact name, including case, on each computer. If a project already contains work for several teams, inspect `dailies list --project Portal` before enrolling. Enrollment applies to **all open features** in that project, including older plans. Separate managed teams need separate project names.

## What belongs where

| Location | Contents | Who uses it |
| --- | --- | --- |
| Reviewed source folder | YAML rules, earlier revisions and reasons for changes | Maintainer and reviewers |
| Private maintainer directory | Unencrypted Ed25519 private key | Designated signer |
| Shared folder | One complete signed JSON file per rollout | Developers copy or read the files locally |
| Each developer's computer | SQLite history, accepted policies, evidence and local preferences | That developer and their tools |

A shared drive transports files. Each developer explicitly applies a package. There is no background policy watcher or central adoption count. If the folder syncs late, a device can continue evaluating its last accepted policy up to expiry. A valid signature alone cannot tell a device whether a newer file exists.

## Maintainer workflow

### Set the minimum requirements

Start with the [team YAML format](teams.md#read-the-policy). A managed profile must include a review stage with at least one check. The optional baseline file must contain exactly one profile. The sample in `examples/organization.yaml` requires build, review and release in that order and a CI tests check with weight 50.

| Baseline field | What a team can change |
| --- | --- |
| Stages | Insert stages while keeping every required stage in order |
| Workflow lanes | Add lanes and steps while keeping required steps in order within their original lanes |
| Review | Keep the same gate stage. A mandatory block on requested changes must stay enabled. |
| Checks | Add checks. Each required name, source and weight must match exactly. |

The baseline is checked against the proposed rules at enrollment and on updates. Open issues have additional compatibility checks. A new team stage can satisfy the organization baseline and still put an existing feature on hold.

### Prepare and sign a release

Use one designated publisher per project. Generate the key once in an existing private local folder. The command creates a new file and prints the public key. Save that public value for enrollment. The example assumes an existing `$HOME/Private` folder.

```sh
dailies policy keygen "$HOME/Private/portal.dailies-key"
dailies config --config examples/teams.yaml --team web --json
```

Choose an unused, increasing rollout number. Give changed rules a new quoted revision in the YAML. Record the reviewer and reason in the team's existing review process. Dailies stores the signed reason and does not collect a second approval.

```sh
expires=$(python -c 'from datetime import date,timedelta; print(date.today()+timedelta(days=30))')
dailies policy sign Portal --team web --config examples/teams.yaml \
  --rollout 41 --expires "$expires" --reason "Adopt the web checklist" \
  --signing-key "$HOME/Private/portal.dailies-key" --output web-41.json
```

Publish the finished JSON file to the shared folder. Use a new name for every package. The signer writes a file and does not consult a central registry. Keep the rollout ledger and original YAML so the same number never refers to two different packages.

**Four different numbers matter.** YAML `version: 1` selects the input format. The quoted `revision` labels rules. The rollout number orders releases for a project. SQLite schema 5 describes local storage. A policy digest is a SHA-256 fingerprint of the normalized profile, including its revision. The package binds that profile to the signed project and team.

### Decide whether open issues should keep their checks

By default every open feature gets the incoming rules. To let a group of older plans keep its original requirements, include `--keep DIGEST` when signing. Obtain the full 64-character digest from the original managed plan in `dailies timeline KEY --json` under the plan event's `profile.digest`. Confirm it against the accepted rollout history. Repeat the flag for each allowed digest.

- The exception applies to **every** matching original managed plan in that project and team. It cannot target a single issue or an intermediate revision.
- Include approved exceptions in every subsequent package that should honor them. Packages are complete instructions.
- A retained plan still uses the new rollout and expiry. It still requires fresh evidence.
- Newly created features use the new default. An optional profile chosen before enrollment cannot qualify for this exception.

## Developer workflow

### Enroll once

First run `dailies info`. [Back up older data](recovery.md#before-an-upgrade) before an ordinary command opens it. Confirm the current rollout number, public key and optional baseline directly with the maintainer. The examples use a local copy of rollout 41. Set `PUBLIC_KEY` to the public hex value you confirmed.

```sh
unset DAILIES_CONFIG DAILIES_TEAM
dailies policy preview Portal web-41.json --trust "$PUBLIC_KEY" \
  --checkpoint 41 --baseline examples/organization.yaml
dailies policy apply Portal web-41.json --trust "$PUBLIC_KEY" \
  --checkpoint 41 --baseline examples/organization.yaml
dailies policy status Portal --json
```

Use the agreed baseline for both commands or omit it from both if your team has none. The first apply pins a copy, so editing the file later will not change the minimum rules. The preview has no command to replace a pinned key or baseline. Resolve key ownership and baseline scope before enrolling a long-lived project.

### Work under the policy

```sh
dailies plan WEB-9 "Improve error feedback" --project Portal
dailies delivery WEB-9
dailies attention --project Portal
```

Run `dailies defaults Portal` to see the stages and rollout that new work will use. The JSON form keeps returning a list of stages. Omit `--team` and `--config` on managed plans. Local stage overrides are rejected. You can still add tasks, extra workflow lanes, comments and personal display filters. A workflow declaration sets the displayed step order. Final delivery checks that all steps finished successfully. A declaration alone does not enforce the order in which timers were started.

### Review an update

```sh
dailies policy preview Portal web-42.json --json
dailies policy apply Portal web-42.json
dailies policy status Portal
dailies policy history Portal --json
```

Inspect preview before running apply. Apply reads the file again and recalculates the impact under the database writer lock. Confirm the returned rollout and digest match your intended change.

| Preview field | Meaning in this database |
| --- | --- |
| `open`, `delivered` | Features receiving a policy event and completed features left alone |
| `passes_reset` | Open features with a passing local gate before activation. All open features lose current review evidence, including incomplete reviews. |
| `held` | Open features with incompatible stages or workflows |
| `pinned` | Open features retaining an original policy different from the incoming default |
| `added`, `removed`, `changed` | Check names compared with the prior project default. Changes include source or weight. |
| `digest`, `baseline_digest` | New default profile and the optional pinned organization profile |
| `expires` | First invalid instant, displayed in UTC or as Unix seconds in JSON |

An identical active package normally returns `unchanged` without impact counts. Check `hold` and expiry separately. The project status shows its default rules. Use `dailies gate KEY --json` to see the effective rules, rollout and hold for an individual feature.

Activation saves the project state, policy events and refreshed feature summaries together. The original plan and prior decisions remain. Completed features keep their recorded history. Reopening a delivered issue refreshes its rules and clears its active review evidence.

## Roll back a change

1. Find the target revision and digest in `dailies policy history Portal --json`. Retrieve the reviewed YAML for that revision.
2. Sign those exact rules under a new rollout number higher than every issued or blocked number. Give the rollback a fresh expiry and a reason.
3. Distribute the new package. Preview and apply it on each machine. Check the effective gate on open work and collect fresh evidence.
4. Confirm the earlier note, task results and stage decisions remain in `dailies timeline KEY`. Use [the practice exercise](policies.md#5-restore-revision-1-with-rollout-43) to rehearse.

## Resolve an update problem

| Symptom | Next action |
| --- | --- |
| Older rollout ignored | Compare `policy status` with the maintainer's current number. A higher rollback may already be active. |
| Invalid signature, missing file or wrong project or team | Check the complete file and enrollment details. These failures leave the accepted package in place. |
| Expired policy | Obtain a fresh rollout. The date is the first invalid day at midnight UTC. Tasks, notes and timers remain available. |
| Incompatible stages or workflow | Existing stage names must match in order. Existing lane steps must start with the required sequence. A required lane missing on already managed work stays on hold through repeated packages and recovery until the workflow is compatible. Preview compatible rules or a reviewed exception. |
| Conflicting signed package, changed rules under a known revision, expired candidate or baseline violation | An apply on an enrolled project can commit a hold even when the command exits with an error. Read `hold` and `blocked_rollout` using `policy status --json`. Request a corrected package above that number. Preview alone leaves the active policy in place. |
| Restored database | [Confirm a current checkpoint](recovery.md#resume-managed-work) from the maintainer. |
| Feature policy out of sync | Stop stage confirmations. Preserve the local file and inspect the rollout, issue history and backups before attempting recovery. |

A hold prevents confirming stages. A missing review check blocks the review stage and later confirmations. Neither a locally reported pass nor a signed configuration proves that a provider ran tests, approved a change or performed a deployment. Keep independent verification in your release process.

[Developer troubleshooting](help.md) · [Policy event fields](hooks.md#follow-managed-reviews) · [Command reference](commands.md#policy)
