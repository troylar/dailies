---
name: dailies
description: Record the current feature, nested tasks, workflow steps, pull requests and test outcomes with the local dailies CLI when tracking a coding assignment.
---

# Report work to Dailies

Use the local `dailies` command when the user wants progress tracked. Keep the normal project workflow and acceptance criteria. Dailies records observations and does not grant permission to perform work.

1. Use the user's feature key and project. Check `dailies list --json` and `dailies show KEY --json` before creating anything. For new work, run `dailies plan KEY "Title" --project PROJECT --ref "repo#123"`. Add related references via `dailies link KEY JIRA-123 "APP-456"`. Use the configured `DAILIES_USER` or local login for human attribution. Choose a unique actor with `DAILIES_AGENT`. Keep it stable through handoffs in this run.
2. Use `DAILIES_LANE` for a stable workflow name shared across comparable issues. Use separate lanes for parallel skills. If the sequence is known, declare it once with `dailies flow KEY plan build unit-tests review`. Use the actual skill's step names. Otherwise time each named step independently.
3. Start timing before planning with `dailies begin KEY plan`. Create the plan with `dailies add KEY "Action" --group "Outcome" --json`. Capture returned IDs. Nest work with `--parent ID` in place of the group. Mark test tasks with `--test`. Finish planning with `dailies end KEY plan ok`. Add discovered work as it arises, keeping previous history.
4. Claim a leaf with `dailies start KEY ID` before working. Record each skill step with `dailies begin KEY STEP` and `dailies end KEY STEP ok`. Use `failed` or `stopped` if appropriate. Link one or several tasks by repeating `--task ID` on begin. Keep step names consistent across issues. Send `dailies pulse KEY STEP` before 90 minutes of uninterrupted manual work. Split long tasks into smaller verifiable steps.
5. For a test command use `dailies time KEY unit-tests --task ID -- <actual command and arguments>` instead of begin/end for that invocation. Check results and record `dailies result KEY ID pass "summary"` or `dailies result KEY ID fail "reason"`. Preserve retries. No task closes from the step timer alone.
6. Mark an ordinary leaf complete only once its criteria are met with `dailies done KEY ID "evidence"`. For a blocker use `dailies wait KEY ID "reason"`. For a handoff, stop your step and release the task with `dailies pause KEY ID`. Use whole-feature pause only when the entire feature should stop. Never complete someone else's open work.
7. For each observed pull request, record `dailies pr KEY "owner/repo#123" draft --title "Title" --author NAME --task ID`. Use the actual reported state, including `open`, `review`, `changes`, `approved`, `merged` or `closed`. Update the same reference on observed changes. Repeat `--task` for multiple links or omit it to keep them. Verify using `dailies prs KEY --json`. Never infer review approval, task completion, merge or deployment from another event. Dailies records changes locally and does not contact the provider.
8. Add useful decisions with `dailies note KEY "decision" --task ID`. Keep credentials, customer content and raw logs out of titles and notes. Check `dailies show KEY --json` and `dailies today KEY --json` before reporting status. If recording fails, surface the gap and reconcile against observed work. Never fabricate timings or infer deployment from a passing test.

9. For new plans, use the configured team and project. Check `dailies delivery KEY` and `dailies gate KEY --json` before confirming stages. Read [GUIDE.md](GUIDE.md) for review and session commands. Always report changes to the PR head. AI recommendations use source ai. Never report a human or CI decision without observed evidence.
10. Use a session ID for handoffs. Keep reporter identity stable through tasks and timers. Publish to a shared path or run an external hook only on the user's instruction.

## Project milestones

When asked to organize work across issues, use the [project plan workflow](docs/milestones.md). Inspect `dailies milestones show PROJECT --json` and export the approved YAML with `dailies milestones export PROJECT`. Preserve its source, base and existing milestone IDs. If scope_changes is nonempty, review each retired task and its successors before reporting completion. Propose measurable outcomes with success conditions. Map each feature key and leaf ID once, leave uncertain work unassigned, and preserve task history. Save the complete plan as YAML and run `dailies milestones draft PROJECT --from plan.yaml --json`.

Review the exact proposal using `dailies milestones diff PROJECT --draft vN --json`. Report moves, removals and unassigned tasks. Wait for approval of that draft before using `dailies milestones apply PROJECT --draft vN`. If stale, export again, reconcile and resubmit for review. Continue reporting task results through the normal commands. Do not infer release from a milestone percentage.
