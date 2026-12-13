# Work with agents

Give every reporting tool a stable name, then record its work separately from the feature’s task list.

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

<!-- walkthrough -->
```sh
dailies pause UI-7
dailies list --active
dailies resume UI-7
dailies end UI-7 implement stopped "Waiting for a recovery fixture" --lane factory
dailies wait UI-7 1 "Need sample draft"
dailies session UI-7 end build-1
dailies attention UI-7
```

Pausing a **feature** freezes active tasks and manual steps for everyone tracking it in this database. A wrapped process must exit first. To release just your own task, use `dailies pause UI-7 1` instead. A stopped attempt remains visible. Retry the same step in the same lane when you have the missing input. Finish the declared test step before final delivery.

## Give your coding tool a reporting routine

Point a tool that can run shell commands at `SKILL.md` in the repository. Tell it which feature key, project, database path and agent label to use. The following instruction also works as a starting prompt.

> Read the existing plan before adding work. Report the step you are starting. Link it to task IDs where useful. Time the actual test command and record the result separately. If blocked, record the reason and leave the task open. Before handing off, close timers, release your task and summarize the next action.

A person or tool can supply measured token and cost totals with `--tokens` and `--cost-usd` when ending, stopping or handing off a session. Dailies never reads provider billing data on its own.

[Understand timing](progress.md) · [Build an integration](hooks.md)
