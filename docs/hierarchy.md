# Feature hierarchy

In **Hierarchy**, see how a feature breaks down into issues and subfeatures. Each issue has its own plan, evidence and activity. The parent shows all completed and remaining tasks beneath it, including its own tasks. A child can belong to a different project or repository.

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

Open an item’s **Hierarchy** tab to see its parent, linked tracker references and direct children. Select any child to continue down the tree. The CLI lists direct children a page at a time with `--limit` and `--offset`. The total always includes all descendants. For approved groupings of specific tasks across issues, use [project milestones](milestones.md).

The preview uses SQLite schema 6 for indexing parent relationships. The first writer upgrades an existing database. [Back up your database](recovery.md#before-an-upgrade) and update the clients using it together.
