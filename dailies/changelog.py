"""Offline release notes and a short, human-readable issue history."""

import json
import sys
import textwrap
from datetime import datetime
from itertools import islice

from . import display, welcome
from .dashboard import ESC, cell, ink, row
from .tracker import require

RELEASES = [
    dict(
        version="0.4.0",
        status="Released",
        title="A live view of your work",
        issues={
            "Web view": 28,
            "Portfolio and briefing": 30,
            "Agent activity": 32,
            "Workflow forecast": 34,
            "Repository evidence": 36,
            "GitHub refresh": 38,
            "Bitbucket Data Center refresh": 41,
            "Preflight": 43,
            "Feature hierarchy": 45,
            "Team dashboard": 46,
            "Demo tour": 5,
            "Assistant skill": 4,
            "Python support": 50,
            "Visual handbook": 51,
        },
        fixes={"Assistant skill": [17], "Demo tour": [53], "Python support": [55]},
        changes=[
            (
                "Demo tour",
                "Follow a Portal pilot and a Dispatch release from planning to delivery. Export a standalone HTML demo that opens offline.",
                "dailies web --demo",
            ),
            (
                "Assistant skill",
                "Guide an assistant through nested work, local checks, repository observations and handoffs. Ctrl+C preserves the assistant’s exit status.",
                "dailies init --all --dry-run",
            ),
            (
                "Visual handbook",
                "Follow a working day from a fresh plan through timed tests, review evidence and handoff. Compare the preview and published features.",
                "dailies web --demo",
            ),
            (
                "Python support",
                "Use Python 3.11 or later. If your virtual environment uses an older Python, create a new one before installing.",
                "python3 --version",
            ),
            (
                "Web view",
                "Search projects and follow an issue’s progress, tasks and timeline in your browser.",
                "dailies web --demo",
            ),
            (
                "Portfolio and briefing",
                "Explore approved milestones and nested tasks across issues. Copy the day’s progress in light or dark mode.",
                "dailies web --demo",
            ),
            (
                "Agent activity",
                "Compare reported workflow timings across issues and inspect individual attempts.",
                "dailies web --demo",
            ),
            (
                "Workflow forecast",
                "See remaining active workflow effort from ten comparable runs, with the evidence and reasons to withhold.",
                "dailies web --demo",
            ),
            (
                "Repository evidence",
                "Import revision-specific pull request, review, and check observations from a local file.",
                "dailies web --demo",
            ),
            (
                "GitHub refresh",
                "Read one GitHub pull request and record its source, target and check runs locally.",
                "dailies repo APP-42 --github 'example/portal#14'",
            ),
            (
                "Bitbucket Data Center refresh",
                "Read a Data Center pull request from a configured HTTPS instance and record its state and revisions.",
                "dailies repo APP-42 --bitbucket-dc 'PROJ/portal#14'",
            ),
            (
                "Preflight",
                "See the team’s required checks before pushing, including changed line coverage, repository coverage and test results.",
                "dailies preflight APP-42 --json",
            ),
            (
                "Feature hierarchy",
                "Group issues and subfeatures across projects. Roll up completed and remaining tasks into a local or tracker-linked feature.",
                "dailies hierarchy APP-42 --under FEATURE-1",
            ),
            (
                "Team dashboard",
                "Publish selected projects to a synced folder and follow combined feature progress, contributors and blockers.",
                "dailies web --demo",
            ),
        ],
    ),
    dict(
        version="0.3.0",
        status="Released",
        title="One issue, five coding assistants",
        issues={"Setup": 5, "Sessions": 4, "History": 6, "Team policy": 9, "Upgrade": 9},
        fixes={"Sessions": [17, 19], "History": [22], "Team policy": [18, 23], "Upgrade": [16]},
        changes=[
            (
                "Setup",
                "Choose Claude Code, OpenCode, Codex, Kiro or GitHub Copilot. Review the files Dailies will add before you confirm.",
                "dailies init",
            ),
            (
                "Sessions",
                "Assistants can handle Ctrl+C and keep running. Retry the same handoff if the assistant fails to start.",
                "dailies run APP-42 codex",
            ),
            (
                "History",
                "Task IDs distinguish checks with the same name in the terminal and JSON history.",
                "dailies changelog GH-52 --demo",
            ),
            (
                "Team policy",
                "See the active rollout in delivery defaults. Missing workflows stay on hold when rules are reissued.",
                "dailies policy --help",
            ),
            (
                "Upgrade",
                "Back up before upgrading to schema 5. Restore rebuilds summaries and requires fresh review evidence for managed work.",
                "dailies backup before.db",
            ),
        ],
    ),
    dict(
        version="0.2.0",
        status="Released",
        title="Follow a milestone across issues",
        issues={"Milestones": 10, "Review": 10},
        changes=[
            (
                "Milestones",
                "Review a YAML plan and see the tasks behind each outcome. Track open work even when it has no milestone.",
                "dailies milestones watch --demo",
            ),
            (
                "Review",
                "See unresolved change requests after delivery. Inspect your database version and path before upgrading.",
                "dailies info",
            ),
        ],
    ),
]


def register(sub, clean):
    cmd = sub.add_parser("changelog", help="Read release notes or recent changes on one feature")
    cmd.add_argument("key", nargs="?", type=clean, metavar="FEATURE")
    cmd.add_argument("--demo", action="store_true", help="use the sample feature in memory")
    cmd.add_argument("--limit", type=int, default=12, help="recent issue events to show")
    cmd.add_argument("--json", action="store_true")


def issue_numbers(release, label):
    return [release["issues"][label], *release.get("fixes", {}).get(label, [])]


def release_lines(size):
    lines = welcome.heading("What’s new", "Release notes", size)
    for release in RELEASES:
        lines += [
            "",
            row(ink(release["version"], "mint", True), ink(release["status"].upper(), "peach"), size),
            ink("─" * size, "rule"),
        ]
        lines.extend(ink(part, "ink", True) for part in welcome.wrapped(release["title"], size))
        for label, detail, command in release["changes"]:
            lines += [""]
            parts = welcome.wrapped(detail, size - 14)
            ref = " ".join(f"#{number}" for number in issue_numbers(release, label))
            for i, part in enumerate(parts):
                lines.append(ink(f"{label if not i else '':<14}", "sky", True) + part)
            lines.extend(
                (" " * 14 if i else ink(f"{ref:<14}", "muted")) + ink(part, "mint")
                for i, part in enumerate(welcome.wrapped(command, size - 14))
            )
    return welcome.frame(lines, size)


def entry(f, e):
    kind = e["kind"]
    labels = {
        "add": "Added",
        "start": "Started",
        "wait": "Blocked",
        "done": "Finished",
        "result": "Test",
        "drop": "Removed",
        "reopen": "Reopened",
        "pause": "Paused",
        "note": "Note",
    }
    text = (
        display.event_detail({k: v for k, v in e.items() if k != "session"}).removeprefix(kind).strip()
        or kind
    )
    raw_kind = kind
    if kind in labels:
        name = f"#{e['id']} {f.tasks[e['id']].name}" if e.get("id") else ""
        text = " · ".join(s for s in (name, e.get("outcome"), e.get("detail")) if s)
        kind = labels[kind]
    elif kind == "session":
        kind = e["action"].title()
        text = " · ".join(s for s in (e["session"], e.get("detail")) if s)
    elif kind in ("begin", "end"):
        tasks = ", ".join(f"#{i}" for i in e.get("tasks", []))
        text = " · ".join(s for s in (e["name"], e["lane"], tasks, e.get("detail")) if s)
        kind = {"ok": "Step passed", "failed": "Step failed", "stopped": "Stopped"}.get(
            e.get("outcome"), "Step started"
        )
    elif kind == "stage" and "decision" in e:
        text += f" · local review under rollout {e['decision']['rollout']}"
    item = dict(at=e["at"], kind=raw_kind, label=kind, actor=display.identity(e), text=text)
    if raw_kind in labels and e.get("id"):
        item["task_id"] = e["id"]
    return item


def history(f, limit):
    require(f.key, "Unknown feature. Use dailies list.")
    require(1 <= limit <= 1000, "Choose --limit from 1 to 1000.")
    events = (e for e in reversed(f.events) if e["kind"] != "pulse" and e.get("action") != "pulse")
    done, total = f.counts()
    return dict(
        key=f.key,
        title=f.title,
        project=f.project,
        done=done,
        total=total,
        delivery=f.delivery.summary(),
        entries=[entry(f, e) for e in islice(events, limit)],
    )


def issue_lines(data, size):
    lines = welcome.heading(data["key"], data["project"], size)
    stage = data["delivery"]
    next_step = (
        "Delivered" if stage["finished"] else "Next · " + stage["next"] if stage["next"] else "No stages"
    )
    lines += [
        "",
        ink(cell(data["title"], size), "ink", True),
        row(ink(f"{data['done']} / {data['total']} tasks", "mint"), ink(next_step, "peach"), size),
    ]
    day = None
    for item in data["entries"]:
        stamp = datetime.fromtimestamp(item["at"])
        if stamp.date() != day:
            day = stamp.date()
            lines += ["", ink(row(day.isoformat(), "─" * max(0, size - 12), size), "sky")]
        tone = {
            "Finished": "mint",
            "Step passed": "mint",
            "Blocked": "peach",
            "Step failed": "rose",
            "stage": "mint",
        }.get(item["label"], "violet")
        left = ink(stamp.strftime("%H:%M"), "muted") + "  " + ink(item["label"].upper(), tone, True)
        lines.append(row(left, ink(item["actor"], "muted"), size))
        lines.extend("       " + part for part in textwrap.wrap(item["text"], size - 7))
    return welcome.frame(lines, size)


def show(as_json, feature=None, limit=12):
    data = history(feature, limit) if feature else {"releases": RELEASES}
    if as_json:
        print(json.dumps(data, ensure_ascii=False))
        return
    size = max(48, welcome.columns()) if not sys.stdout.isatty() else welcome.columns()
    lines = issue_lines(data, size) if feature else release_lines(size)
    if not sys.stdout.isatty():
        lines = [ESC.sub("", line).rstrip() for line in lines]
    welcome.print_lines(lines)
