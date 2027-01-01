"""Local, atomic status publication. Templates are text with named placeholders."""

import html
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from string import Template

from . import privacy, sharing
from .display import clock, duration, percent, remaining
from .export_style import PAGE
from .reports import snapshot
from .tracker import Error, require

REPLACE_WAIT = 2  # Seconds.


def render(data, template, web):
    def escape(value):
        text = html.escape(str(value), quote=True)
        return text if web else re.sub(r"([\\\x60*_\[\]{}()#+!|~>-])", r"\\\1", text)

    def listing(items):
        text = [escape(s) for s in items]
        if not text:
            return "None"
        return (
            "<ul>" + "".join(f"<li>{s}</li>" for s in text) + "</ul>"
            if web
            else "\n".join("- " + s for s in text)
        )

    plan = data["delivery"]
    gate = data["gate"]
    review = "No policy" if not gate else "Passed" if gate["passed"] else "Checks outstanding"
    if gate and "rollout" in gate:
        review = escape(f"Local · rollout {gate['rollout']} · {gate['hold'] or review}")
    checks = (
        []
        if not gate
        else [
            pr["ref"]
            + " · "
            + str(pr["score"])
            + "% · "
            + ("Blocked · changes requested · " if pr.get("blocked_by_changes") else "")
            + ", ".join(c["check"] + " " + c["status"] for c in pr["checks"])
            for pr in gate["prs"]
        ]
    )
    fields = {k: escape(data[k]) for k in ("project", "key", "title", "status", "done", "left", "total")}
    fields.update(
        {k: duration(data["times"][k]) for k in ("active", "wait_only", "paused", "untracked", "elapsed")}
    )
    fields.update(
        progress=percent(data["done"], data["total"]),
        updated=time.strftime("%b %d, %Y · %H:%M:%S %Z", time.localtime(data["at"])),
        estimate=escape(remaining(data)),
        team=escape(data.get("team") or "Local"),
        next_stage=escape(plan["next"] or ("Complete" if plan["finished"] else "No stages configured")),
        delivery=f"{plan['done']} / {plan['total']}" if plan["total"] else "—",
        working=listing(data["working"]),
        tasks=listing(
            f"#{task['id']}  {task['name']} · {task['status']}"
            for task in data["tasks"]
            if not task["children"] and task["status"] != "dropped"
        ),
        prs=listing(pr["ref"] + " · " + pr["status"] for pr in data["prs"]),
        gate=review,
        style=PAGE,
        checks=listing(checks),
        stages=listing(stage["name"] + " · " + stage["status"] for stage in data["stages"]),
    )
    try:
        return Template(template).substitute(fields)
    except (KeyError, ValueError) as exc:
        raise Error(f"Invalid report placeholder: {exc}") from exc


def replace(source, target) -> None:
    """Put a finished file in place. Windows refuses while a sync client or a reader has the old one open."""
    deadline = time.monotonic() + REPLACE_WAIT
    while True:
        try:
            return os.replace(source, target)
        except PermissionError:
            if sys.platform != "win32" or time.monotonic() >= deadline:
                raise
            time.sleep(0.05)


def write_snapshot(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
    )
    try:
        with tmp:
            tmp.write(body)
        replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def publish(store, key, output, template=None, watch=False, interval=None):
    path = Path(output).expanduser()
    suffix = path.suffix.lower()
    require(suffix in (".md", ".html"), "Choose an .md or .html output file.")
    source = Path(template).expanduser() if template else Path(__file__).with_name("status" + suffix)
    require(source.resolve() != path.resolve(), "Keep the template and output separate.")
    require(interval is None or interval >= 1, "Refresh interval must be at least one second.")
    generation = sharing.permit(store)
    revision = 0
    due = 0
    while True:
        sharing.permit(store, generation)
        latest = store.refresh({}, revision, keys=[key])
        require(latest, "Unknown feature.")
        if not revision or (watch and latest != revision) or (interval and time.monotonic() >= due):
            feature = store.read(key)
            now = store.clock()
            report = snapshot(feature, "show", now, store.history(feature))
            report["stages"] = feature.delivery.report(now)
            template_body = source.read_text(encoding="utf-8")
            privacy.screen((report, template_body), "report")
            body = render(report, template_body, suffix == ".html")
            privacy.screen(body, "rendered report")
            with store.db:
                store.db.execute("BEGIN IMMEDIATE")
                sharing.permit(store, generation)
                write_snapshot(path, body)
            print(f"{clock(now)}  {key}  →  {path}", flush=True)
            revision = latest
            if not watch and interval is None:
                return
            due = time.monotonic() + (interval or 0)
        time.sleep(0.5 if watch else interval)
