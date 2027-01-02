"""Live terminal layout. Keep machine-readable reports independent of ANSI styling."""

import os
import re
import unicodedata
from itertools import pairwise, zip_longest

from .display import attention_items, clock, duration, event_detail, identity, percent, pulls, remaining
from .tracker import pr_key

# Pair each RGB color with a 256-color alternative for Terminal.app.
PALETTE = {
    "base": ("0d1627", 233),
    "surface": ("16243b", 235),
    "hot": ("372b2b", 236),
    "accent": ("2953c4", 25),
    "ink": ("eef4ff", 255),
    "text": ("c0cee3", 252),
    "muted": ("91a6c3", 246),
    "rule": ("344968", 239),
    "mint": ("65e5be", 79),
    "peach": ("ffb87e", 215),
    "sky": ("8db8ff", 111),
    "rose": ("ff8c94", 210),
    "violet": ("c0adff", 147),
}
TRUE = os.environ.get("COLORTERM", "") in ("truecolor", "24bit")
ESC = re.compile(r"\033\[[0-9;]*m")
RESET = "\033[0m"


def swatch(key):
    rgb, index = PALETTE[key]
    return "2;" + ";".join(str(int(rgb[i : i + 2], 16)) for i in (0, 2, 4)) if TRUE else f"5;{index}"


def ink(s, fg="text", bold=False, bg=None):
    if not s or "NO_COLOR" in os.environ:
        return str(s)
    return (
        "\033["
        + ("1;" if bold else "")
        + ("48;" + swatch(bg) + ";" if bg else "")
        + "38;"
        + swatch(fg)
        + "m"
        + str(s)
        + "\033[22;39m"
    )


def width(s):
    txt = ESC.sub("", s)
    if txt.isascii():
        return len(txt)
    return sum(
        0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in txt
    )


def cell(s, n, right=False):
    if n <= 0:
        return ""
    size = width(s)
    if size > n:
        used = 0
        i = 0
        # Visible width exceeds n, so a printable cell will cross the limit.
        while True:
            if match := ESC.match(s, i):
                i = match.end()
                continue
            used += width(s[i])
            if used >= n:
                break
            i += 1
        s = s[:i] + "…" + ("\033[22;39m" if "NO_COLOR" not in os.environ else "")
        size = width(s)
    pad = " " * (n - size)
    return pad + s if right else s + pad


def row(left, right, n):
    right = cell(right, min(width(right), max(0, n - 2)))
    return cell(left, n - width(right)) + right


def surface(s, n, bg="base"):
    body = cell(s, n)
    if "NO_COLOR" in os.environ:
        return body
    fg = "38;" + swatch("text")
    return "\033[48;" + swatch(bg) + ";" + fg + "m" + body.replace("22;39m", "22;" + fg + "m") + RESET


def bar(a, b, n):
    filled = round(n * a / b) if b else 0
    if a < b:
        filled = min(n - 1, filled)
    return ink("▰" * filled, "mint") + ink("▱" * (n - filled), "rule")


def label(s):
    return ink(s.upper(), "sky", True)


def badge(s):
    color = (
        "mint"
        if s in ("done", "tasks done", "merged", "ok", "active")
        else "rose"
        if s in ("blocked", "stale", "changes", "failed")
        else "peach"
        if s in ("running", "review", "waiting", "workflow pending")
        else "violet"
    )
    return ink("● " + s.upper(), color, True)


def chart(changes, now, w, h):
    """Elapsed time on x, unfinished leaf count on y. Preserve scope additions."""
    if not changes:
        return [ink("No task history yet", "muted")]
    begin = changes[0][0]
    peak = max(n - d for _, d, n in changes)
    left = changes[-1][2] - changes[-1][1]
    start = changes[0][2] - changes[0][1]
    n = max(6, w - len(str(peak)) - 3)
    grid = [[" "] * n for _ in range(h)]
    path = []
    previous = changes[0][2]
    for when, done, total in changes:
        x = min(n - 1, max(0, round((n - 1) * (when - begin) / max(1, now - begin))))
        y = h - 1 - round((total - done) * (h - 1) / max(1, peak))
        path.append((x, y, total > previous))
        previous = total
    path.append((n - 1, path[-1][1], False))
    for (x, y, _), (xx, yy, _) in pairwise(path):
        for i in range(x + 1, xx):
            grid[y][i] = "─"
        if yy != y:
            grid[y][xx] = "╮" if yy > y else "╯"
            for j in range(min(y, yy) + 1, max(y, yy)):
                grid[j][xx] = "│"
            grid[yy][xx] = "╰" if yy > y else "╭"
        elif xx != x:
            grid[y][xx] = "─"
    grid[path[0][1]][0] = "●"
    for x, y, added in path:
        if added:
            grid[y][x] = "+"
    grid[path[-1][1]][-1] = "◆"
    rows = [row(label("Burndown"), ink(f"{start} → {left} open", "ink", True), w)]
    for i, cells in enumerate(grid):
        axis = str(peak) if i == 0 else "0" if i == h - 1 else ""
        line = "".join(cells)
        if i in (0, h - 1):
            line = line.replace(" ", "·")
        trace = "".join(
            ink(part, {"·": "rule", "+": "peach", "◆": "mint"}.get(part[0], "sky"))
            for part in re.findall(r"[·]+|[+◆]|[^·+◆]+", line)
        )
        rows.append(ink(axis.rjust(len(str(peak))) + " │ ", "muted") + trace)
    fmt = "%H:%M" if now - begin < 86400 else "%b %d"
    rows.append(row(ink("   " + clock(begin, fmt), "muted"), ink(clock(now, fmt), "muted"), w))
    return rows


def event(e, w, with_date=False):
    k = e["kind"]
    sym, fg = {
        "start": ("▶", "peach"),
        "begin": ("▶", "peach"),
        "done": ("✓", "mint"),
        "add": ("+", "sky"),
        "wait": ("!", "rose"),
        "pr": ("↗", "violet"),
        "note": ("•", "ink"),
    }.get(k, ("·", "muted"))
    if e.get("outcome") in ("failed", "fail"):
        sym, fg = "✗", "rose"
    elif e.get("outcome") in ("ok", "pass"):
        sym, fg = "✓", "mint"
    timepart = clock(e["at"], "%m-%d %H:%M:%S" if with_date else "%H:%M")
    rest = event_detail(e)
    if e.get("lane"):
        rest = rest.replace(e["lane"] + "/ ", e["lane"] + " / ", 1)
    if not with_date:
        rest = {
            "done": "Finished",
            "begin": "Started",
            "start": "Started",
            "end": "Ended",
            "pr": "PR",
            "add": "Added",
        }.get(k, k.title()) + rest[len(k) :]
    who = identity(e) if with_date else e.get("user") or e["actor"]
    return row(ink(timepart + "  ", "muted") + ink(sym + " ", fg) + ink(rest), ink("  " + who, "sky"), w)


def task_rows(d, w):
    tasks = {a["id"]: a for a in d["tasks"]}
    groups = [a for a in tasks.values() if not a["parent"] and a["children"] and a["total"]]
    sub = (
        f"{sum(a['done'] == a['total'] for a in groups)}/{len(groups)} milestones"
        if groups
        else str(d["left"]) + " open"
    )
    yield row(label("Task plan"), ink(sub, "muted"), w)
    stack = [(a, "", True) for a in reversed(d["tasks"]) if not a["parent"]]
    while stack:
        task, prefix, last = stack.pop()
        status = task["status"]
        if status == "dropped":
            continue
        children = [tasks[c] for c in task["children"] if tasks[c]["status"] != "dropped"]
        branch = prefix + ("  " if last else "│ ") if task["parent"] else ""
        if len(branch) > w // 4:
            branch = "… " + branch[-(w // 4 - 2) :]
        stack.extend((child, branch, child == children[-1]) for child in reversed(children))
        link = ink(prefix + ("└ " if last else "├ "), "rule") if task["parent"] else ""
        name = task["name"]
        if task["test"]:
            name += " · test"
        if status == "group":
            a, b = task["done"], task["total"]
            mark = ink("✓ ", "mint") if a == b and b else ink("▾ ", "sky")
            right = bar(a, b, 7) + "  " + ink(f"{a}/{b}", "ink") if w >= 39 else ink(f"{a}/{b}", "ink")
            yield row(link + mark + ink(name, "ink", True), " " + right, w)
            continue
        mark, fg = {
            "done": ("✓", "mint"),
            "active": ("▶", "peach"),
            "todo": ("○", "muted"),
            "failed": ("✗", "rose"),
            "waiting": ("!", "rose"),
            "suspended": ("Ⅱ", "violet"),
            "stale": ("?", "rose"),
        }[status]
        left = (
            link
            + ink(mark + " ", fg, True)
            + ink(str(task["id"]).rjust(2) + "  ", "muted")
            + ink(name, fg if status not in ("done", "todo") else "text", status == "active")
        )
        text = duration(task["seconds"]) if task["seconds"] else ""
        if status in ("waiting", "failed", "suspended", "stale"):
            text = status
        if status == "active":
            text = ((task.get("user") or task.get("actor", "")) + " " if w >= 41 else "") + text
        yield row(left, ink(" " + text, fg if status != "done" else "muted"), w)
    if not d["total"]:
        yield ink("Add a task with dailies add " + d["key"] + ' "Task"', "muted")


def workflow(f, w):
    active = f["current"]
    steps = f["steps"]
    yield row(label("Workflow  ") + ink(f["lane"], "ink"), ink(remaining(f), "muted"), w)
    size = len(steps)
    if not size:
        return
    track = []
    for i, s in enumerate(steps, 1):
        k = s["status"]
        point, fg = {
            "ok": ("●", "mint"),
            "failed": ("✗", "rose"),
            "running": ("◆", "peach"),
            "paused": ("Ⅱ", "violet"),
            "stale": ("?", "rose"),
            "stopped": ("■", "muted"),
        }.get(k, ("○", "muted"))
        if active and active["name"] == s["name"]:
            idx = i
        track.append(ink(point, fg, True))
    if active:
        step = f"{idx}/{size}  " if f["planned"] else ""
        text = ink(step + active["name"], "peach", True)
        info = ink(" " + duration(active["seconds"]), "peach")
    else:
        text = ink(str(sum(s["status"] == "ok" for s in steps)) + " of " + str(size) + " passed", "text")
        info = ""
    count = min(18, max(0, w - width(text + info) - 3))
    if size and count >= size:
        track = ink("─" * min(3, max(0, (count - size) // max(1, size - 1))), "rule").join(track) + "  "
    else:
        track = ""
    yield row(track + text, info, w)
    if active:
        yield row(
            ink(identity(active), "sky"),
            ink(
                ("Tasks " + ", ".join("#" + str(i) for i in active["tasks"]))
                if active.get("tasks")
                else "",
                "muted",
            ),
            w,
        )


def brief(d, w, h):
    rows = []
    delivery = d["delivery"]
    if delivery["total"]:
        current = delivery["next"] or "Complete"
        rows.append(
            row(label(f"Delivery  {delivery['done']}/{delivery['total']}"), ink("[7] " + current, "sky"), w)
        )
    for f in d["flows"]:
        rows.extend(workflow(f, w))
    if d["blocked"]:
        rows.extend(ink("! " + reason, "rose", True) for reason in d["blocked"])
    if rows:
        rows.append("")
    rows.extend(chart(d["changes"], d["at"], w, 4 if h < 21 else 6))
    if d["prs"]:
        rows.extend(["", row(label("Pull requests"), ink(f"[5] View all {len(d['prs'])}", "muted"), w)])
        for p in pulls([d], d["at"])[:3]:
            rows.append(row(ink(pr_key(p["ref"]), "ink"), badge(p["status"]), w))
            if h >= 20:
                rows.append(
                    row(
                        ink(p["title"] or "Updated " + clock(p["updated"], "%H:%M"), "muted"),
                        ink("  " + (p["author"] or p["user"] or "—"), "sky"),
                        w,
                    )
                )
    return rows


def summary(d, w):
    done, total = d["done"], d["total"]
    rate = percent(done, total)
    eta = remaining(d)
    if d["eta"]:
        fmt = "%H:%M" if d["eta"][-1] < 86400 else "%d %H:%M"
        eta = clock(d["at"] + d["eta"][0], fmt) + "–" + clock(d["at"] + d["eta"][-1], fmt)
    title = row(ink(d["key"] + "  ", "sky", True) + ink(d["title"], "ink", True), badge(d["status"]), w)
    if w < 65:
        return [
            title,
            row(
                ink(rate + " done", "mint", True) + "  " + bar(done, total, max(5, w - 27)),
                ink(str(d["left"]) + " left", "ink"),
                w,
            ),
            row(
                ink("Est. finish  ", "muted") + ink(eta, "peach"),
                ink(duration(d["times"]["active"]) + " active", "muted"),
                w,
            ),
        ]
    div = ink("  │  ", "rule")
    first = (w - 10) * 42 // 100
    second = (w - 10 - first) // 2
    third = w - 10 - first - second
    a = label("Task progress")
    b = label("Remaining")
    c = label("Est. finish") if d["eta"] else label("Estimate")
    rate = ink(rate, "mint", True)
    baseline = d["original"] if d["original"] is not None else total
    delta = total - baseline
    extra = ink(f"  {delta:+} scope", "peach") if delta else ""
    return [
        title,
        row(
            ink(" + ".join(d["users"]) or "Legacy", "sky")
            + ink(("    " + "  ·  ".join(d["refs"])) if d["refs"] else "", "muted"),
            ink(duration(d["times"]["active"]) + " active", "muted"),
            w,
        ),
        ink("─" * w, "rule"),
        cell(a, first) + div + cell(b, second) + div + cell(c, third),
        cell(rate + "  " + bar(done, total, first - width(rate) - 2), first)
        + div
        + cell(ink(str(total - done) + " left", "ink", True) + extra, second)
        + div
        + cell(ink(eta, "peach", True), third),
        cell(ink(f"{done} of {total} tasks done", "muted"), first)
        + div
        + cell(ink(str(baseline) + " planned", "muted"), second)
        + div
        + cell(ink(remaining(d) if d["eta"] else "Task forecast", "muted"), third),
    ]


def details(d, w, h):
    def recent(size):
        return ["", label("Latest activity")] + [event(e, size) for e in d["recent"]]

    if w < 74:
        return brief(d, w, h) + [""] + list(task_rows(d, w)) + recent(w)
    left = (w - 5) * 53 // 100
    right = w - 5 - left
    tasks = list(task_rows(d, left))
    extra = brief(d, right, h)
    if len(tasks) <= len(extra) + 2:
        tasks.extend(recent(left))
    else:
        extra.extend(recent(right))
    return [
        cell(task, left) + ink("  │  ", "rule") + cell(info, right)
        for task, info in zip_longest(tasks, extra, fillvalue="")
    ]


def prs_page(prs, w):
    yield row(
        label("Pull requests"),
        ink(
            f"{sum(p['status'] not in ('closed', 'merged') for p in prs)} open  ·  {len(prs)} tracked",
            "muted",
        ),
        w,
    )
    if not prs:
        yield ink("No PRs yet. Use dailies pr KEY org/repo#123 review", "muted")
    for p in prs:
        yield ""
        yield row(
            ink(pr_key(p["ref"]) + "  ", "sky", True) + ink(p["title"], "ink", True), badge(p["status"]), w
        )
        yield row(
            ink(p["project"] + " / " + p["key"] + "  ·  " + identity(p), "text"),
            ink("Reported " + clock(p["updated"], "%b %d %H:%M"), "muted"),
            w,
        )
        # Only show states that have actually been reported.
        transitions = p["transitions"]
        same_day = clock(transitions[0][0], "%Y%m%d") == clock(transitions[-1][0], "%Y%m%d")
        states = []
        for when, state in transitions:
            stamp = clock(when, "%H:%M" if same_day else "%b %d %H:%M")
            color = {
                "approved": "mint",
                "merged": "mint",
                "review": "peach",
                "changes": "rose",
                "draft": "violet",
            }.get(state, "sky")
            states.append(ink("● " + state.title(), color) + ink(" " + stamp, "muted"))
        trail = ink(" ── ", "rule").join(states)
        if width(trail) > w:
            yield ink(" → ", "rule").join(ink(state.title(), "sky") for _, state in transitions)
        else:
            yield trail
        fields = []
        if p["author"]:
            fields.append("Author " + p["author"])
        if p["tasks"]:
            fields.append("Tasks " + ", ".join("#" + str(i) for i in p["tasks"]))
        if p["review_seconds"]:
            fields.append(duration(p["review_seconds"]) + " in review")
        if p["merged_at"] is not None:
            fields.append(duration(p["merged_at"] - p["created"]) + " from first report to merge")
        if fields:
            line = ""
            for info in fields:
                if line and width(line) + 5 + width(info) > w:
                    yield ink(line, "muted")
                    line = ""
                line += ("  ·  " if line else "") + info
            yield ink(line, "muted")


def time_bars(t, w):
    yield row(label("Elapsed time"), ink(duration(t["elapsed"]), "ink"), w)
    for key, name, fg in (
        ("active", "Active", "mint"),
        ("wait_only", "Wait only", "peach"),
        ("paused", "Paused", "violet"),
        ("untracked", "Untracked", "muted"),
    ):
        size = max(3, min(w - 25, 60))
        n = min(size, round(size * t[key] / max(t["elapsed"], 0.01)))
        yield (
            ink(cell(name, 11), "text")
            + ink("━" * n, fg)
            + ink("┄" * (size - n), "rule")
            + ink("  " + duration(t[key]), fg)
        )
    if t.get("partial"):
        yield ink("Part of the time is not known", "muted")
    yield ink(
        f"Workflow {duration(t['workflow'])}  ·  PR review {duration(t['review_wait'])}  ·  Stage waits {duration(t['stage_wait'])}  (may overlap)",
        "muted",
    )


def attention_window(rows, t, w, h, offset):
    items = attention_items(rows, t)
    top = [row(label("Needs attention"), ink(f"{len(items)} items  ·  {len(rows)} features", "text"), w)]
    if not items:
        return top, [ink("No outstanding alerts in this selection.", "mint")], 0, 1
    n = max(1, h - 4)
    count = len(items) * 3
    offset = max(0, min(offset, count - n))
    lines = []
    for item in items[offset // 3 : (offset + n + 2) // 3]:
        color = ("rose", "peach", "sky")[item["priority"]]
        title = (
            ink(cell(item["kind"].upper(), 11), color, True)
            + ink(item["key"], "ink", True)
            + ink("   " + item["project"], "muted")
        )
        lines.extend(
            [
                row(title, ink(duration(item["seconds"]), color), w),
                ink("           " + item["text"]),
                ink("─" * w, "rule"),
            ]
        )
    return top, lines[offset % 3 : offset % 3 + n], offset, count


def other(d, mode, w):
    if mode == "delivery":
        plan = d["delivery"]
        yield row(label("Delivery stages"), ink(f"{plan['done']} of {plan['total']} confirmed", "mint"), w)
        if not plan["total"]:
            yield ink("Define stages with dailies stages " + d["key"] + " build review release", "muted")
        for stage in d["stages"]:
            k = stage["status"]
            mark, fg = {
                "done": ("✓", "mint"),
                "current": ("◆", "peach"),
                "waiting": ("!", "rose"),
                "todo": ("○", "muted"),
            }[k]
            timing = duration(stage["seconds"]) if stage["start"] is not None else ""
            if stage["end"] is not None:
                timing = clock(stage["end"], "%b %d %H:%M") + "   " + timing
            yield ""
            yield row(ink(mark + "  " + stage["name"], fg, True), ink(timing, fg), w)
            if k == "done":
                yield ink("   " + identity(stage) + "   " + (stage.get("detail") or ""), "muted")
            if k == "waiting":
                yield ink("   " + plan["waiting"]["reason"], "peach")
        yield ""
        if gate := d.get("gate"):
            yield row(
                label("Review checks"), ink(gate["team"] + " · revision " + gate["revision"], "muted"), w
            )
            if "rollout" in gate:
                yield ink(
                    "   Local · rollout "
                    + str(gate["rollout"])
                    + " · "
                    + (gate["hold"] or ("Passed" if gate["passed"] else "Checks outstanding")),
                    "peach",
                )
            for pr in gate["prs"]:
                yield row(
                    ink(pr_key(pr["ref"]) + "  " + (pr["head"] or "No commit")[:12], "sky"),
                    ink(str(pr["score"]) + "%", "mint" if pr["passed"] else "peach"),
                    w,
                )
                if pr.get("blocked_by_changes"):
                    yield ink("   Blocked · changes requested", "rose")
                for c in pr["checks"]:
                    yield row(ink("   " + c["check"] + " · " + c["source"]), badge(c["status"]), w)
            yield ""
        yield from time_bars(d["times"], w)
    elif mode == "sessions":
        yield row(label("Agent sessions"), ink("Elapsed time includes pauses", "muted"), w)
        if not d["sessions"]:
            yield ink("Start with dailies session " + d["key"] + " start run-1", "muted")
        for s in d["sessions"]:
            yield ""
            yield row(
                ink(s["session"] + "  ", "sky", True) + ink(identity(s), "ink"), badge(s["status"]), w
            )
            yield row(
                ink(
                    clock(s["at"], "%b %d %H:%M")
                    + "   "
                    + " · ".join(s[k] for k in ("model", "skill", "version", "repo", "branch") if s.get(k)),
                    "text",
                ),
                ink(duration(s["elapsed"]), "mint"),
                w,
            )
            if s.get("source"):
                yield ink("   From " + s["source"], "violet")
            if s.get("successor"):
                yield ink("   → " + s["successor"], "mint")
            if s.get("reason") or s.get("detail"):
                yield ink("   " + (s.get("reason") or s["detail"]), "muted")
    elif mode == "timeline":
        yield row(label("Timeline"), ink(f"{len(d['events'])} events  ·  newest first", "muted"), w)
        for e in reversed(d["events"]):
            yield event(e, w, True)
    elif mode == "activity":
        yield label("Activity   /   time per step")
        if tools := d.get("observations"):
            yield label("Assistant tools   /   elapsed time")
            for tool in sorted(reversed(tools), key=lambda a: a["outcome"] != "running"):
                elapsed = "unknown" if tool["seconds"] is None else duration(tool["seconds"])
                yield row(
                    ink(tool["name"] + "  " + tool["outcome"], "sky"),
                    ink(elapsed + "  " + identity(tool), "muted"),
                    w,
                )
        for f in d["flows"]:
            yield ""
            yield from workflow(f, w)
            longest = max((s["seconds"] for s in f["steps"]), default=0)
            yield ""
            naming = max(10, min(26, w // 4))
            tail = 33 if w >= 75 else 11
            n = max(3, w - naming - tail - 15)
            yield ink(
                cell("STEP", naming)
                + cell("STATUS", 12)
                + cell("DURATION", n + 3)
                + cell("TOTAL", 11, True)
                + ("  " + cell("HISTORY", 19, True) if w >= 75 else ""),
                "muted",
            )
            for step in f["steps"]:
                k = step["status"]
                fg = {"ok": "mint", "running": "peach", "failed": "rose"}.get(k, "muted")
                used = round(n * step["seconds"] / longest) if longest else 0
                if step["seconds"]:
                    used = max(1, used)
                med = duration(step["range"][1]) if step["range"] else "learning"
                yield (
                    cell(ink(step["name"], "ink"), naming)
                    + cell(ink(" " + k + " ", fg), 12)
                    + ink("━" * used, fg)
                    + ink("┄" * (n - used), "rule")
                    + "   "
                    + cell(ink(duration(step["seconds"]), "text"), 11, True)
                    + (
                        cell(ink(med + " · n=" + str(step["samples"]), "muted"), 21, True)
                        if w >= 75
                        else ""
                    )
                )
            yield ""
            yield label("Attempts")
            for a in reversed(f["attempts"]):
                yield row(
                    ink(clock(a["at"]) + " → " + clock(a["end"]) + "  ", "muted")
                    + ink(a["name"] + "  ")
                    + ink(a["outcome"] + " ", "mint" if a["outcome"] == "ok" else "rose"),
                    ink(duration(a["seconds"]) + "  " + identity(a), "sky"),
                    w,
                )
        if not d["flows"] and not tools:
            yield ink("Use dailies begin " + d["key"] + " planning to start timing.", "muted")
    elif mode == "today":
        yield row(label("Today  /  " + d["date"]), badge(d["status"]), w)
        yield ""
        yield row(
            ink(f"{d['opening']} open at {d['baseline']}  →  {d['remaining']} left", "ink", True),
            ink(str(len(d["finished"])) + " finished", "mint", True),
            w,
        )
        yield ink(
            f"+{len(d['added'])} added    −{len(d['removed'])} removed or split    {len(d['reopened'])} reopened",
            "muted",
        )
        yield ""
        yield from time_bars(d["times"], w)
        yield ""
        yield label("Finished")
        for item in d["finished"]:
            yield ink("✓ ", "mint") + ink("#" + str(item["id"]) + "  ", "muted") + ink(item["name"])
        yield ""
        yield label("Latest today")
        for e in reversed(d["history"]):
            yield event(e, w, True)


def portfolio(rows, t, w, h, offset):
    """Each feature has a fixed footprint so scrolling skips hidden records."""
    a = sum(d["done"] for d in rows)
    b = sum(d["total"] for d in rows)
    left = ink(str(len(rows)) + " features", "ink", True)
    top = [
        row(
            left,
            ink(
                str(sum(bool(d["working"]) for d in rows))
                + " running   ·   "
                + str(sum(bool(d["blocked"]) for d in rows))
                + " blocked",
                "muted",
            ),
            w,
        )
    ]
    if b:
        top.append(
            row(
                ink(percent(a, b) + " done  ", "mint", True) + bar(a, b, max(5, w - 41)),
                ink(f"{b - a} of {b} tasks left", "ink"),
                w,
            )
        )
    if not rows:
        guide = [
            "",
            label("No matching work"),
            ink("Start a feature in another terminal.", "muted"),
            "",
            ink('dailies plan APP-1 "Publish an update"', "mint"),
            ink('dailies add APP-1 "Draft the update"', "mint"),
            ink("dailies start APP-1 1", "mint"),
            "",
            ink("Check any filters, or try dailies demo for a sample.", "muted"),
        ]
        return top, guide, 0, len(guide)
    total = 3 * len(rows)
    n = max(1, h - len(top) - 1)
    offset = max(0, min(offset, total - n))
    out = []
    for d in rows[offset // 3 : (offset + n + 2) // 3]:
        people = ", ".join(d["users"])
        action = " · ".join(d["blocked"] or d["working"] or [])
        out.extend(
            [
                row(
                    ink(d["project"] + "  /  ", "muted")
                    + ink(d["key"] + "  ", "sky", True)
                    + ink(d["title"], "ink", True),
                    badge(d["status"]),
                    w,
                ),
                row(
                    bar(d["done"], d["total"], max(4, min(18, w // 5)))
                    + ink(f"  {d['done']}/{d['total']}  ", "text")
                    + ink(action, "rose" if d["blocked"] else "peach" if d["working"] else "muted"),
                    ink(
                        ("  " + people if people else "")
                        + (
                            f"  ·  {len(d['prs'])} PR" + ("s" if len(d["prs"]) > 1 else "")
                            if d["prs"]
                            else ""
                        ),
                        "muted",
                    ),
                    w,
                ),
                ink("─" * w, "rule"),
            ]
        )
    return top, out[offset % 3 : offset % 3 + n], offset, total


def screen(rows, focus, d, mode, t, w, h, offset=0):
    width_in = max(10, w - 4)
    current = next((r for r in rows if r["key"] == focus), None)
    mode = mode if current or mode in ("prs", "attention") else "board"
    page = {
        "show": "Tasks",
        "activity": "Steps",
        "today": "Today",
        "timeline": "Timeline",
        "board": "Portfolio",
        "prs": "PRs",
        "attention": "Attention",
        "delivery": "Delivery",
        "sessions": "Sessions",
    }
    if mode == "attention":
        top, body, offset, total = attention_window(rows, t, width_in, h, offset)
    elif mode == "board":
        top, body, offset, total = portfolio(rows, t, width_in, h - 2, offset)
    else:
        top = summary(d, width_in) if mode == "show" else []
        if mode == "prs":
            body = list(prs_page(pulls([current] if current else rows, t), width_in))
        elif mode == "show":
            body = details(d, width_in, h - 3 - len(top))
        else:
            body = list(other(d, mode, width_in))
        total = len(body)
        n = max(1, h - len(top) - 3)
        offset = max(0, min(offset, total - n))
        body = body[offset : offset + n]
    brand = ink("▂▄▆ ", "mint", True) + ink("DAILIES", "ink", True)
    who = current["key"] if current and mode != "attention" else "All work"
    trail = "  /  " + (current["project"] if mode == "show" and current else who) if w >= 60 else ""
    if trail.strip(" /").lower() == "dailies":
        trail = "  /  " + who
    here = ink(trail, "sky") + ink("  /  " + page[mode], "text")
    header = row(brand + here, ink("● LIVE  ", "mint") + ink(clock(t), "ink"), width_in)
    frame = [surface("  " + header, w, "surface")]
    for line in top:
        frame.append(surface("  " + line, w))
    frame.append(surface(ink("─" * w, "rule"), w))
    for line in body:
        txt = ESC.sub("", line)
        bg = (
            "hot"
            if (mode == "show" and re.search(r"▶ +[0-9]", txt))
            or (mode == "activity" and " running " in txt)
            else "base"
        )
        frame.append(surface("  " + cell(line, width_in), w, bg))
    frame = frame[: max(1, h - 1)]
    frame.extend([surface("", w)] * max(0, h - 1 - len(frame)))
    tabs = ("board", "show", "activity", "today", "timeline", "prs", "attention", "delivery", "sessions")
    compact = ("All", "Plan", "Steps", "Day", "Log", "PR", "Alerts", "Ship", "Runs")
    names = [page[m] for m in tabs] if w >= 110 else compact
    tips = "Tab  j/k  q" if w >= 94 else "q"
    size = sum(len(name) + 2 for name in names) + 8
    if size + len(tips) + 1 > width_in:
        names = [""] * len(tabs)
        tips = page[mode] + "   j/k  q" if w >= 44 else "q"
    nav = [
        ink((str(i) + " " + names[i]).rstrip(), "mint" if m == mode else "muted", m == mode)
        for i, m in enumerate(tabs)
    ]
    footer = row(" ".join(nav), ink(tips, "muted"), width_in)
    frame.append(surface("  " + footer, w, "surface"))
    return frame[:h], offset, total
