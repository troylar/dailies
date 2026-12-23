# Follow a working day

Use one issue to see what changed between morning and handoff, how long the work took, and what evidence you have for the next decision.

This walkthrough uses a disposable database. You can also follow the [guided demo](web.md#explore-the-demo) for populated examples of the **What happened**, **Preflight**, **Scored review gates** and **Daily summary**. The demo screenshots below show sample issues.

## 1. Start with a known amount of work

Give the issue two concrete tasks. In your own project, link the work to its tracker issue and put shared goals into a [project milestone](milestones.md). Keep the issue's local key handy for each command that follows.

<!-- walkthrough -->
```sh
day="$(mktemp -d)"
export DAILIES_DB="$day/day.db"
unset DAILIES_TEAM DAILIES_CONFIG DAILIES_LANE
dailies plan APP-42 "Verify password reset expiry" --project Portal --ref 'example/portal#42'
dailies add APP-42 "Decide how long reset links stay valid"
dailies add APP-42 "Verify that expired links are rejected" --test
dailies today APP-42
```

Read the task IDs printed by `add`. In this fresh database the decision is **1** and the test is **2**. The daily report uses your local day and records changes in scope along with completions. For work created today, its opening baseline is the first plan. [Read the counting rules](progress.md).

## 2. Record work as it happens

A person or agent can run the same commands. Use `dailies time` around a real command to capture elapsed duration and exit status. This practice test uses an assertion with example values.

<!-- walkthrough -->
```sh
dailies start APP-42 1
dailies done APP-42 1 "A reset link expires after 15 minutes"
dailies start APP-42 2
dailies result APP-42 2 pass "Expiry setting verified, rejection check pending" --partial
dailies time APP-42 unit-tests --task 2 -- python -c 'assert 16 * 60 > 15 * 60'
dailies result APP-42 2 pass "An expired reset link is rejected"
dailies activity APP-42
```

A final `result pass` completes the test task. If the test fails, record `fail`, keep the task open, and time the next attempt separately. Agents can report planning, builds and test attempts even when a step spans several tasks. [Track activity across multiple issues](agents.md).

### Partial checks

If the build passes but the endurance run is still going, record the part you verified. Include the remaining work in the message. For an open test task, use a command like `dailies result APP-42 2 pass "Build passed, endurance running" --partial`. Use `fail` with `--partial` for a failed subset.

Look for **Partial check passed** or **Partial check failed** in the timeline. This is a task note. When it is the latest meaningful change, the CLI and dashboard resume summaries show a short preview separately from the last result. It leaves progress, ownership, timers, waits and any earlier final failure unchanged. The JSON receipt includes the note ID and `partial_outcome`. The timeline stores the outcome only in the note text so older clients can withdraw it too. You can [withdraw the note](recovery.md#withdraw-a-note) like any other task note. Use a final result when you know the outcome of the whole task.

[![Agent history shows separate planning, implementation and test attempts on the same time axis](images/web-activity.png)](images/web-activity.png)

## 3. Check the revision before calling it ready

When you apply this workflow to a real branch, capture test and coverage output and import it into Preflight. A team profile can require changed-line coverage, repository coverage or lint results. Import a fresh receipt after the head, target or effective policy changes.

[![Preflight shows changed lines, test evidence and requirements still outstanding](images/web-preflight.png)](images/web-preflight.png)

After opening a PR, [refresh the linked GitHub or Bitbucket Data Center PR](repository-status.md) to see its recorded head, actual target and available checks. [Record review evidence](teams.md#verify-a-specific-revision) against the same head. Required human approvals still apply when a weighted score is high.

| Ask | Read |
| --- | --- |
| Did the test command finish, and how long did it run? | **Activity** and its recorded attempts |
| Was the intended behavior verified? | **Tasks** and its test result |
| Do the local checks meet the team's standard on this revision? | **Preflight** and the evidence receipt |
| What does the PR host report for this head? | **Repositories** and the observation timestamp |
| What approval or delivery stage still needs confirmation? | **Delivery steps** and the required checks |

## 4. Leave a handoff someone can act on

Record what happened and the next action. Then write a report someone can read without a Dailies installation.

<!-- walkthrough -->
```sh
dailies note APP-42 "Expiry test passed locally. Request review after pushing."
dailies today APP-42
dailies publish APP-42 -o "$day/handoff.html"
```

Your practice issue has **2 of 2 tasks complete**. Its next action is to request review on the real change. Open the printed path to see the report. The **Daily summary** summarizes daily changes and blockers across projects. [Publish selected projects](team-dashboard.md) through a synced folder when your team needs a combined view.

[![Daily summary compares the opening scope with completions and outstanding work](images/web-briefing.png)](images/web-briefing.png)

> Both tasks are complete and the expiry test passed locally. Next, push the branch, confirm the hosted checks on that revision and request review.

Close the shell when you finish the practice. Use a fresh shell for your regular tracker, or pass the same absolute database path to each terminal if you want to keep following the exercise.
