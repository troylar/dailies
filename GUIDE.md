# A shared process with local data

[Visual handbook](docs/index.md) · [Worked gate example](docs/teams.md) · [Sample report](docs/reports.md) · [Hook tutorial](docs/hooks.md)

Each developer keeps a separate local SQLite file. Multiple agents on one machine can work on the same feature using that file. Share reviewed rules or approved output through your team's folder. Keep active databases and signing keys on private local storage.

## Choose a setup

| If you want to… | Use |
| --- | --- |
| Select different teams on individual issues | Optional YAML profiles below |
| Require one team process across a project | [Managed project enrollment](docs/rollouts.md#enroll-once) |
| See what happens when a mandatory check changes | [Rollback practice](docs/policies.md) with a disposable database |
| See everyone’s published work | [Team dashboard](docs/team-dashboard.md) |
| Recover a local database | [Backup and recovery](docs/recovery.md) |
| Show progress to a manager | [A read-only HTML report](docs/reports.md) |

The examples below use optional profiles. For managed work, omit local profile flags and use the bound project name. Read `dailies policy status PROJECT` for the current default, `dailies gate KEY` for an issue and `dailies policy history PROJECT` for prior rollouts.

## Choose an optional team profile

```sh
dailies config --config examples/teams.yaml
dailies plan WEB-1 "Customer status" --project Portal --config examples/teams.yaml --team web
dailies plan API-1 "Queue updates" --project Portal --config examples/teams.yaml --team platform
dailies delivery WEB-1
```

Set `DAILIES_CONFIG` to an absolute file path and `DAILIES_TEAM` to a team name for shell defaults. Command flags override each corresponding variable. Multi-team files need a team selection. Plans store the selected revision, a content digest, stages, review rules and optional workflows. File edits apply to new plans. Review the file and increment its quoted revision when process changes. To compare snapshots use `dailies show KEY --json` and `dailies config --config FILE`. YAML files contain data only. Duplicate keys, aliases, unknown options and executable directives are rejected. JSON with the same structure is supported using a .json file.

For simpler workflows, `dailies defaults PROJECT plan build review release` sets the stages for future features without a team profile. Omit the stages to inspect them or use `--clear` to clear defaults. An existing feature without stages can adopt project defaults via `dailies stages KEY` or set its own ordered stages via `dailies stages KEY build review ship`. Adding `--project-default` also sets the local defaults. Stages are independent of tasks. Confirm a stage with `dailies stage KEY build --note "evidence"`. To track a delay use `dailies stage KEY review --wait "Awaiting sign-off"` and later `--resume` or confirm the stage. Reopening with `--reopen` resets the selected stage and the ones after it. The timeline keeps prior evidence.

## Gate a review

The example web profile requires three checks per PR. Use actual commit hashes from the provider and only report evidence you have verified. These sample commands illustrate the contract.

```sh
dailies stage WEB-1 build
dailies pr WEB-1 'team/web#83' review --head "$HEAD_SHA"
dailies review WEB-1 'team/web#83' tests pass --head "$HEAD_SHA" --source ci --evidence "Job 125 passed"
dailies review WEB-1 'team/web#83' accessibility pass --head "$HEAD_SHA" --source human --evidence "Keyboard verified"
dailies review WEB-1 'team/web#83' code-review pass --head "$HEAD_SHA" --source human --evidence "Review 126 approved"
dailies gate WEB-1 --json
dailies stage WEB-1 review
```

Every configured check must pass for every tracked PR except closed ones. Merged PRs still count. Requested changes block approval by default even when the checklist scores 100%. Teams can set `review.block_changes` to `false` for an advisory request. Outstanding review activity remains visible in attention after delivery. At least one eligible PR with a full head is required. The score is the percentage of total weight passed per PR, rounded down. Missing or failed evidence blocks the configured stage and later stages. The final stage also requires all tasks and workflow steps to be complete. The newest matching report wins. Use `dailies pr` with a new head when code changes. This clears current check results and retains old reports in the timeline. No provider polling occurs. These are local assertions and cannot enforce GitHub branch protection or verify a reporter's identity. AI reports use `--source ai` and are advisory only. Dailies makes no AI calls.

## Sessions and attention

```sh
dailies session WEB-1 start editor --agent Codex --repo team/web --skill implementation
dailies note WEB-1 "Ready for review" --agent Codex
dailies session WEB-1 handoff editor --agent Codex --note "Review edge cases"
dailies session WEB-1 start review-1 --agent Claude --from editor
dailies session WEB-1 end review-1 --agent Claude
dailies sessions WEB-1
dailies attention
dailies watch --attention --project Portal
```

Use one open session per user and agent per feature. Session IDs are unique within a feature. Writes by that pair inherit the open session. Session start accepts model, skill, version, repo, branch and worktree. Close tasks and timers before changing sessions. Use `stop` with a reason for interruption or `pulse` for a long session. Optional totals use `--tokens` and `--cost-usd`. Session elapsed time includes pauses and never drives measured effort.

Attention covers failed and stopped attempts, repeated failures, open waits, stale timers and sessions, outstanding handoffs, PR reviews, changes, approval follow-up, gates and idle features. An idle reminder starts after 24 hours. Manual stale detection uses 90 minutes. Elapsed time ends at final delivery. Active work takes precedence over explicit waiting, which includes blocked tasks, PR review and stage waits. Pauses, active work, waiting only and untracked time partition elapsed time. The separate workflow, review and stage totals may overlap.

## Publish a report

```sh
dailies publish GH-52 --demo -o sample.html
dailies publish WEB-1 -o WEB-1.md
dailies publish WEB-1 --template examples/brief.md -o "Shared reports/WEB-1.md" --watch --interval 300
```

Choose a dedicated output path. Each refresh replaces the file atomically. With no flags the process exits after one snapshot. Keep it running with `--watch` for feature changes, `--interval` for periodic updates or both. Stop with Ctrl-C. If the folder is synced by OneDrive, its sharing settings determine the audience. Share only approved fields. Keep the live SQLite file on local storage.

Templates use Python string.Template placeholders. The built-in templates in dailies/status.html and status.md show the fields. Additional fields include $team and $elapsed. Use $$ for a literal dollar. HTML values are escaped for text content. Use trusted templates and keep fields out of scripts, URLs and CSS. No credentials, raw notes, worktree paths or logs are included in the default templates. Titles, project references and task names can still contain sensitive information.

## Write a plugin in any language

```sh
dailies events --after 0 --feature WEB-1
dailies events --follow --kind stage
dailies hook local-review --kind review -- python3 examples/summary.py
dailies record WEB-1 example.build '{"build":42,"status":"passed"}'
```

The public contract is one UTF-8 JSON object per line. Schema `dailies.event.v1` has id (database UUID plus sequence), seq (ordered local integer), at (Unix seconds), feature, project, kind, user, agent, session, origin and data (event-specific fields). User, session and origin may be null. Treat a missing origin as unknown. Ignore unknown fields. A write can produce multiple events. Each event is visible only after commit. Record custom data under a topic with `record`. Arbitrary payloads do not change task or review state.

Read [managed policy and review event fields](docs/hooks.md#follow-managed-reviews) before building a gate consumer.

Hooks run only when explicitly invoked. The supplied executable reads a batch on stdin and inherits the local environment. Run trusted programs only. A named hook starts at the beginning, filters by project, feature and repeated kind, then remembers its last successfully processed batch in the local database. Choose a new name if filters change. Exit zero after processing the entire batch. Nonzero exit or timeout leaves the batch available for retry. Deduplicate by event id because delivery is at least once. Use one worker per name. Default timeout is 30 seconds per batch. One-shot mode stops at the starting high-water mark. For a persistent consumer, put `--follow` before `--` and filter out events emitted by the consumer. Never use a self-triggering loop. No background service starts automatically.
