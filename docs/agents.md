# Work with agents

Give every reporting tool a stable name, then record its work separately from the feature’s task list.

[Connect your coding assistant](assistants.md) and let Dailies record session boundaries. Use the commands below to report work manually.

## Choose who reports each change

The human defaults to your login. Set `DAILIES_USER` to choose a label. Give concurrent tools different `DAILIES_AGENT` values. Override either value for a single command with `--user` or `--agent`. These labels show attribution. Anyone who can write to the database can supply them.

A **session** groups one person’s work with one tool. A **lane** holds one running step at a time. One step can cover several tasks, or none. Only a task transition changes the completion count.

[![A design session hands work to a build session, alongside separate API work](images/sessions.png)](images/sessions.png)

## Hand a change to another tool

Use a fresh exercise database in a new shell. The next commands simulate a planner handing a task to a builder. They run locally without contacting an agent service.

<!-- walkthrough -->
```sh
export DAILIES_USER=Riley
export DAILIES_AGENT=planner
dailies plan UI-7 "Preserve draft edits" --project Portal
dailies session UI-7 start design-1 --skill planning
dailies flow UI-7 plan implement test --lane factory
dailies begin UI-7 plan --lane factory
dailies add UI-7 "Confirm draft recovery"
dailies end UI-7 plan ok --lane factory
dailies session UI-7 handoff design-1 --note "Start with the recovery case"
```

Release active tasks and end running steps before a handoff. The receiving session claims the handoff exactly once.

<!-- walkthrough -->
```sh
export DAILIES_AGENT=builder
dailies session UI-7 start build-1 --from design-1
dailies start UI-7 1
dailies begin UI-7 implement --lane factory --task 1
dailies sessions UI-7
dailies activity UI-7
```

[![Activity view showing attempts, elapsed time and the running step’s task links](images/activity.png)](images/activity.png)

## Switch focus without losing time

This exercise uses Dailies 0.5. Riley needs to supply a sample draft. Assign the request to the reporting human with `--on me`, then verify it appears in Riley’s queue after the builder exits.

<!-- walkthrough -->
```sh
dailies pause UI-7
dailies list --active
dailies resume UI-7
dailies end UI-7 implement stopped "Waiting for a recovery fixture" --lane factory
dailies link UI-7 https://example.org/branches/drafts --kind branch --task 1
dailies wait UI-7 1 "Need sample draft" --on me
dailies session UI-7 end build-1
dailies attention UI-7 --mine
dailies changelog UI-7 --limit 3
```

Pausing a **feature** freezes active tasks and manual steps for everyone tracking it in this database. A wrapped process must exit first. To release just your own task, use `dailies pause UI-7 1` instead. A stopped attempt remains visible. Retry the same step in the same lane when you have the missing input. Finish the declared test step before final delivery.

## Report a managed review

Before creating a feature, check the project name with the person assigning the work. For a managed project, omit team flags and clear conflicting `DAILIES_CONFIG` and `DAILIES_TEAM` settings. Inspect existing workflow lanes with `dailies activity KEY --json` before declaring new ones.

| Question | Read | What to report |
| --- | --- | --- |
| Which rules apply? | `dailies policy status PROJECT --json` | Project default, expiry and any project hold |
| Can this change pass review? | `dailies gate KEY --json` | Effective rollout, revision, hold, PR heads and outstanding checks |
| What changed? | `dailies timeline KEY --json` | New commit, policy event or earlier stage decision |
| Is it delivered? | `dailies delivery KEY --json` | Last confirmed stage, remaining stages and actual evidence |

For a configured gate, exit **0** means the local gate passed. A blocked gate returns **1** with a JSON result. An error such as a missing policy can also exit 1. Check for valid JSON and preserve standard error. A local pass is a report about recorded evidence. Verify actual approval, merge and release separately.

Use `--source ai` for an agent's own suggestions. Only report human or CI results actually observed for the full commit. If a rollout resets evidence, ask for new evidence. If an issue is held, record what is waiting and keep tracking work. A routine reporting agent has no reason to handle the signing key.

## How much can I trust the data?

| Signal | How to use it | What to verify |
| --- | --- | --- |
| Timer and exit code | Measure elapsed time for a wrapped process. Inspect retries separately. | Check the test runner’s own report for assertion counts and short timings. |
| Native callback | Identify which tools ran in a launched session. | Missing callbacks leave gaps. A completed tool can still contain failed tests. |
| Task, wait or note | See what someone reported, when and from which source. | Confirm the actor, requested decision and supporting link. Unreported work is invisible. |
| Preflight or review | Evaluate recorded evidence against the rules in force. | Match the exact head, target, policy and age. Verify CI, approval and delivery independently. |
| Forecast | Estimate active work from comparable history. | Account separately for changed scope, parallel work, review and external waits. |

In one local check, 20 simulated Claude before/after pairs produced 20 completed observations. With no test between callbacks, the median recorded time was still about 168 ms. Startup and callback handling matter on that scale. This exercise checks the adapter in isolation. It cannot measure how often a real assistant omits a callback.

### What does tracking cost in tokens?

Dailies makes no model calls. An assistant can spend context reading a skill, issuing commands and processing results. In one two-task example using the `o200k_base` tokenizer, the 0.5.0.dev6 skill was about 1,300 tokens when loaded. Six tracking commands and their standard output added about 195. One `show KEY --json` response was about 1,100 tokens. The last three changes took about 200.

Use `changelog KEY --limit 3` for a quick handoff, `attention KEY --mine` for a decision and `show KEY` for the plan. Request JSON when you need structured fields. These counts exclude tool wrappers, stderr, model replies, provider caching and the actual coding work. For billing, check the assistant’s usage report.

## Give your coding tool a reporting routine

Point a tool that can run shell commands at `SKILL.md` in the repository. Tell it which feature key, project, database path and agent label to use. The following instruction also works as a starting prompt.

> Read the existing plan before adding work. Report the step you are starting. Link it to task IDs where useful. Time the actual test command and record the result separately. If blocked, record the reason and leave the task open. Before handing off, close timers, release your task and summarize the next action.

A person or tool can supply measured token and cost totals with `--tokens` and `--cost-usd` when ending, stopping or handing off a session. Dailies never reads provider billing data on its own.

[Understand timing](progress.md) · [Build an integration](hooks.md)
