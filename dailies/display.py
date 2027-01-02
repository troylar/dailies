"""Terminal views, also available as JSON for coding tools."""

import json
import os
import shlex
import shutil
import sys
import time
import unicodedata
from datetime import datetime, timezone

from . import roadmap, sources, status_updates
from .reports import attention_items, choose, identity, last_change, pulls, snapshot
from .reports import daily as daily
from .reports import overview as overview
from .tracker import require


def duration(n):
    if n >= 3600:
        return f"{int(n // 3600)}h {int(n % 3600 // 60):02}m"
    if n >= 60:
        return f"{int(n // 60)}m {int(n % 60):02}s"
    return f"{n:.2f}s" if 0 < n < 10 else f"{int(n)}s"


def clock(t, fmt="%H:%M:%S"):
    return datetime.fromtimestamp(t).strftime(fmt)


def directory(action, projects, as_json, opened, *, now=None):
    if action == "prs":
        rows = pulls(projects, time.time() if now is None else now, opened)
        if as_json:
            print(json.dumps(rows, ensure_ascii=False))
        else:
            print(color(f"PULL REQUESTS   /   {len(rows)} locally reported"))
            for r in rows:
                print(color(f"  {r['key']}  {r['ref']}   {r['status'].upper()}  {r['title']}"))
                print(
                    f"    {clock(r['updated'], '%b %d %H:%M')}  {identity(r)}  ·  review {duration(r['review_seconds'])}"
                    + ("  ·  author " + r["author"] if r["author"] else "")
                )
    else:
        by_user = {}
        for f in projects:
            for u in f["users"]:
                by_user.setdefault(u, []).append(f["key"])
        if as_json:
            print(json.dumps(by_user, ensure_ascii=False))
        else:
            print(color(f"CONTRIBUTORS   /   {len(by_user)} local users"))
            for u, keys in sorted(by_user.items()):
                print(f"  {u}   ·   {len(keys)} features   " + ", ".join(keys))


def event_text(e):
    return (
        " ".join([clock(e["at"], "%m-%d %H:%M:%S"), identity(e), event_detail(e)])
        + " · "
        + (e.get("origin") or "Source unknown")
    )


def event_detail(e):
    if e["kind"] == "record" and e.get("topic") == status_updates.TOPIC:
        return e["detail"]
    fields = ["answered" if e.get("answer") else e["kind"]]
    if e.get("session"):
        if e.get("action"):
            fields.append(e["action"])
        fields.append("[" + e["session"] + "]")
        if e.get("source") and e["kind"] == "session":
            fields.append("from")
    if e["kind"] == "stage":
        fields.append(
            "reopened"
            if e.get("reopen")
            else "resumed"
            if e.get("resume")
            else "waiting"
            if e.get("wait")
            else "confirmed"
        )
        if e.get("wait"):
            fields.append(e["wait"])
    if e.get("id"):
        fields.append("#" + str(e["id"]))
    if e.get("lane"):
        fields.append(e["lane"] + "/")
    for k in [
        "topic",
        "check",
        "head",
        "source",
        "key",
        "ref",
        "status",
        "title",
        "name",
        "names",
        "refs",
        "outcome",
        "detail",
    ]:
        if e.get(k):
            fields.append(" ".join(e[k]) if isinstance(e[k], list) else e[k])
    if e.get("on"):
        fields.append("waiting on " + e["on"])
    if e.get("tasks"):
        fields.append(" ".join(f"#{i}" for i in e["tasks"]))
    return " ".join(fields)


def meter(done, total, width=20):
    n = round(done * width / total) if total else 0
    return "━" * n + "┄" * (width - n)


def percent(done, total):
    return str(min(99 if done < total else 100, int(100 * done / total))) + "%" if total else "—"


def span(b):
    return duration(b[0]) + "–" + duration(b[-1])


def remaining(d):
    return span(d["eta"]) + " left" if d["eta"] else d["reason"]


def trend(changes):
    if not changes:
        return "No tasks yet"
    seq = [n - d for _, d, n in changes][-38:]
    return "".join("▁▂▃▄▅▆▇█"[round(7 * x / max(1, max(seq)))] for x in seq) + f"  {seq[-1]} open"


def title(d):
    return f"{d['project']}  /  {d['key']}   {d['title']}  ·  {d['status'].upper()}"


def ribbon(f):
    n = len(f["steps"])
    pos = sum(s["status"] == "ok" for s in f["steps"])
    active = f["current"]
    phase = f"{pos}/{n} passed" if f["planned"] else "ad hoc"
    if active:
        stage = next(i for i, s in enumerate(f["steps"], 1) if s["name"] == active["name"])
        phase = (
            (f"step {stage}/{n}  " if f["planned"] else "")
            + active["name"]
            + "  "
            + duration(active["seconds"])
            + "  @"
            + identity(active)
        )
        if active["stale"]:
            phase += " · STALE · last report " + clock(active["last"], "%Y-%m-%d %H:%M:%S")
    return f"  ◆ {f['lane']}   {phase}   ·   {remaining(f)}"


def time_summary(times):
    return "   ·   ".join(
        name + " " + duration(times[k])
        for k, name in (
            ("active", "Active"),
            ("wait_only", "Waiting only"),
            ("paused", "Paused"),
            ("untracked", "Untracked"),
            ("elapsed", "Elapsed"),
        )
    ) + ("   ·   part of the time is not known" if times.get("partial") else "")


def lines(d, mode, w):
    if mode == "timeline":
        yield "TIMELINE   /   " + d["key"] + "   ·   oldest first"
        for e in d["events"]:
            yield "  " + event_text(e)
        return
    if mode == "today":
        yield f"TODAY   /   {d['key']}   ·   {d['date']}   ·   {d['status'].upper()}"
        yield f"  {d['opening']} open at {d['baseline']}  →  {d['remaining']} left    ·    {len(d['finished'])} finished"
        yield f"  +{len(d['added'])} in scope   −{len(d['removed'])} removed or split   {len(d['reopened'])} reopened"
        ts = d["times"]
        yield "  " + time_summary(ts)
        yield (
            "  Includes "
            + duration(ts["workflow"])
            + " of workflow activity and "
            + duration(ts["review_wait"])
            + " in review (may overlap)."
        )
        yield ""
        yield "FINISHED"
        for task in d["finished"]:
            yield f"  ✓ #{task['id']}  {task['name']}"
        yield ""
        yield "DAY TIMELINE"
        for e in d["history"]:
            yield "  " + event_text(e)
        return
    yield title(d)
    if d.get("description"):
        yield d["description"]
    if d.get("milestones"):
        yield "  Milestones · tasks in this issue"
        for group in d["milestones"]:
            uid = group["id"] or "unassigned"
            yield f"    {group['name']}   {group['done']} of {group['total']} done"
            yield "    " + shlex.join(
                ["dailies", "milestones", "show", "--milestone", uid, "--", d["project"]]
            )
    for item in d.get("attachments", []):
        yield (
            f"  Attachment · {item['name']} · {item['bytes']} bytes · {'Unavailable' if item.get('unavailable') else item['status']} · {item['id']}"
            + (" · pinned" if item.get("pin") else "")
        )
    if commits := d.get("commits"):
        latest = commits[0]
        yield f"  Commits   {len(commits)} · latest {latest['commit'][:7]} · {latest['subject'] or 'Subject not recorded'}"
    for row in d.get("sources", []):
        yield "  " + sources.line(row, d["at"])
    if resume := d.get("resume"):
        yield f"  {resume['label']}   {resume['action']}"
        yield f"  Last change   {clock(resume['changed'], '%Y-%m-%d %H:%M')} · {resume['by']}"
        if direct := resume["inbox"]:
            yield f"  Requests   {direct['count']} for you · oldest since {clock(direct['oldest'], '%Y-%m-%d %H:%M')}"
        if resume["scope_delta"]:
            yield f"  Scope   {resume['scope_delta']:+d} tasks since work began"
        if partial := resume.get("partial"):
            yield f"  Last check   {partial}"
        if evidence := resume["evidence"]:
            yield f"  Last result   {evidence['subject']} · {evidence['outcome']} · {clock(evidence['at'], '%Y-%m-%d %H:%M')} · {evidence['by']}"
        else:
            yield "  No final result yet" if partial else "  No recorded test, workflow or review result"
        for pr in resume["heads"]:
            yield f"  Recorded head   {pr['ref']} @ {pr['head'][:12]}"
    if flow := d.get("workflow"):
        yield f"  Workflow · {flow['label']} · {flow['scheme']} · {flow['revision']}"
    if d.get("roadmap"):
        yield "  " + roadmap.describe(d["roadmap"])
    if d.get("team"):
        yield f"  Team     {d['team']} · revision {d['revision']}"
    if d["refs"]:
        yield "  " + "  ·  ".join(d["refs"])
    if d.get("users"):
        yield "  People   " + " · ".join(d["users"])
    if d.get("prs"):
        yield "  PRs      " + "   ".join(pr["ref"] + "  " + pr["status"] for pr in d["prs"])
    if d.get("times"):
        yield "  " + time_summary(d["times"])
    delivery = d["delivery"]
    if delivery["total"]:
        yield f"  Delivery   {delivery['done']}/{delivery['total']}  ·  " + (
            "Complete" if delivery["finished"] else "Next: " + delivery["next"]
        )
        if delivery["waiting"]:
            yield "  Waiting   " + delivery["waiting"]["reason"]
    if mode == "sessions":
        if not d["sessions"]:
            yield "  Start with dailies session " + d["key"] + " start run-1"
        for s in d["sessions"]:
            yield (
                f"  {s['session']}  {identity(s)}  {s['status'].upper()}  {duration(s['elapsed'])} elapsed  "
                + clock(s["at"], "%b %d %H:%M")
            )
            for k in (
                "source",
                "successor",
                "model",
                "skill",
                "version",
                "repo",
                "branch",
                "worktree",
                "tokens",
                "cost_usd",
                "detail",
                "reason",
            ):
                if s.get(k) is not None:
                    yield "    " + k.replace("_", " ") + "  " + str(s[k])
        return
    if mode == "delivery":
        if not delivery["total"]:
            yield "  Define stages with dailies stages " + d["key"] + " build review release"
        for s in d["stages"]:
            yield (
                f"  {s['status'].upper():<9} {s['name']}  "
                + (duration(s["seconds"]) if s["start"] is not None else "")
                + ("  " + identity(s) + "  " + (s.get("detail") or "") if s["end"] is not None else "")
            )
        return
    if mode == "activity":
        yield "ACTIVITY   /   seconds exclude feature pauses"
        if d["waits"]:
            yield "  TASK WAITS   /   wall time"
            for wait in d["waits"]:
                end = clock(wait["end"], "%b %d %H:%M:%S") if wait["end"] is not None else "now"
                yield f"  #{wait['task']}  {clock(wait['start'], '%b %d %H:%M:%S')} → {end}  {'time unknown' if wait['seconds'] is None else duration(wait['seconds'])}  {wait['on'] or 'Unassigned'} · {wait['reason']} · {wait.get('origin') or 'Source unknown'}"
        if d.get("observations"):
            yield "  ASSISTANT TOOLS   /   elapsed time · no test verdict"
            for item in d["observations"]:
                elapsed = "unknown" if item["seconds"] is None else duration(item["seconds"])
                yield f"  {clock(item['at'])}  {item['name']}  {item['outcome']}  {elapsed}  @{identity(item)} · {item.get('origin') or 'Source unknown'}"
        if d.get("live"):
            yield "  LIVE TOOLS   /   last hour · observations only"
            for item in d["live"]:
                elapsed = "timing unavailable" if item["seconds"] is None else duration(item["seconds"])
                yield f"  {clock(item['started'])}  {item['name']}  {item['outcome']}  {elapsed}  {item['provider']} · {item['scope']}"
        elif not d["flows"] and not d["waits"] and not d.get("observations"):
            yield "  Start with dailies begin " + d["key"] + " planning"
        for f in d["flows"]:
            yield ribbon(f)
            yield "  STEP                  STATUS     RUNS     TOTAL      HISTORICAL MEDIAN"
            for s in f["steps"]:
                typical = duration(s["range"][1]) if s["range"] else "learning"
                yield f"  {s['name']:<21} {s['status']:<10} {s['attempts']:>4}  {duration(s['seconds']):>9}    {typical} · n={s['samples']}"
            yield "  ATTEMPTS"
            for a in f["attempts"]:
                yield f"  {clock(a['at'])} → {clock(a['end'])}  {a['name']}  {duration(a['seconds'])}  {a['outcome']}  @{identity(a)}  {a.get('detail') or ''} · {a.get('origin') or 'Source unknown'}"
            yield ""
        return
    yield "─" * w
    done, total = d["done"], d["total"]
    yield f"  {percent(done, total)} done   {meter(done, total, min(24, max(6, w - 47)))}   {done}/{total} tasks   ·   {total - done} left"
    yield (
        f"  Task estimate   {remaining(d)}"
        + ("  ·  " + d["reason"] if d["eta"] else "")
        + "   /   Active "
        + duration(d["times"]["active"])
    )
    if d["eta"]:
        yield (
            "  If uninterrupted   "
            + clock(d["at"] + d["eta"][0], "%a %H:%M")
            + "–"
            + clock(d["at"] + d["eta"][-1], "%a %H:%M")
        )
    if d["flows"]:
        yield "WORKFLOW   /   independent of task completion"
        for f in d["flows"]:
            yield ribbon(f)
    if d["blocked"]:
        yield "  ! " + " · ".join(d["blocked"])
    yield "─" * w
    yield (
        "TASKS   /   " + str(d["original"] if d["original"] is not None else total) + " originally planned"
    )
    for item in d["links"]:
        yield f"  {item['label'] or item['category']} · {item['url']}"
    tasks = {a["id"]: a for a in d["tasks"]}
    stack = [(a, 0) for a in reversed(d["tasks"]) if not a["parent"]]
    while stack:
        a, depth = stack.pop()
        stack.extend((tasks[i], depth + 1) for i in reversed(a["children"]))
        state = a["status"]
        if state == "dropped":
            continue
        mark = {
            "group": "▾",
            "done": "✓",
            "active": "▶",
            "todo": "○",
            "failed": "✗",
            "waiting": "!",
            "suspended": "Ⅱ",
            "stale": "?",
        }[state]
        suffix = (
            (str(a["done"]) + "/" + str(a["total"]))
            if state == "group"
            else ((" @" + identity(a)) if state == "active" else (" " + state if state != "done" else ""))
            + ("  " + duration(a["seconds"]) if a["seconds"] else "")
        )
        row = (
            "  " * (depth + 1)
            + mark
            + " #"
            + str(a["id"])
            + "  "
            + a["name"]
            + (" [test]" if a["test"] else "")
        )
        yield row + " " * max(2, w - len(row) - len(suffix) - 2) + suffix
        for label, field in [("Started", "started"), ("Paused", "paused_at"), ("Finished", "finished")]:
            if a[field] is not None:
                yield f"    {label} {clock(a[field], '%Y-%m-%d %H:%M:%S')}"
        if answer := a.get("answer"):
            yield f"    {answer['asked_by']} asked: {answer['question']}"
            yield f"    {answer['by']} answered: {answer['text']}"
        if state == "stale":
            yield "    Timer expired " + clock(a["expires"], "%Y-%m-%d %H:%M:%S")
        for item in a["links"]:
            yield f"    {item['label'] or item['category']} · {item['url']}"
    yield "─" * w
    yield "BURNDOWN   /   task changes   " + trend(d["changes"])
    yield "RECENT"
    for e in d["recent"]:
        yield "  " + event_text(e)[6:]


def board(projects, t, skip=0):
    done = sum(d["done"] for d in projects)
    total = sum(d["total"] for d in projects)
    yield f"DAILIES   /   {len(projects)} features   ·   {clock(t)}"
    if total:
        yield f"  {meter(done, total)}   {percent(done, total)} done   ·   {total - done} of {total} tasks left"
    if not projects:
        yield '  No matching work. Try dailies demo or dailies plan KEY "Title".'
    for d in projects:
        if skip:
            skip -= 1
            continue
        yield ""
        yield (
            title(d)
            + ("  /  " + ", ".join(d["users"]) if d["users"] else "")
            + ("  ·  " + str(len(d["prs"])) + " PRs" if d["prs"] else "")
        )
        if d.get("roadmap"):
            yield "  " + roadmap.describe(d["roadmap"])
        a, b = d["done"], d["total"]
        yield f"  {meter(a, b)}   {percent(a, b)} done  ·  {b - a}/{b} left  ·  {clock(last_change(d), '%b %d %H:%M')}"
        for s in d["steps"]:
            yield f"  ◆ {s['lane']} / {s['pos']}{s['name']}  {duration(s['seconds'])}  @{identity(s)}" + (
                "  · stale" if s["stale"] else ""
            )
        for task in d["running"]:
            yield "  ▶ " + task["name"] + "   @" + identity(task)
        if d["blocked"]:
            yield "  ! " + " · ".join(d["blocked"])


def board_window(projects, t, offset, height):
    # Skip entire offscreen issues, including their date formatting and live timers.
    from itertools import islice

    if not projects:
        return list(board(projects, t)), 0, 2
    header = 2 if any(d["total"] for d in projects) else 1
    sizes = [
        3 + bool(d.get("roadmap")) + len(d["steps"]) + len(d["running"]) + bool(d["blocked"])
        for d in projects
    ]
    count = header + sum(sizes)
    offset = max(0, min(count - height, offset))
    skip = 0
    pos = offset
    while skip < len(sizes) and pos >= header + sizes[skip]:
        pos -= sizes[skip]
        skip += 1
    return list(islice(board(projects, t, skip), pos, pos + height)), offset, count


def color(line):
    if "NO_COLOR" in os.environ or not sys.stdout.isatty():
        return line
    s = line.lstrip()
    shade = (
        "75"
        if s.startswith(("─", "┄"))
        else "215"
        if s.startswith(("▶", "◆"))
        else "209"
        if s.startswith(("!", "✗", "?"))
        else "79"
        if s.startswith(("✓", "━")) or "% done" in s
        else "111"
        if s.startswith(
            (
                "▾",
                "TASKS",
                "RECENT",
                "ACTIVITY",
                "BURNDOWN",
                "WORKFLOW",
                "TIMELINE",
                "TODAY",
                "DAILIES",
                "DAY TIMELINE",
                "FINISHED",
            )
        )
        else "252"
    )
    return "\033[38;5;" + shade + "m" + line + "\033[0m" if line else ""


def output(data, mode):
    w = min(105, shutil.get_terminal_size().columns - 1)
    for s in lines(data, mode, w):
        print(color(s))


def show_list(projects, *, now=None):
    for s in board(projects, time.time() if now is None else now):
        print(color(s))


def fit(text, w):
    n = 0
    for i, c in enumerate(text):
        n += 0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1
        if n > w - 1:
            return text[:i] + "…"
    return text


def draw_updates(rows, stream):
    if rows:
        stream.write("".join(rows))
        stream.flush()


def navigate(ch, selected, focus, mode, offset, count):
    """Apply one navigation action without touching the terminal or database."""
    if ch in (b"j", b"\x1b[B"):
        offset += 1
    elif ch in (b"k", b"\x1b[A"):
        offset -= 1
    elif ch == b"g":
        offset = 0
    elif ch == b"G":
        offset = count
    elif ch == b"0":
        focus = None
        mode = "show"
        offset = 0
    elif ch in (b"5", b"6"):
        mode = "prs" if ch == b"5" else "attention"
        if ch == b"6":
            focus = None
        offset = 0
    elif selected and ch in (b"\t", b"1", b"2", b"3", b"4", b"7", b"8"):
        current = next((r for r in selected if r["key"] == focus), None)
        if ch == b"\t":
            focus = selected[(selected.index(current) + 1) % len(selected) if current else 0]["key"]
        else:
            focus = current["key"] if current else selected[0]["key"]
            mode = {
                b"1": "show",
                b"2": "activity",
                b"3": "today",
                b"4": "timeline",
                b"7": "delivery",
                b"8": "sessions",
            }[ch]
        offset = 0
    return focus, mode, offset


def watch(store, keys, project, active, once, user=None, attention=False, initial=None):
    cache = {}
    revisions = {}
    rev = store.refresh(cache, keys=keys, projects=project, revisions=revisions)
    for key in keys:
        require(key in cache, "Unknown feature in this selection: " + key)
    selected = choose(cache, active, store.clock(), user, revisions=revisions)
    if once or sys.platform == "win32" or not (sys.stdin.isatty() and sys.stdout.isatty()):
        if attention:
            return print_attention(selected, False, now=store.clock())
        if initial or (len(keys) == 1 and selected):
            f = store.read(initial or keys[0])
            output(snapshot(f, "show", store.clock(), store.history(f)), "show")
        else:
            show_list(selected, now=store.clock())
        return
    import select
    import termios
    import tty

    from . import dashboard

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    offset = 0
    focus = initial or (keys[0] if len(keys) == 1 else None)
    mode = "attention" if attention else "show"
    version = store.db.execute("PRAGMA data_version").fetchone()[0]
    loaded = None
    previous = []
    dirty = True
    try:
        tty.setcbreak(fd)
        sys.stdout.write("\033[?1049h\033[?25l")
        while True:
            t = store.clock()
            w, h = shutil.get_terminal_size()
            w = max(10, (w or 80) - 1)
            h = max(2, h or 24)
            stamp = store.db.execute("PRAGMA data_version").fetchone()[0]
            if stamp != version or dirty:
                rev = store.refresh(cache, rev, keys, project, revisions=revisions)
                version = stamp
                dirty = False
            selected = choose(cache, active, t, user, revisions=revisions)
            current = next((r for r in selected if r["key"] == focus), None)
            data = None
            if current and mode not in ("prs", "attention"):
                if loaded is not cache[focus]:
                    feature = store.read(focus)
                    loaded = cache[focus]
                    sample_version = None
                if sample_version != version:
                    samples = store.history(feature)
                    sample_version = version
                data = snapshot(feature, mode, t, samples)
            screen, offset, count = dashboard.screen(selected, focus, data, mode, t, w, h, offset)
            dirty_rows = []
            for y, line in enumerate(screen):
                if y >= len(previous) or line != previous[y]:
                    dirty_rows.append(f"\033[{y + 1};1H" + line.rstrip() + "\033[K")
            draw_updates(dirty_rows, sys.stdout)
            previous = screen
            if not select.select([fd], [], [], 0.5)[0]:
                continue
            ch = os.read(fd, 16)
            if ch in (b"q", b"Q", b"\x03", b""):
                return
            focus, mode, offset = navigate(ch, selected, focus, mode, offset, count)
    finally:
        termios.tcsetattr(fd, termios.TCSANOW, old)
        sys.stdout.write("\033[?25h\033[?1049l")
        sys.stdout.flush()


def print_attention(rows, as_json, *, now=None, mine=None):
    items = attention_items(rows, time.time() if now is None else now, mine)
    if as_json:
        print(json.dumps(items, ensure_ascii=False))
        return
    print(f"ATTENTION   /   {len(items)} items")
    for item in items:
        print(f"  {item['key']}   {item['kind'].upper()}   {item['text']}   {duration(item['seconds'])}")


def print_gate(result, as_json):
    if as_json:
        print(json.dumps(result))
        return
    print(
        "REVIEW  / ",
        result["team"],
        " · revision",
        result["revision"],
        " · ",
        "PASS" if result["passed"] else "BLOCKED",
    )
    print("  Reported checks · local policy evaluation")
    if "rollout" in result:
        print(
            "  Local evaluation · rollout",
            result["rollout"],
            "· expires",
            datetime.fromtimestamp(result["expires"], timezone.utc).isoformat(),
        )
        if result["hold"]:
            print("  HOLD ·", result["hold"])
    if not result["prs"]:
        print("  Report a PR and its full commit hash with dailies pr --head.")
    for pr in result["prs"]:
        print(" ", pr["ref"], " · ", pr["head"] or "Missing head", " · ", str(pr["score"]) + "%")
        if pr.get("blocked_by_changes"):
            print("    BLOCKED   Changes requested on this revision")
        for check in pr["checks"]:
            evidence = check["evidence"]
            print(
                f"    {check['status'].upper():<8} {check['check']}  ·  {check['source']}  "
                + (identity(evidence) + "  " + evidence["detail"] if evidence else "")
            )
            if check["check"] in pr["advice"]:
                advice = pr["advice"][check["check"]]
                print("             AI suggestion ·", advice["outcome"], advice["detail"])
