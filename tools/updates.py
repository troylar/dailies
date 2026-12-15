"""Render repository and offline release notes from the packaged changelog."""

from dailies.changelog import RELEASES, issue_numbers


def updates(handbook):
    prefix = "" if handbook else "docs/"
    warning = "Before trying the preview" if RELEASES[0]["status"] == "Preview" else "Before upgrading"
    lines = [
        "# What’s new in Dailies",
        "",
        "Open **What’s new** in the dashboard or run `dailies changelog --latest` for this build. Search offline with `dailies changelog --search wait`. Add `--json` for the same notes in a script. Neither command opens a database.",
        "",
        f"**{warning}** · Check `dailies info` and [back up your database]({prefix}recovery.md#before-an-upgrade). The first command that opens an older store can upgrade it.",
        "",
    ]
    links = {
        "Offline client board": ("Build a client board", "reports.md#export-a-client-board"),
        "Workflow preview": ("Try a scheme", "teams.md#preview-workflow-schemes"),
        "Background dashboard": ("Manage the server", "web.md#background-dashboard"),
        "Issue filters": ("Filter by status", "web.md#filter-issues-by-status"),
        "Project budgets": ("Set a project limit", "web.md#project-attachment-budgets"),
        "Storage breakdown": ("Inspect database pages", "recovery.md#database-pages"),
        "Profile photos": ("Choose a photo", "web.md#profile-photos"),
        "Hook receipts": ("Check delivery", "hooks.md#delivery-receipts"),
        "Local kits": ("Inspect a kit", "web.md#local-kits"),
        "Dashboard reports": ("Capture a report", "web.md#dashboard-reports"),
        "Saved dashboards": ("Build a dashboard", "web.md#saved-dashboards"),
        "Personal inbox": ("Set quiet hours", "web.md#personal-inbox"),
        "Discussions": ("Discuss local work", "web.md#discussions"),
        "Title corrections": ("Correct a title", "web.md#corrections"),
        "Attachment limits": ("Set file budgets", "web.md#attachment-limits"),
        "Evidence storage": ("Measure space", "web.md#evidence-storage"),
        "File history": ("Review revisions", "web.md#file-history"),
        "Approval simulation": ("Try team rules", "rollouts.md#simulate-permissions"),
        "Local attachments": ("Attach evidence", "web.md#local-attachments"),
        "Issue context": ("Explain an issue", "web.md#issue-context"),
        "Shift receipts": ("Record a local handoff", "web.md#shift-receipts"),
        "Issue dependencies": ("Track dependencies", "hierarchy.md#dependencies"),
        "Storage trends": ("Track daily growth", "recovery.md#daily-growth"),
        "Keyboard navigation": ("Explore milestones", "milestones.md#remaining-task-time"),
        "Milestone estimates": ("Understand remaining task time", "milestones.md#remaining-task-time"),
        "Environment check": ("Compare setup", "assistants.md#compare-user-and-project-setup"),
        "Storage usage": ("Measure local storage", "recovery.md#local-storage"),
        "Watchlists": ("Follow progress", "web.md#watch-a-group-of-issues"),
        "Interrupted timers": ("Recover a timer", "help.md#a-timed-command-was-interrupted"),
        "Withdrawal checkpoint": (
            "Check receipts",
            "recovery.md#check-withdrawal-receipts-before-restoring",
        ),
        "Publisher migration": ("Convert a backup", "recovery.md#offline-conversion"),
        "Folder watcher": ("Follow a folder", "team-dashboard.md#follow-a-progress-folder"),
        "Folder receipt": ("Scan a folder", "team-dashboard.md#receive-a-folder-in-one-pass"),
        "Progress batches": ("Exchange progress", "team-dashboard.md#exchange-progress-batches"),
        "Team checkpoints": ("Keep a checkpoint", "team-dashboard.md#keep-a-checkpoint-across-restarts"),
        "Encrypted team summaries": (
            "Encrypt summaries",
            "team-dashboard.md#encrypt-summaries-for-selected-recipients",
        ),
        "Signed team snapshots": ("Verify publishers", "team-dashboard.md#require-signed-snapshots"),
        "Team conflicts": ("Reconcile snapshots", "team-dashboard.md"),
        "Policy confirmation": ("Review restored rules", "recovery.md#confirm-restored-policies"),
        "Publication pause": ("Review publication", "recovery.md#pause-publication"),
        "Delivery timeline": ("Open the report", "web.md#withdrawing-a-note"),
        "Withdrawal delivery": ("Check delivery", "hooks.md#check-withdrawal-delivery"),
        "Note receipts": ("Use the receipt", "recovery.md#withdraw-a-note"),
        "Decision recovery": ("Verify a revision", "web.md#decision-log"),
        "Note withdrawal": ("Withdraw a note", "recovery.md#withdraw-a-note"),
        "Sensitive content": ("Review screening limits", "recovery.md#sensitive-content"),
        "Recovery interruption": ("Check a restore", "recovery.md#encrypted-backup"),
        "Offline conversion": ("Convert an offline copy", "recovery.md#offline-conversion"),
        "Encrypted backup": ("Restore a protected copy", "recovery.md#encrypted-backup"),
        "Protected workspaces": ("Try an encrypted workspace", "recovery.md#protected-workspaces"),
        "Storage check": ("Inspect storage", "recovery.md#storage-check"),
        "Formatted notes": ("Format a note", "start.md#formatted-notes"),
        "Decision log": ("Find decisions", "web.md#decision-log"),
        "Revision evidence": ("Check revisions", "preflight.md#bind-a-receipt-to-a-pull-request"),
        "Pinned drafts": ("Compare handoffs", "web.md#local-handoff-drafts"),
        "Resume summary": ("Return to an issue", "web.md#resume-summary"),
        "Roadmap order": ("Plan work", "web.md#roadmap-order"),
        "Assistant continuity": ("Inspect tool activity", "assistants.md#track-regular-assistant-sessions"),
        "Private defaults": ("Local identity", "web.md#local-identity"),
        "Delivery planning": ("Define done", "assistants.md#define-done-before-work-starts"),
        "Dashboard refresh": ("Measure web performance", "web.md#web-performance"),
        "Live assistant activity": (
            "Follow regular sessions",
            "assistants.md#track-regular-assistant-sessions",
        ),
        "Skill updates": ("Upgrade assistant skills", "assistants.md#upgrade-assistant-skills"),
        "Sidebar priorities": ("Organize the issue list", "web.md#sidebar-priority"),
        "Issue updates": ("Read the handoff", "web.md#update-sources"),
        "Attention layout": ("Read requests and blockers", "web.md#waiting-on-you"),
        "Upgrade from 0.3": ("Upgrade safely", "recovery.md#upgrade-from-03"),
        "Changelog": ("Browse releases", "web.md#whats-new"),
        "Updates": ("Check for updates", "start.md#check-for-updates"),
        "Assistant guide": ("Understand the evidence", "agents.md#how-much-can-i-trust-the-data"),
        "Project picker": ("Filter your work", "web.md#find-recent-work"),
        "Catch up": ("See what changed", "web.md#since-you-last-looked"),
        "Issue order": ("Find recent work", "web.md#find-recent-work"),
        "Task details": ("Attach evidence", "web.md#task-details"),
        "Waiting on you": ("Track requests", "web.md#waiting-on-you"),
        "Sources": ("Trace an update", "web.md#update-sources"),
        "Native hooks": ("Connect local tools", "assistants.md#native-hooks"),
        "Visual handbook": ("Follow a working day", "working-day.md"),
        "Python support": ("Install Dailies", "start.md#install-dailies"),
        "Demo tour": ("Walk through the sample team", "web.md#explore-the-demo"),
        "Assistant skill": ("Verify your assistant setup", "assistants.md"),
        "Team dashboard": ("Share work with your team", "team-dashboard.md"),
        "Feature hierarchy": ("Organize linked issues", "hierarchy.md"),
        "Preflight": ("Check a branch before pushing", "preflight.md"),
        "Bitbucket Data Center refresh": (
            "Refresh a Data Center change",
            "repository-status.md#refresh-one-bitbucket-data-center-pull-request",
        ),
        "GitHub refresh": (
            "Refresh a GitHub change",
            "repository-status.md#refresh-one-github-pull-request",
        ),
        "Repository evidence": ("Import repository observations", "repository-status.md"),
        "Workflow forecast": ("Read remaining effort", "web.md#estimate-remaining-effort"),
        "Agent activity": ("Read workflow timings", "web.md#follow-agent-activity"),
        "Web view": ("Launch the web view", "web.md"),
        "Portfolio and briefing": ("Explore your projects", "web.md#explore-the-demo"),
        "Setup": ("Connect an assistant", "assistants.md"),
        "Sessions": ("Hand off an issue", "assistants.md#switch-assistants"),
        "History": ("Read a work history", "changelog.md#what-changed-on-one-issue"),
        "Team policy": ("Try a rollback", "policies.md"),
        "Upgrade": ("Practice recovery", "recovery.md"),
        "Milestones": ("Plan a milestone", "milestones.md"),
        "Review": ("Check a review", "teams.md"),
    }
    for release in RELEASES:
        lines.extend(
            [
                f"## {release['version']} · {release['status']}",
                "",
                f"**{release['title']}** · {release['date']}",
                "",
            ]
        )
        for label, detail, command in release["changes"]:
            references = " · ".join(
                f"[#{number}](https://github.com/troylar/dailies/issues/{number})"
                for number in issue_numbers(release, label)
            )
            action, path = links[label]
            lines.extend(
                [
                    f"### {label}",
                    "",
                    detail,
                    "",
                    f"`{command}`",
                    "",
                    f"[{action}]({prefix}{path}) · {references}",
                    "",
                ]
            )
    lines.extend(
        [
            "## Release verification",
            "",
            "Release checks [compare archive file lists](https://github.com/troylar/dailies/issues/20) and [recognize explicit issue references](https://github.com/troylar/dailies/issues/21). The [generated guide](https://github.com/troylar/dailies/issues/24) follows the release status.",
            "",
            f"[How releases are tested and published]({prefix}releases.md) · [Git tags](https://github.com/troylar/dailies/tags) · [CI #12](https://github.com/troylar/dailies/issues/12) · [Versioning #13](https://github.com/troylar/dailies/issues/13) · [Publishing #14](https://github.com/troylar/dailies/issues/14)",
            "",
            "## In the terminal",
            "",
            f"[![Release notes with version, status, linked issues and example commands]({prefix}images/release.png)]({prefix}images/release.png)",
            "",
            "## What changed on one issue?",
            "",
            "Use `dailies changelog APP-42 --limit 6` for recent work in local time. Task events include the task number and expose it as `task_id` in JSON. The newest entry comes first. Use `dailies timeline APP-42` for every event, including heartbeats.",
            "",
            "Try the in-memory example. Riley started unit tests after the implementation stage was confirmed. Six tasks are complete. Four remain.",
            "",
            "<!-- walkthrough -->",
            "```sh",
            "dailies changelog --latest",
            "dailies changelog --search wait",
            "dailies changelog GH-52 --demo --limit 6",
            "```",
            "",
            f"[![Six recent changes for GH-52 from a draft PR to running tests]({prefix}images/changes.png)]({prefix}images/changes.png)",
            "",
        ]
    )
    return "\n".join(lines)
