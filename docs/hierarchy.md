# Feature hierarchy

In **Related issues**, see how a feature breaks down into issues and subfeatures. Each issue has its own plan, evidence and activity. The parent shows all completed and remaining tasks beneath it, including its own tasks. A child can belong to a different project or repository.

[![Dailies shows a Jira-linked feature with issues and subfeatures](images/web-hierarchy.png)](images/web-hierarchy.png)

## Group your issues

Create the parent using any local key. If a Jira or GitHub issue serves as the feature, attach its link to the local record.

```sh
dailies plan PORTAL-200 "Self-service access" --project Platform \
  --ref https://jira.example.org/browse/PORTAL-200
dailies plan AUTH-SLICE "Authentication and recovery" --project Platform
dailies plan SEC-18 "Validate audit evidence" --project Security \
  --ref https://github.com/example/security/issues/18
dailies hierarchy AUTH-SLICE --under PORTAL-200
dailies hierarchy SEC-18 --under AUTH-SLICE
dailies hierarchy PORTAL-200 --json
```

External references provide traceability. Use the same local record when several external references represent one piece of work. Task progress comes from Dailies records. Report the actual work through the CLI or an integration.

An issue has one immediate parent, and subfeatures can have their own subfeatures. A child moves when you assign it to a different parent. Use `dailies hierarchy SEC-18 --detach` to make an item top-level again. Dailies keeps the issue’s tasks and history through both operations and rejects a parent link that would create a cycle.

Open an item, choose **Full** and select **Related issues** to see its parent, linked tracker references and direct children. Select any child to continue down the tree. The CLI lists direct children a page at a time with `--limit` and `--offset`. The total always includes all descendants. For approved groupings of specific tasks across issues, use [project milestones](milestones.md).

The preview uses SQLite schema 6 for indexing parent relationships. The first writer upgrades an existing database. [Back up your database](recovery.md#before-an-upgrade) and update the clients using it together.

## Dependencies

Use a dependency when an issue needs a result from another issue. Keep both plans independent. For example, suppose the support team must approve a pilot before it launches.

```sh
dailies plan PILOT "Launch the pilot" --project Portal
dailies plan SUPPORT "Prepare coverage" --project Operations
dailies depends PILOT --add local:SUPPORT --condition "Confirm weekend staffing"
dailies depends PILOT --add https://jira.example.org/browse/OPS-41 --condition "Approve escalation hours"
dailies depends PILOT --add example/security#18 --condition "Verify audit evidence"
dailies depends SUPPORT
dailies depends PILOT --json
```

Open **Related issues** on PILOT to see **Depends on**. Open SUPPORT to see **Blocks**. Follow a local key to inspect its issue. A dependency never adds tasks to the parent totals, starts timers, clears a wait or closes an issue. Recording the condition is separate from verifying it.

Use `local:KEY` for an existing local issue. A GitHub issue URL or shorthand, a full Jira browse URL or an agreed `dailies:slug` can precede the other team's report. A bare tracker number or title cannot establish identity. Use `dailies link SUPPORT https://jira.example.org/browse/OPS-41` only if SUPPORT actually represents that issue.

If two saved references later resolve to the same local issue, **Depends on** shows one issue with all recorded conditions. A dispute across those references stays visible. Remove a condition using its original reference. JSON keeps the first `target` and `condition` and includes a `requirements` list for grouped references.

To consult existing team reports, choose an authorized folder explicitly with `dailies depends PILOT --team-folder DIR` or `dailies web --team-folder DIR`. This reads existing summary files. Dependency conditions stay in your local history and are excluded from team summaries. Avoid private content in the condition. This feature adds no network exchange or verification of a publisher's identity.

- **Ambiguous team report ignored** means a shared report has several possible identities. If a reference identifies exactly one local issue, Dailies still groups its conditions and shows any local cycle. The warning names the affected reference (`ambiguous_refs` in JSON). Check the publisher’s references before relying on that report.
- **Unresolved** means no qualifying match. **Ambiguous** means the identity needs review. Use a specific local key after checking the intended issue.
- **Reported** shows one set of counts even when several reports agree. **Disputed** means reports differ. **Stale** flags reports older than 24 hours. When the folder has warnings, remote results are withheld.
- A direct cycle is rejected. A later tracker link can reveal a cycle that was previously invisible. Review the chain and remove the incorrect edge with `dailies depends PILOT --remove local:SUPPORT`. Removal preserves the history.
- Each issue supports 24 direct requirements. Page through downstream issues with `--offset 24`. The inverse list covers local dependents only.

## Trace a dependency

Which teams need an API change before they can launch? Open **Related issues** on the API issue and look under **Blocks**. The count covers every local project, even if a list is filtered. It includes completed issues. A link records a requirement. Check its condition before assuming someone is still waiting.

For example, the mobile and web apps both use the API. The release needs both apps.

```sh
dailies plan API "Publish the contract" --project Platform
dailies plan MOBILE "Update the mobile client" --project Mobile
dailies plan WEB "Update the web client" --project Web
dailies plan RELEASE "Launch both clients" --project Delivery
dailies add MOBILE "Read the new response"
dailies add MOBILE "Verify the error screen"
dailies done MOBILE 1
dailies depends MOBILE --add local:API --condition "Confirm the response format"
dailies depends WEB --add local:API --condition "Confirm the response format"
dailies depends RELEASE --add local:MOBILE --condition "Verify mobile"
dailies depends RELEASE --add local:WEB --condition "Verify web"
dailies depends API
```

Expect **2 direct** and **1 indirect**. RELEASE counts once. Each row shows that issue’s own task progress and what it needs from the next issue on the displayed path.

| Dependent | Tasks | Needs from | Condition |
| --- | --- | --- | --- |
| MOBILE | 1 of 2 done | API | Confirm the response format |
| WEB | No tasks planned | API | Confirm the response format |
| RELEASE | No tasks planned | MOBILE | Verify mobile |

Select **MOBILE** beside **2 links via** to follow one shortest path back toward API. When paths tie, Dailies chooses the next issue by key. Open RELEASE to see both conditions. If its MOBILE link is removed, the path changes to WEB and the displayed requirement becomes **Verify web**. A finished task plan cannot confirm a requirement was met.

The list shows 24 issues per page in order of distance, then key. Use **More issues** or `dailies depends API --offset 24` for the next page. In JSON, `count` and `blocks` cover direct dependents. `impact.total` includes direct and indirect dependents. Each entry in `impact.items` includes its project, title, distance, next key toward the prerequisite (`via`) and whether it shares a cycle with the selected issue. The `done` and `total` counts belong to that dependent. Its `conditions` list contains all requirements that map uniquely to `via`, including references that later resolved to the same issue. These conditions stay local.

Only references with one local match extend a path. Ambiguous references and remote reports cannot add inferred links. The selected issue never counts itself. Review a **Cycle** before using its path to plan work.

### Which issues are waiting on each other?

Suppose WEB and MOBILE both need the API. Later, a tracker link reveals that each client needs the other to go first. **Issues in cycles · 2** counts WEB and MOBILE once each across all pages. API sits outside the loop. RELEASE depends on those clients but does not participate in their loop either.

- Follow **Separate cycle via MOBILE** on WEB to inspect MOBILE’s requirements. From MOBILE, WEB now reads **Cycle with selected issue via MOBILE**.
- **Self-reference** means an issue points to itself. Check the tracker mapping before changing the plan.
- If the current page has no affected rows, choose **Show first cycle** or use the offset printed by `dailies depends API`.

In JSON, `impact.cycle_members` excludes the selected issue. `impact.first_cycle_offset` is the first affected page’s offset, or `null` when none qualify. A row’s `cycle_via` identifies one prerequisite in its loop, or `null` outside a loop. The `cycle` flag still means the row shares a loop with the selected issue. Follow `via` for the path back to API and `cycle_via` to investigate the loop.

### Link tasks to a requirement

Suppose only the error screen needs the new API response. In the example above, task 2 belongs to MOBILE. Point the existing requirement at that task, then inspect either end.

```sh
dailies depends MOBILE --set-tasks local:API --task 2
dailies depends MOBILE
dailies depends API
```

In **Related issues**, open MOBILE → **Depends on** or API → **Blocks**. Look for **#2 · Verify the error screen** under **Confirm the response format**. If someone records a wait on that task, both views show when it began and who was asked, if known. Linking a task leaves its timer and status alone. Completing it does not confirm the API contract.

- On a new requirement, append `--task 1 --task 2` to the `--add` command. Choose up to 24 distinct leaf tasks on the issue that needs the change. Omit the flags for the whole issue.
- Replace the full selection with `--set-tasks local:API --task 1 --task 2`. A later scope change can turn a selected task into a group or remove it from scope. Its original ID stays visible until you change the selection.
- Use `dailies depends MOBILE --set-tasks local:API --whole-issue` to keep the condition and clear the task selection. Use `--remove local:API` to remove the requirement itself.

With `--json`, inspect `requirements[].tasks` on entries in `needs` or `impact.items` when present. An empty task list means the whole issue. If two tracker references resolve to the same issue, each keeps its own condition and selection. For indirect paths, tasks refer to the requirement on the displayed link to `via`.

Task selections stay local and are excluded from team snapshots. Use the same preview for all writers to a local store. Older versions can omit the selection when rewriting summaries or editing dependencies.

### Review a changed handoff

If Sam asks Maya to verify task 1, then moves the API requirement to task 2, the handoff comparison shows **Dependencies changed**. Maya must review the revised scope. A new pin alone cannot authorize the old request. Sam can cancel the open request and use the cancellation receipt to request verification again. If the scope changes after Maya returns the work, Maya must return it again before Sam acknowledges it.

Pins without task selections keep their original format. If you used the experimental dev22 build to pin a plan with a task selection, renew that handoff under dev23. The old pin did not identify the selected tasks.
