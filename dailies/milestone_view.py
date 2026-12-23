"""Terminal projection of a project plan, shared by snapshots and live views."""

import json
import os
import select
import shutil
import sys

from .dashboard import bar, cell, ink, row, surface
from .display import clock, duration, span
from .tracker import require

SHOWN_ADDED = 10  # New tasks listed under a draft. JSON lists all of them.


def rate(group):
    return f"{group['percent']}%" if group["percent"] is not None else "—"


def scope_notice(group):
    changes = group["scope_changes"]
    count = sum(len(change["successors"]) for change in changes)
    return (
        f"Scope changed · {len(changes)} retired · review {count} successor tasks"
        if count
        else f"Scope changed · {len(changes)} retired · review the plan"
    )


def tasks(count):
    return f"{count} task" + ("" if count == 1 else "s")


def added_notice(group, since="approval"):
    return f"{tasks(group['added'])} added since {since}"


def unclear_notice(report):
    count = report["unclear"]
    return (
        f"{count} new {'task fits' if count == 1 else 'tasks fit'} more than one milestone. "
        "Choose in the next plan."
    )


def groups(report):
    return report["milestones"] + ([report["unassigned"]] if report["unassigned"]["total"] else [])


def effort(f):
    if f["scope_changed"]:
        return "Review changed scope before estimating"
    if f["unplanned"]:
        return f"No estimate · {f['unplanned']} issues without tasks"
    if f["serial"]:
        if f["unfinished"] == 1:
            return f"Task time · {span(f['serial'])}"
        return f"Task time · {span(f['serial'])} sequential · {span(f['parallel'])} fully parallel"
    reasons = " · ".join(f"{reason} × {count}" for reason, count in f["gaps"].items())
    return f"No estimate · {reasons}" if reasons else "No remaining planned tasks"


def heading(report):
    t = report["totals"]
    return (
        f"{report['project']}   ·   {t['done']}/{t['total']} done   ·   {rate(t)}"
        f"   ·   {t['left']} left   ·   {t['blocked']} blocked"
    )


def day_line(report):
    day = report["today"]
    return (
        f"Today   {day['opening']} open at start   +{day['added']} added   "
        f"−{day['removed']} removed   +{day['reopened']} reopened   "
        f"−{day['finished']} finished   →   {day['remaining']} left"
    )


def task_label(t, now):
    status = t["status"]
    who = " / ".join(dict.fromkeys(x for x in (t["user"], t["agent"]) if x))
    if status in ("active", "waiting", "failed", "stale", "suspended"):
        who += (" · " if who else "") + duration(max(0, now - t["since"]))
    if status in ("waiting", "failed") and t["detail"]:
        who = t["detail"] + " · " + who
    return who


def release_summary(report: dict, releases: list[str], as_json: bool, **options) -> None:
    from .milestones import roadmap

    summary = roadmap(report, releases, **options)
    if as_json:
        print(json.dumps(dict(project=report["project"], approved=report["approved"], roadmap=summary)))
        return
    print(report["project"], "· Release roadmap ·", rate(summary))
    if summary["missing"] or summary["changed"]:
        print(
            "Review scope · missing or changed milestones:",
            ", ".join(summary["missing"] + summary["changed"]),
        )
    print(
        f"{summary['done']} of {summary['total']} known tasks done · {summary['left']} left · {summary['blocked']} blocked"
    )
    print(
        f"{summary['finished_today']} finished today · {summary['active']} active · {summary['stale']} stale"
    )
    delivery = summary["delivery"]
    if delivery["issues"] and delivery["issues"] == delivery["unplanned"]:
        print(f"Delivery unknown · {delivery['issues']} without stages")
    elif delivery["issues"]:
        print(
            f"{delivery['delivered']} of {delivery['issues']} issues delivered · "
            f"{delivery['pending']} with stages left · {delivery['unplanned']} unknown (no stages)"
        )
    else:
        print("No issues in current scope")
    if tasks := summary.get("remaining_page"):
        print(f"Remaining tasks · {tasks['count']} left · Page {tasks['page']} of {tasks['pages']}")
        for item in tasks["items"]:
            print(
                f"  {item['milestone_name']} · {item['key']} #{item['task']} · {item['status']} · {item['name']}"
            )
    if section := summary.get("delivery_page"):
        label = {"unknown": "No stages", "pending": "Pending", "delivered": "Delivered"}[section["filter"]]
        print(f"{label} · {section['count']} issues · Page {section['page']} of {section['pages']}")
        for item in section["items"]:
            print(f"  {item['key']} · {item['title']} · {item['done']}/{item['total']} selected tasks done")
        print("Check the whole issue with dailies delivery KEY.")
    selected = set(summary["included"])
    for group in report["milestones"]:
        if group["id"] in selected:
            blocked = f" · {group['blocked']} blocked" if group["blocked"] else ""
            print(f"  {group['name']} [{group['id']}] · {group['done']}/{group['total']}{blocked}")
    print("Based on recorded stages. Verify release approval separately.")


def selected(report, uid, as_json):
    """Report one outcome without mixing in the broader project totals."""
    group = next((g for g in report["milestones"] if g["id"] == uid), None)
    if uid == "unassigned":
        group = report["unassigned"]
    require(group is not None, "Unknown milestone. Run dailies milestones show PROJECT to see the IDs.")
    context = {k: report[k] for k in ("project", "approved", "base", "at")}
    if as_json:
        print(json.dumps(dict(context, milestone=group), ensure_ascii=False))
        return
    print(report["project"], "· Approved plan", report["approved"] or "none")
    print_group(group, report["at"])
    print("\nOpen an issue with dailies show KEY.")


def print_group(group, now, since="approval"):
    print(
        f"\n{group['name']}  [{group['id'] or 'unassigned'}]   {group['done']}/{group['total']}   "
        f"{rate(group)}   ·   {group['blocked']} blocked"
    )
    print(" ", group["goal"])
    print(" ", effort(group["forecast"]))
    if group["added"]:
        print(" ", added_notice(group, since))
    if group["scope_changes"]:
        print(" ", scope_notice(group))
        for ref in group["scope_changes"]:
            children = ", ".join(f"#{i}" for i in ref["successors"])
            detail = " → " + children if children else ""
            print(f"  {ref['feature']} #{ref['task']} {ref['reason']}{detail}")
    for t in group["tasks"]:
        print(
            f"  {t['feature']} #{t['task']}   {t['status']:<10} {t['name']}   {task_label(t, now)}".rstrip()
        )


def review_notes(report: dict) -> None:
    """Show what happened to the work after a draft was written."""
    if report["stale_reason"]:
        print(" ", report["stale_reason"])
    added = report["added_since_draft"]
    if not added:
        return
    note = "" if report["applied"] or report["stale_reason"] else ". You can still approve it"
    print(f"  {tasks(len(added))} added since this draft was written{note}")
    names = {g["id"]: g["name"] for g in report["milestones"]}
    for item in added[:SHOWN_ADDED]:
        place = f"counts in {names[item['milestone']]}" if item["milestone"] else "stays unassigned"
        print(f"    {item['feature']} #{item['task']} {item['name']} · {place}")
    if len(added) > SHOWN_ADDED:
        print(f"    and {len(added) - SHOWN_ADDED} more. Use --json to list all of them.")


def snapshot(report, as_json=False):
    if as_json:
        print(json.dumps(report, ensure_ascii=False))
        return
    if "history" in report:
        for r in report["history"]:
            approval = (
                "approved by " + r["approver"] + " " + clock(r["approved"], "%Y-%m-%d %H:%M")
                if r["approved"] is not None
                else "unapplied"
            )
            print(r["draft"], clock(r["created"], "%Y-%m-%d %H:%M"), r["author"], r["agent"], approval)
        return
    print(heading(report))
    print(day_line(report))
    print(effort(report["forecast"]))
    print("Assumes uninterrupted work. Excludes future waits and delivery.")
    print("Approved plan", report["approved"] or "none", " · base", report["base"].rsplit("/", 1)[0])
    if "draft" in report:
        state = "Applied" if report["applied"] else "STALE draft" if report["stale_draft"] else "Proposed"
        print(state, report["draft"])
        changes = report["changes"]
        if changes["order"] is not None:
            print("  order", " → ".join(changes["order"]) or "(empty)")
        for k in ("created", "removed"):
            for uid in changes[k]:
                print(" ", k, uid)
        for change in changes["edited"]:
            print(
                "  edited",
                change["id"],
                "· previously",
                change["before"]["name"],
                "·",
                change["before"]["goal"],
            )
        for move in changes["moves"]:
            print(
                f"  {move['feature']} #{move['task']}   {move['from'] or 'unassigned'} → {move['to'] or 'unassigned'}"
            )
        review_notes(report)
    since = "this draft" if report.get("applied") is False else "approval"
    for group in groups(report):
        print_group(group, report["at"], since)
    if report["unclear"]:
        print("\n" + unclear_notice(report))
    if not report["milestones"]:
        print("No milestones. Export a plan and add your first milestone.")


def screen(report, w, h, index=0, offset=0):
    """Keep the selected milestone and its open work visible on short terminals."""
    items = groups(report)
    if not items:
        items = [report["unassigned"]]
    index = index % len(items)
    selected = items[index]
    n = max(8, w - 4)
    rows = []

    def add(text="", bg="base"):
        rows.append(surface("  " + text, w, bg))

    add(
        row(
            ink("▂▄▆ DAILIES  /  Milestones", "mint", True),
            ink((report["approved"] or "No plan") + "   " + clock(report["at"]), "text"),
            n,
        ),
        "surface",
    )
    add(ink(heading(report), "ink", True))
    day = report["today"]
    summary = (
        day_line(report)
        if n >= 90
        else f"Today   {day['opening']} start   +{day['added']} scope   {day['finished']} finished   {day['remaining']} left"
    )
    add(ink(summary, "muted"))
    add()
    visible = max(1, min(8, (h - 10) // 2))
    start = min(max(0, index - visible // 2), max(0, len(items) - visible))
    for i, g in enumerate(items[start : start + visible], start):
        color = "mint" if i == index else "text"
        status = (
            f"{g['blocked']} blocked"
            if g["blocked"]
            else f"{g['left']} left"
            if g["left"]
            else "Tasks done"
            if g["total"]
            else "No scope"
        )
        extra = ink(f"  {status:>12}", "rose" if g["blocked"] else "muted") if n >= 60 else ""
        progress = bar(g["done"], g["total"], min(30, n // 4)) + "  " if n >= 60 else ""
        detail = progress + ink(f"{g['done']}/{g['total']}   {rate(g):>4}", color, True) + extra
        if g["scope_changes"]:
            detail = ink("Scope changed", "peach", True)
        add(
            row(ink(("› " if i == index else "  ") + g["name"], color, i == index), detail, n),
            "surface" if i == index else "base",
        )
    add()
    activity = f"{selected['finished_today']} finished today  ·  {selected['active']} active  ·  {index + 1}/{len(items)}"
    add(
        row(
            ink(selected["name"], "ink", True),
            ink(activity if n >= 64 else f"{index + 1}/{len(items)}", "muted"),
            n,
        )
    )
    add(ink(selected["goal"], "sky"))
    add(ink(effort(selected["forecast"]), "muted"))
    if selected["added"]:
        add(ink(added_notice(selected), "muted"))
    if selected["scope_changes"]:
        add(ink(scope_notice(selected), "peach"))
    add(ink("─" * n, "rule"))
    tasks = sorted(selected["tasks"], key=lambda t: t["status"] == "done")
    room = max(0, h - len(rows) - 1)
    offset = max(0, min(offset, len(tasks) - max(1, room)))
    for t in tasks[offset : offset + room]:
        state = t["status"]
        color = {
            "done": "mint",
            "active": "peach",
            "waiting": "rose",
            "failed": "rose",
            "stale": "rose",
        }.get(state, "muted")
        prefix = ink(f"{state.upper():<10} ", color, True) + ink(f"{t['feature']} #{t['task']}  ", "sky")
        who = cell(ink(task_label(t, report["at"]), "muted"), min(54, n // 2), True) if n >= 76 else ""
        add(row(prefix + ink(t["name"], "ink"), who, n), "hot" if state == "active" else "base")
    if not tasks:
        add(ink("No tasks assigned.", "muted"))
    while len(rows) < h - 1:
        add()
    rows = rows[: max(0, h - 1)]
    footer = f"Tab next  ·  j/k scroll  ·  q quit    {offset + 1 if tasks else 0}–{min(len(tasks), offset + room)} of {len(tasks)} tasks"
    if report["retired"]:
        footer += f"   ·   {len(report['retired'])} retired"
    if report["unclear"]:
        footer += f"   ·   {report['unclear']} to place"
    add(ink(footer, "mint"), "surface")
    return rows, offset


def navigate(key, index, offset):
    """Return the requested milestone and first visible task for one keypress."""
    if key in (b"\t", b"\x1b[C", b"\x1b[D"):
        return index + (-1 if key == b"\x1b[D" else 1), 0
    if key in (b"j", b"\x1b[B"):
        return index, offset + 1
    if key in (b"k", b"\x1b[A"):
        return index, max(0, offset - 1)
    return index, offset


def watch(project):
    if sys.platform == "win32" or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return snapshot(project.run())
    import termios
    import tty

    fd = sys.stdin.fileno()
    previous = termios.tcgetattr(fd)
    index = None
    offset = 0
    stamp = None
    last_lines = []
    try:
        tty.setcbreak(fd)
        sys.stdout.write("\033[?1049h\033[?25l")
        while True:
            # Read the generation before the snapshot so a concurrent write triggers another frame.
            current = (
                project.db.execute("PRAGMA data_version").fetchone()[0],
                int(project.store.clock() // 60),
            )
            if current != stamp:
                report = project.run()
                if index is None:
                    index = next((i for i, g in enumerate(groups(report)) if g["left"]), 0)
                stamp = current
            report["at"] = project.store.clock()
            w, h = shutil.get_terminal_size()
            lines, offset = screen(report, max(10, w - 1), max(2, h), index, offset)
            sys.stdout.write(
                "".join(
                    f"\033[{y + 1};1H{line}\033[K"
                    for y, line in enumerate(lines)
                    if y >= len(last_lines) or last_lines[y] != line
                )
            )
            last_lines = lines
            sys.stdout.flush()
            if not select.select([fd], [], [], 0.5)[0]:
                continue
            key = os.read(fd, 16)
            if key in (b"q", b"Q", b"\x03", b""):
                return
            index, offset = navigate(key, index, offset)
    finally:
        termios.tcsetattr(fd, termios.TCSANOW, previous)
        sys.stdout.write("\033[?25h\033[?1049l")
        sys.stdout.flush()


def comparison(report: dict, as_json: bool) -> None:
    """Show scope changes separately from work completed over time."""
    if as_json:
        print(json.dumps(report, ensure_ascii=False))
        return

    def score(group):
        change = f" · {group['retired']} retired" if group["retired"] else ""
        return f"{group['done']}/{group['total']} · {rate(group)}{change}"

    print(f"{report['project']}  ·  Release comparison  ·  Preview only")
    for label, group in (
        (f"Approved {report['approved'] or 'none'}", report["before"]),
        ("Proposed", report["proposed"]),
    ):
        print(f"{label:<16}{score(group)}  ·  {group['left']} left  ·  {group['blocked']} blocked")
    incoming = report["entered"]
    print(
        f"Scope  ·  {incoming['total']} added ({incoming['done']} already done)  ·  "
        f"{report['exited']['total']} removed  ·  {report['moved']} moved within selection"
    )
    print()
    for item in report["milestones"]:
        old, new = item["before_name"], item["proposed_name"]
        name = f"{old} → {new}" if old and new and old != new else new or old
        left = score(item["before"]) if old else "New"
        right = score(item["proposed"]) if new else "Removed"
        print(f"{name}  [{item['id']}]")
        print(f"  {left}  →  {right}")
    outside = report["unassigned"]
    print(f"\nProject unassigned  ·  {outside['before']['total']} → {outside['proposed']['total']}")
    print("Same tasks, different assignments. Check delivery separately. No draft saved.")
