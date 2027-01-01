"""One explicitly scoped, offline snapshot of approved release progress."""

from datetime import datetime, timezone
from html import escape
from pathlib import Path

from . import privacy, sharing
from .export_style import PAGE
from .milestones import Project, roadmap
from .rollouts import private_file
from .tracker import require

_STYLE = PAGE + (
    ".rate{font-size:clamp(48px,10vw,88px);font-weight:800;line-height:1;letter-spacing:-.05em;margin-top:24px}"
    "li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px 16px;align-items:center}"
    "progress,li>span{grid-column:1/-1}strong{white-space:nowrap}"
)


def _row(group: dict) -> str:
    privacy.screen(group["name"], "milestone name")
    name = escape(group["name"])
    done, total = group["done"], group["total"]
    progress = (
        f'<progress aria-label="{name}" value="{done}" max="{total}"></progress>'
        if total
        else "<span>No tasks</span>"
    )
    return (
        f"<li><b>{name}</b><strong>{done} / {total}</strong>{progress}"
        f"<small>{group['left']} left · {group['blocked']} blocked</small></li>"
    )


def render(report: dict, summary: dict, captured: str) -> str:
    """Include only the selected names and counts. No embedded issue or task data."""
    privacy.screen(report["project"], "project name")
    selected = set(summary["included"])
    rows = "".join(_row(group) for group in report["milestones"] if group["id"] in selected)
    rate = f"{summary['percent']}%" if summary["percent"] is not None else "No tasks"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Release roadmap · Dailies</title><style>{_STYLE}</style></head>
<body><header><p>Dailies · Release roadmap · {escape(report["approved"])}</p>
<h1>{escape(report["project"])}</h1><p>Snapshot · {captured}</p></header>
<main><div class="rate">{rate}</div>
<b>{summary["done"]} of {summary["total"]} tasks done</b>
<p>{summary["left"]} left · {summary["blocked"]} blocked</p>
<ul aria-label="Selected milestones">{rows}</ul>
<footer>Only selected milestones count. Task completion does not confirm delivery.</footer>
</main></body></html>"""


def export(view: Project, releases: list[str], output: str) -> dict:
    """Create a private file once, checking the publication generation again at write time."""
    path = Path(output).expanduser()
    require(releases, "Select at least one approved milestone with --release ID.")
    require(path.suffix.lower() == ".html", "Choose a new .html file.")
    store = view.store
    generation = sharing.permit(store)
    report = view.run()
    summary = roadmap(report, releases)
    require(
        not summary["missing"] and not summary["changed"],
        "Review missing or changed milestones before exporting.",
    )
    captured = datetime.fromtimestamp(report["at"], timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    body = render(report, summary, captured)
    privacy.screen(body, "roadmap")
    selected = set(summary["included"])
    features = {
        task["feature"]
        for group in report["milestones"]
        if group["id"] in selected
        for task in group["tasks"]
    }
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        sharing.permit(store, generation)
        view.verify_capture(report["approved"], features)
        private_file(path, lambda tmp: tmp.write_text(body, encoding="utf-8"))
    return dict(
        output=str(path),
        captured=captured,
        approved=report["approved"],
        milestones=len(summary["included"]),
    )
