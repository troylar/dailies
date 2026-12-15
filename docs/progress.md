# Progress and timing

Use the task count to explain scope, the activity log to explain time and the delivery view to explain what has shipped.

## Three separate questions

| Question | Demo answer | What changes it |
| --- | --- | --- |
| How much work remains? | 4 of 10 tasks remain | Add, drop, split, finish or reopen a task |
| What is running? | Unit tests, step 3 of 5 | Begin or end an attempt, or wrap a process with `time` |
| How close is release? | 2 of 6 stages confirmed | Record evidence and confirm each stage in order |

A **feature** has one unique local key across the database. A **project** groups features. An external reference gives you context and never triggers a request to an issue tracker.

## Does 100% mean ready to release?

| Measure | Denominator | Why release might still be pending |
| --- | --- | --- |
| Task progress | Current leaf tasks | Required workflow steps or delivery stages remain |
| Milestone progress | Current leaf tasks assigned to that milestone | Unassigned tasks or work outside that milestone may remain |
| Review score | Sum of check weights for one PR | Another PR, an objection or a [policy hold](rollouts.md#resolve-an-update-problem) can block confirmation |
| Delivery | Ordered stage confirmations | This records local observations. Check actual deployment evidence before reporting a release. |

A new managed rollout can clear the current review score while leaving task completion and prior confirmations intact. [Follow one issue through a rollback](policies.md).

## Why did my percentage go down?

Dailies counts the lowest-level tasks equally. A parent with children becomes a group. Dropped leaves leave the denominator, and a reopened leaf returns to the outstanding count.

If you finish six of nine tasks, the dashboard shows 66% because it drops the fractional part. Discover one more task and the same six completions now represent 60%. The timeline preserves when the scope changed.

[![Opening scope, additions, completions and remaining work alongside elapsed time](images/today.png)](images/today.png)

`dailies today APP-42` compares local midnight with the current state. On the first day the initial plan is the baseline. `dailies today APP-42 --date 2026-12-11` selects a specific local date. A split can appear as a removal and additions because the leaf IDs changed. Use `dailies timeline APP-42` for intermediate events.

## How long did it take?

**Elapsed time** starts when the feature is planned and ends at final delivery, or now for open work. The report divides that interval into active, waiting only, paused and untracked time.

- Two tests running together for ten minutes contribute ten active minutes. Each test still has its own duration.
- A review wait that overlaps coding contributes to review time. Only the portion with no active work counts toward waiting only.
- A session can span breaks. Its elapsed duration is separate from effort. Stage, PR and workflow durations can overlap.
- Manual timers become stale after 90 minutes of silence. Send `dailies pulse APP-42 unit-tests` for a known running step. New `dailies time` runs send their own pulses every five minutes and become stale after more than 15 minutes without a pulse. Older runs keep their original deadline. [Check an interrupted command](help.md#a-timed-command-was-interrupted) before retrying. Pause and restart long task claims at natural checkpoints.

Separate active task time, time waiting for a decision and elapsed wall time. A task and a hooked command can describe the same minutes. Adding them would double count work. Check the [source and timing limits](agents.md#how-much-can-i-trust-the-data) before comparing agents.

## How reliable is the finish range?

**Task range.** Dailies needs three eligible timed completions on that feature. It estimates sequential work from the middle half of the observed durations, accounting for time already spent. The result assumes uninterrupted work. The estimate can disappear when a task is blocked, stale, past the range or running alongside another task.

**Step range.** A declared workflow draws from other features in the same project with a matching lane and step name. Each remaining step needs three successful samples. Failed attempts leading to success count toward the sample. Stopped attempts are excluded. Use different lane names for workloads with very different durations.

The two ranges may cover the same minutes. Report them separately. **Learning** means more history is needed. A test run in progress gives you a useful status even when you cannot responsibly name a finish time.

[Time a real command](start.md#time-a-test-and-record-its-result) · [Resolve stale work](help.md)
