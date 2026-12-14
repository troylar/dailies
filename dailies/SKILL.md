---
name: dailies
description: Track coding work with Dailies when requested or when launched with DAILIES_FEATURE. Plan tasks, time tests, record progress and hand off work.
---

# Report work to Dailies

Use the local `dailies` command when the user wants progress tracked. Keep the normal project workflow and acceptance criteria. Dailies records observations and does not grant permission to perform work.

## Start with the existing work

When launched by `dailies run`, read `DAILIES_FEATURE`, `DAILIES_PROJECT`, `DAILIES_USER`, `DAILIES_AGENT` and `DAILIES_SESSION` from the process environment. Use the inherited database and actor unchanged. The launcher owns this session. Do not start or close another session. Before exiting, end your timers and release unfinished claims. If a key or project conflicts with the assignment, clarify the target before writing. If working without the launcher, use a stable, distinct tool label and the assigned key.

1. Use the user's feature key and project. Run `dailies info --json` first. If the database requires an upgrade, tell the developer to back up the database before opening it. Check `dailies list --json` and `dailies show KEY --json` before creating anything. For new work, run `dailies plan KEY "Title" --project PROJECT --ref "repo#123"`. Add related references via `dailies link KEY JIRA-123 "APP-456"`. Use the configured `DAILIES_USER` or local login for human attribution. Choose a unique actor with `DAILIES_AGENT`. Keep it stable through handoffs in this run.
2. Use `DAILIES_LANE` for a stable workflow name shared across comparable issues. Use separate lanes for parallel skills. Inspect `dailies activity KEY --json` for existing lanes from a team policy. If the sequence is known and the lane is new, declare it once with `dailies flow KEY plan build unit-tests review`. Use the actual skill's step names. Otherwise time each named step independently.
3. Start timing before planning with `dailies begin KEY plan`. Create the plan with `dailies add KEY "Action" --group "Outcome" --json`. Capture returned IDs. Nest work with `--parent ID` in place of the group. Mark test tasks with `--test`. Finish planning with `dailies end KEY plan ok`. Add discovered work as it arises, keeping previous history.
4. Claim a leaf with `dailies start KEY ID` before working. Record each skill step with `dailies begin KEY STEP` and `dailies end KEY STEP ok`. Use `failed` or `stopped` if appropriate. Link one or several tasks by repeating `--task ID` on begin. Keep step names consistent across issues. Send `dailies pulse KEY STEP` before 90 minutes of uninterrupted manual work. Split long tasks into smaller verifiable steps.
5. For a test command use `dailies time KEY unit-tests --task ID -- <actual command and arguments>` instead of begin/end for that invocation. Check results and record `dailies result KEY ID pass "summary"` or `dailies result KEY ID fail "reason"`. Preserve retries. No task closes from the step timer alone.
6. Mark an ordinary leaf complete only once its criteria are met with `dailies done KEY ID "evidence"`. For a blocker use `dailies wait KEY ID "reason"`. For a handoff, stop your step and release the task with `dailies pause KEY ID`. Use whole-feature pause only when the entire feature should stop. Never complete someone else's open work.
7. For each observed pull request, record `dailies pr KEY "owner/repo#123" draft --title "Title" --author NAME --task ID`. Use the actual reported state, including `open`, `review`, `changes`, `approved`, `merged` or `closed`. Update the same reference on observed changes. Repeat `--task` for multiple links or omit it to keep them. Verify using `dailies prs KEY --json`. Never infer review approval, task completion, merge or deployment from another event. Dailies records changes locally and does not contact the provider.
8. Add useful decisions with `dailies note KEY "decision" --task ID`. Keep credentials, customer content and raw logs out of titles and notes. Check `dailies show KEY --json` and `dailies today KEY --json` before reporting status. If recording fails, surface the gap and reconcile against observed work. Never fabricate timings or infer deployment from a passing test.
9. For new plans, use the assigned project. On a managed project omit profile overrides. Check `dailies delivery KEY` and `dailies gate KEY --json` before confirming stages. Use `dailies review --help` and `dailies session --help` for syntax. Always report changes to the PR head. AI recommendations use source ai. Never report a human or CI decision without observed evidence.
10. Use a session ID for handoffs. Keep reporter identity stable through tasks and timers. Publish to a shared path or run an external hook only on the user's instruction.

## Manage team policy

- Use `dailies policy status PROJECT --json` for the project default and `dailies gate KEY --json` for the feature's effective rules. Report the rollout, revision, PR head, any hold and outstanding checks. A held project may still accept notes, timers and task updates.
- Check for a JSON result and preserve stderr. A blocked gate and a command error can both exit 1. A local pass is not independent approval. If a policy or PR head changes, verify current evidence again.
- Use `dailies timeline KEY --json` to explain an earlier decision. Keep signing, policy installation, recovery and external publishing outside ordinary progress reporting. Follow the user's explicit instructions for those operations.

## Report Preflight before pushing

1. Run `dailies preflight KEY --json` when starting the issue. Use the current team rules to plan test tasks for verifiable acceptance criteria. Confirm unclear acceptance criteria with the developer.
2. Run the project’s configured tools after completing the change. Pass a test task with `dailies result KEY ID pass "test or evidence reference"` after verifying the result. Report failures and record work still awaiting human verification.
3. Import a Preflight receipt with `dailies preflight KEY --from FILE --json`. Use the actual repository, branch, tested head, target revision, observation time and the effective policy stamp. Use tool output for counts and report named checks when you have evidence for each one. For coverage.py JSON and JUnit XML, see `dailies preflight --help`.
4. Run `dailies preflight KEY --worktree . --repository HOST/OWNER/REPO --json` before reporting push readiness. Rerun affected checks if the worktree, commit, target or policy changed. Report hosted checks and approvals when the actual results arrive.

## Sharing a team update

When the user asks to publish a team snapshot, use the assigned tracker, publisher name, shared directory and explicit project selection. Run `dailies share --as NAME --folder DIR --project PROJECT`, repeating the project flag for each selected project. Report the returned revision. Use the canonical Jira or GitHub issue URL as a reference. For a shared Dailies feature, use the team’s agreed `dailies:slug` reference. Confirm ambiguous matches with the developer.

## Project milestones

When asked to organize work across issues, use project milestones. Inspect `dailies milestones show PROJECT --json` and export the approved YAML with `dailies milestones export PROJECT`. Preserve its source, base and existing milestone IDs. If scope_changes is nonempty, review each retired task and its successors before reporting completion. Propose measurable outcomes with success conditions. Map each feature key and leaf ID once, leave uncertain work unassigned, and preserve task history. Save the complete plan as YAML and run `dailies milestones draft PROJECT --from plan.yaml --json`.

Review the exact proposal using `dailies milestones diff PROJECT --draft vN --json`. Report moves, removals and unassigned tasks. Wait for approval of that draft before using `dailies milestones apply PROJECT --draft vN`. If stale, export again, reconcile and resubmit for review. Continue reporting task results through the normal commands. Do not infer release from a milestone percentage.
