"""A single-snapshot report of the explicitly selected local dashboard."""

import hashlib
import json
import os
import re
import tempfile
from collections import deque
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from statistics import median

from . import dashboards, privacy, rollup, sharing
from .tracker import Feature, band, require, task_sample

MAX_EVENTS = 100000


def backtest(samples):
    """At each start use only like tasks that had already finished."""
    finished = deque(sorted((end, duration) for _, end, duration in samples))
    prior = deque(maxlen=10)
    for start, _, actual in sorted(samples):
        while finished and finished[0][0] < start:
            prior.append(finished.popleft()[1])
        estimate = band(prior)
        if estimate:
            yield abs(actual - estimate[1])


def timing(db, keys, total):
    # Replay one issue at a time. Missing timings stay explicit, never zero.
    samples = []
    errors = []
    budget = MAX_EVENTS
    omitted = 0
    for key in keys:
        count = db.execute("SELECT count(*) FROM events WHERE feature=?", (key,)).fetchone()[0]
        if not count or count > budget:
            omitted += 1
            continue
        budget -= count
        events = db.execute("SELECT event FROM events WHERE feature=? ORDER BY seq", (key,))
        feature = Feature(json.loads(raw) for (raw,) in events)
        groups = {True: [], False: []}
        for task in feature.leaves():
            seconds = task_sample(task)
            if seconds is not None:
                samples.append(seconds)
                groups[task.test].append((task.spans[0][0], task.since, seconds))
        for group in groups.values():
            errors.extend(backtest(group))
    return dict(
        timed=len(samples),
        missing=total - len(samples),
        omitted_issues=omitted,
        median_seconds=median(samples) if samples else None,
        predictions=len(errors),
        mae_seconds=sum(errors) / len(errors) if errors else None,
    )


def capture(store, viewer, slug, revision):
    """Read the definition, membership and timing evidence at one SQLite snapshot."""
    dashboards.valid_id(slug)
    with store.db as db:
        db.execute("BEGIN")
        generation = sharing.permit(store)
        require(slug in dashboards.index(db, viewer), "Dashboard unavailable.")
        definition = dashboards.get(db, viewer, slug, revision)["definition"]
        members = []
        at = store.clock()
        result = dashboards.render(db, viewer, definition, at, members=members)
        require(not result["unmatched"], "Resolve missing dashboard selections before exporting.")
        totals = rollup.progress(members)
        result.update(
            title=definition["title"],
            revision=revision,
            totals=totals,
            timing=timing(db, [r["key"] for r in members if r["done"]], totals["done"]),
        )
        # Selectors, unrelated event sequence numbers, raw notes and viewer IDs stay local.
        privacy.screen(result, "dashboard report")
        result["capture_id"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
        return generation, result


def seconds(value):
    return "Insufficient data" if value is None else f"{value:,.2f} s"


def sections(report):
    t = report["totals"]
    stats = report["timing"]
    yield (
        "Delivery",
        [
            f"{t['done']} of {t['total']} tasks complete · {t['total'] - t['done']} left",
            f"{t['delivered']} of {t['issues']} issues delivered · {t['unplanned']} without tasks",
        ],
    )
    yield (
        "Timing evidence",
        [
            f"{stats['timed']} measured tasks · {stats['missing']} completed tasks without usable timing",
            f"Median active time · {seconds(stats['median_seconds'])}",
            f"Historical backtest · {stats['predictions']} comparisons · Mean absolute error · {seconds(stats['mae_seconds'])}",
            "Each comparison uses the median of 3–10 earlier completed tasks of the same type on that issue. Test tasks are separate. This is a retrospective estimate.",
            "Subsecond and idle-capped timings are excluded.",
            f"{stats['omitted_issues']} issues with completed work omitted from timing analysis (missing history or event budget).",
        ],
    )
    for widget in report["widgets"]:
        data = widget["value"]
        if widget["type"] == "states":
            yield "Issue status", [f"{key} · {count}" for key, count in data.items()]
        if widget["type"] == "issues":
            yield (
                "Work list",
                [
                    f"{row['key']} · {row['title']} · {row['done']}/{row['total']} · {row['status']}"
                    for row in data["items"]
                ],
            )
        if widget["type"] == "requests":
            yield (
                "Requests for this viewer",
                [f"{row['key']} · #{row['task']} · {row['title']}" for row in data["items"]],
            )


def render(report, web):
    def safe(value):
        value = escape(str(value))
        return value if web else re.sub(r"([\\`*_\[\]{}()#+!|~>-])", r"\\\1", value)

    title = safe(report["title"])
    when = datetime.fromtimestamp(report["captured"], timezone.utc).strftime("%d %b %Y · %H:%M:%S UTC")
    meta = f"Layout v{report['revision']} · {when} · Snapshot {report['capture_id']}"
    counts = report["totals"]
    if web:
        rate = f"{counts['done'] * 100 // counts['total']}%" if counts["total"] else "—"
        lines = [
            """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Dailies · """
            + title
            + """</title><style>
:root{color-scheme:light dark}body{font:16px/1.55 system-ui;max-width:820px;margin:auto;padding:5vw;overflow-wrap:anywhere;background:light-dark(#f7faf9,#14232d);color:light-dark(#152931,#e9f5f4)}
h1{font:clamp(36px,6vw,64px)/1.1 Georgia;margin:.5em 0}h2{font-size:20px;border-top:1px solid #7899;padding-top:1em}
ul{padding-left:1.2em}li{padding:.25em 0}li::marker{color:#399580}
footer{border-top:1px solid #7899;margin-top:32px;padding-top:16px}
small{font:13px/1.55 system-ui;color:light-dark(#435965,#b4cbd4)}footer small{font-family:monospace}b{color:light-dark(#076456,#91ebcb)}
.summary{display:flex;gap:2em;align-items:center;flex-wrap:wrap;margin-top:28px}
.summary b{font:clamp(48px,8vw,86px) Georgia;letter-spacing:-.05em}
progress{width:min(100%,440px);display:block;accent-color:#319679}
@media print{section{break-inside:avoid}}
</style><main><b>/// Dailies</b>""",
            f"<h1>{title}</h1><small>Layout v{report['revision']} · {when}</small>",
            f"""<div class="summary"><b>{rate}</b><div>Tasks done · {counts["done"]} of {counts["total"]}<progress aria-label="Tasks complete" value="{counts["done"]}" max="{counts["total"] or 1}"></progress></div></div>""",
        ]
    else:
        lines = ["# " + title, "", safe(meta), ""]
    for heading, values in sections(report):
        lines.append(f"<section><h2>{heading}</h2><ul>" if web else "## " + heading + "\n")
        for value in values or ["None"]:
            lines.append(f"<li>{safe(value)}</li>" if web else "- " + safe(value))
        lines.append("</ul></section>" if web else "")
    if web:
        lines.append(
            f"<footer><small>Snapshot ID<br>{safe(report['capture_id'])}</small></footer></main></html>"
        )
    return "\n".join(lines) + "\n"


def export(store, viewer, slug, revision, output):
    root = Path(output).expanduser()
    require(
        root.parent.is_dir() and not root.exists() and not root.is_symlink(),
        "Choose a new report directory under an existing folder.",
    )
    generation, report = capture(store, viewer, slug, revision)
    files = {"report.html": render(report, True), "report.md": render(report, False)}
    privacy.screen(files, "rendered dashboard report")
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        sharing.permit(store, generation)
        with tempfile.TemporaryDirectory(dir=root.parent, prefix=".dailies-") as temp:
            for name, text in files.items():
                (Path(temp) / name).write_text(text, encoding="utf-8")
            require(not root.exists() and not root.is_symlink(), "Output already exists.")
            os.rename(temp, root)
    return dict(
        capture_id=report["capture_id"], revision=revision, output=str(root), timing=report["timing"]
    )
