"""One explicitly scoped, offline snapshot of approved release progress."""

from datetime import datetime, timezone
from html import escape
from pathlib import Path

from . import privacy, sharing
from .milestones import Project, roadmap
from .rollouts import private_file
from .tracker import require

_STYLE = """
:root{color-scheme:light dark;--accent:#076553;--rule:#cddcda;--muted:#415957;
background:#f7faf9;color:#182d30;font:16px/1.5 system-ui,sans-serif}
@media(prefers-color-scheme:dark){
:root{background:#14232d;color:#ebf3f5;--accent:#98efd0;--rule:#39525e;--muted:#b6cbd3}}
body{margin:0 auto;max-width:56rem;padding:clamp(1rem,5vw,4rem);overflow-wrap:anywhere}
h1,.rate{font:normal clamp(2rem,6vw,3.6rem)/1.1 Georgia,serif;letter-spacing:-.035em}
h1{margin:.35em 0}p{margin:.35em 0;color:var(--muted)}
.rate{font-size:clamp(3.5rem,10vw,6rem);color:var(--accent)}
header,li,footer{padding:1.25rem 0;border-top:1px solid var(--rule)}
header{margin-top:2rem}ul{padding:0;margin:0;list-style:none}
li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.4rem 1rem;align-items:center}
b,strong{font-variant-numeric:tabular-nums}strong{color:var(--accent);white-space:nowrap}
progress{display:block;width:100%;grid-column:1/-1;accent-color:var(--accent);height:.8rem}
footer{font-size:.925rem}li,header{break-inside:avoid}
"""


def _row(group: dict) -> str:
    privacy.screen(group["name"], "milestone name")
    name = escape(group["name"])
    done, total = group["done"], group["total"]
    progress = (
        f'<progress aria-label="{name}" value="{done}" max="{total}"></progress>'
        if total
        else '<span style="grid-column:1/-1">No tasks</span>'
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
<body><main><p>Dailies · Release roadmap · {escape(report["approved"])}</p>
<h1>{escape(report["project"])}</h1><p>Snapshot · {captured}</p>
<header><div class="rate">{rate}</div>
<b>{summary["done"]} of {summary["total"]} tasks done</b>
<p>{summary["left"]} left · {summary["blocked"]} blocked</p></header>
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
