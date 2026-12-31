"""Loopback dashboard. Local edits require explicit opt-in."""

import getpass
import json
import os
import sqlite3
import time
import traceback
import webbrowser
from contextlib import closing
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from . import (
    artifacts,
    changelog,
    continuity,
    dashboards,
    decisions,
    discussions,
    file_limits,
    handoff,
    hierarchy,
    hook_scope,
    inbox,
    live_board,
    live_tools,
    pages,
    photos,
    pictures,
    preflight,
    reports,
    repository_evidence,
    roadmap,
    seen,
    settings,
    sharing,
    shifts,
    sources,
    status_updates,
    team,
    team_view,
    upgrade,
    vault,
    web_activity,
    web_forecast,
    web_overview,
)
from .demo import (
    activity_demo,
    forecast_demo,
    hierarchy_demo,
    milestone_demo,
    preflight_demo,
    repository_demo,
    review_demo,
    team_demo,
)
from .demo import demo as seed_demo
from .storage import Store, description
from .tracker import Error, is_routine, require, web_url

ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/locked.html": ("locked.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css"),
    "/start.js": ("start.js", "text/javascript"),
    "/shared.css": ("shared.css", "text/css"),
    "/shared.js": ("shared.js", "text/javascript"),
    "/tour.js": ("tour.js", "text/javascript"),
    "/app.js": ("app.js", "text/javascript"),
    "/pages.js": ("pages.js", "text/javascript"),
    "/now": ("now.html", "text/html; charset=utf-8"),
    "/now.css": ("now.css", "text/css"),
    "/now.js": ("now.js", "text/javascript"),
    "/pictures.css": ("pictures.css", "text/css"),
    "/pictures.js": ("pictures.js", "text/javascript"),
    "/rethink-sans.woff2": ("rethink-sans.woff2", "font/woff2"),
    "/fraunces-headline.woff2": ("fraunces-headline.woff2", "font/woff2"),
    "/releases.json": ("releases.json", "application/json"),
    "/split.css": ("split.css", "text/css"),
    "/split.js": ("split.js", "text/javascript"),
    "/schibsted-grotesk.woff2": ("schibsted-grotesk.woff2", "font/woff2"),
}
PAGE_SIZE = 60


def local_user():
    return os.environ.get("DAILIES_USER") or getpass.getuser()


def portfolio(store, params, now, viewer, root, priorities_by_issue, *, sample=False):
    """Page through summaries. Only replay events for the selected issue."""
    project = params.get("project", "")
    search = params.get("q", "").casefold().strip()
    page = int(params.get("page", 0))
    require(0 <= page < 10**7, "Invalid page")
    projects = [
        row[0] for row in store.db.execute("SELECT DISTINCT project FROM summaries ORDER BY project")
    ]
    where, values = (" WHERE project=?", [project]) if project else ("", [])
    store.db.create_function("matches_user", 1, lambda name: name.casefold() == viewer.casefold())
    waiting = "EXISTS (SELECT 1 FROM json_each(body, '$.requests') WHERE matches_user(json_extract(value, '$.on')))"
    count = store.db.execute("SELECT count(*) FROM summaries WHERE " + waiting).fetchone()[0]
    mine = params.get("mine") == "1" and params.get("view", "work") == "work"
    if mine:
        where += (" AND " if where else " WHERE ") + waiting
    if search:
        store.db.create_function(
            "matches",
            1,
            lambda body: web_activity.matches(json.loads(body), search),
        )
        where += (" AND " if where else " WHERE ") + "matches(body)"
    filters = params.get("status", "") if params.get("view", "work") == "work" else ""
    delivery = params.get("delivery", "") if params.get("view", "work") == "work" else ""
    if filters or delivery:
        statuses = reports.status_selection(filters.split(",")) if filters else set(reports.ISSUE_STATES)
        if delivery:
            require(delivery in reports.DELIVERY_FILTERS, "Unknown delivery filter.")
            # Mirror reports.delivery_bucket using the same live status as the sidebar.
            if delivery == "delivered":
                statuses.intersection_update({"delivered"})
            else:
                statuses.discard("delivered")
                where += (
                    " AND " if where else " WHERE "
                ) + "(COALESCE(json_extract(body,'$.delivery.total'),0)>0) = ?"
                values.append(int(delivery == "pending"))
        # Mirror reports.choose before pagination. An expired timer can
        # change status without another event arriving. Skip table-valued
        # JSON scans for idle issues and expand only the timers when present.
        where += (
            (" AND " if where else " WHERE ")
            + """
            CASE WHEN json_extract(body,'$.status') != 'paused' AND
                (json_array_length(body,'$.running') OR json_array_length(body,'$.steps')) AND (
                EXISTS(SELECT 1 FROM json_each(json_extract(body,'$.running')) WHERE json_extract(value,'$.expires') < ?)
                OR EXISTS(SELECT 1 FROM json_each(json_extract(body,'$.steps')) WHERE json_extract(value,'$.expires') < ?)
            ) THEN 'stale' ELSE json_extract(body,'$.status') END IN (SELECT value FROM json_each(?))"""
        )
        values.extend([now, now, json.dumps(sorted(statuses))])
    total = store.db.execute("SELECT count(*) FROM summaries" + where, values).fetchone()[0]
    # A resolved request can remove the last row on the page during live refresh.
    page = min(page, max(0, total - 1) // PAGE_SIZE)
    # A delayed import may have a newer sequence but an older event timestamp.
    # Order the entire filtered set before taking a page, with a deterministic tie break.
    updated = "COALESCE(json_extract(body, '$.change_at'), json_extract(body, '$.updated'))"
    sequence = "COALESCE(json_extract(body, '$.change_seq'), revision)"
    ordering = {
        "recent": f"{updated} DESC, {sequence} DESC",
        "oldest": f"{updated} ASC, {sequence} ASC",
        "project": f"project COLLATE NOCASE, project, {updated} DESC, {sequence} DESC",
    }
    # Only fixed identifiers from the shared ordering contract reach SQL.
    for name, field in roadmap.SORTS.items():
        value = f"json_extract(body, '$.roadmap.{field}')"
        ordering[name] = f"{value} ASC NULLS LAST, feature"
    sort = params.get("sort", "recent")
    require(sort in ordering, "Unknown issue order.")
    filter_values = values.copy()
    rank = ""
    if priorities_by_issue and sort not in roadmap.SORTS:
        rank = """CASE WHEN feature IN (SELECT value FROM json_each(?)) THEN 0
                      WHEN feature IN (SELECT value FROM json_each(?)) THEN 2 ELSE 1 END, """
        for state in settings.SETTINGS[settings.PRIORITY].values[1:]:
            values.append(json.dumps([key for key, value in priorities_by_issue.items() if value == state]))
    query = f"SELECT feature,revision,body FROM summaries{where} ORDER BY {rank}{ordering[sort]} LIMIT ? OFFSET ?"
    records = store.db.execute(query, [*values, PAGE_SIZE, page * PAGE_SIZE])
    summaries = {key: dict(json.loads(body), sequence=seq) for key, seq, body in records}
    rows = reports.choose(summaries, False, now, preserve_order=True)
    selected = params.get("key")
    if (mine or filters or delivery) and selected and selected not in summaries:
        # A change in order can move a matching issue off the current page.
        if not store.db.execute(
            f"SELECT 1 FROM summaries{where} AND feature=?", [*filter_values, selected]
        ).fetchone():
            selected = None
    return issue_page(
        rows,
        viewer,
        root,
        now,
        projects=projects,
        page=page,
        total=total,
        count=count,
        selected=selected,
        priorities_by_issue=priorities_by_issue,
        mine=mine and continuity.visible(sample),
    )


def overview_page(rows, revisions, params, viewer, root, now, *, presorted):
    """Keep portfolio aggregation in scan order and reuse the ordered briefing rows."""
    page = int(params.get("page", 0))
    require(0 <= page < 10**7, "Invalid page")
    project = params.get("project", "")
    projects = sorted({row["project"] for row in rows})
    who = viewer.casefold()
    waiting = sum(
        1 for row in rows if row.get("requests") and any(w["on"].casefold() == who for w in row["requests"])
    )
    members = [r for r in rows if r["project"] == project] if project else rows
    if not presorted:
        if not project:
            members = rows.copy()
        reports.sort_recent(members, revisions)
    total = len(members)
    page = min(page, max(0, total - 1) // PAGE_SIZE)
    start = page * PAGE_SIZE
    visible = [dict(r, sequence=revisions[r["key"]]) for r in members[start : start + PAGE_SIZE]]
    return issue_page(
        visible,
        viewer,
        root,
        now,
        projects=projects,
        page=page,
        total=total,
        count=waiting,
        selected=params.get("key"),
        priorities_by_issue={},
        mine=False,
    )


def issue_page(
    rows, viewer, root, now, *, projects, page, total, count, selected, priorities_by_issue, mine
):
    fields = ("key", "title", "project", "status", "done", "total")
    return {
        "viewer": viewer,
        "waitingCount": count,
        "selected": selected,
        "projects": projects,
        "count": total,
        "pageSize": PAGE_SIZE,
        "page": page,
        "rows": [
            dict(
                {name: row[name] for name in fields},
                **({"roadmap": roadmap.public(row["roadmap"])} if row.get("roadmap") else {}),
                **({"inbox": continuity.inbox(row, viewer)} if mine else {}),
                updated=row.get("change_at", row["updated"]),
                priority=priorities_by_issue.get(row["key"], "normal"),
                unread=seen.changed(root, row["key"], row.get("change_seq", row["sequence"])),
                running=bool(row["working"]) or row.get("tool_expires", 0) >= now,
                mine=any(w["on"].casefold() == viewer.casefold() for w in row.get("requests", [])),
            )
            for row in rows
        ],
    }


def page_settings(path, sample):
    """Read shared settings for a page that shows no single issue. Team also works without a workspace."""
    if sample:
        return None
    try:
        return settings.current(settings.read(settings.location(path, local_user())))
    except (Error, sqlite3.Error):
        return None  # The page keeps its own choice. Run dailies settings to see the problem.


def list_page(path, params, etag, sample, daily, board, now):
    """Answer a page that lists issues, projects or people."""
    store = Store(path, read_only=True)
    with closing(store.db):
        store.db.execute("BEGIN")
        source = store.db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        viewer = "Riley" if sample else local_user()
        chosen, priorities, root = None, None, None
        if not sample and not vault.selected(path):
            root = seen.folder(path, source, viewer)
            personal = seen.folder(path, source, viewer, area="settings")
            try:
                chosen = settings.current(settings.read(personal))
                priorities = settings.by_issue(settings.load(personal, settings.PRIORITY))
            except Error:
                pass  # The page keeps its own choice. Run dailies settings to see the problem.
        places = {key: row["value"] for key, row in (priorities or {}).items()}
        status, tag, data = pages.page(
            store, params, viewer, now, etag, daily, board, priorities=places, root=root, chosen=chosen
        )
        if status == 200:
            data.update(demo=sample, priorityEnabled=priorities is not None)
            pauses, _ = sharing.state(store.db)
            if pauses:
                data["publicationPauses"] = pauses
            if chosen:
                data["settings"] = chosen
        return status, tag, data


def fault(exc: Exception) -> str:
    """Name an unexpected failure and its place. The message itself could quote somebody's work."""
    last = traceback.extract_tb(exc.__traceback__)[-1]
    place = f"{type(exc).__name__}, {Path(last.filename).name} line {last.lineno}"
    return f"Dailies is running, but this page failed ({place}). Your work is safe."


def view(
    path,
    query,
    etag,
    sample,
    daily=None,
    milestones=None,
    activity=None,
    forecasts=None,
    shared=None,
    *,
    sample_time=None,
    board=None,
):
    params = {key: values[0] for key, values in parse_qs(query).items()}
    mode = params.get("view", "work")
    # Demo chapters refer to specific attempts in a fixed time window.
    now = sample_time if sample and sample_time is not None else time.time()
    if mode == "team":
        snapshots, warnings = shared.read(now) if shared else ([], [])
        revisions = sorted((doc["source"], doc["revision"], doc["published"]) for doc in snapshots)
        signed = bool(shared and shared.trust_path)
        encrypted = bool(shared and shared.recipient)
        chosen = page_settings(path, sample)
        revision = (query, revisions, warnings, signed, encrypted, int(now // 30), chosen)
        tag = '"' + sha256(repr(revision).encode()).hexdigest() + '"'
        if tag == etag:
            return 304, tag, None
        board = team_view.dashboard(snapshots, warnings, now, params)
        data = dict(team=board, configured=bool(shared), signed=signed, encrypted=encrypted, demo=sample)
        if chosen:
            data["settings"] = chosen
        return 200, tag, data
    if mode == "now":
        if not vault.selected(path) and not path.is_file():
            return 200, "", dict(projects=[], demo=sample)
        store = Store(path, read_only=True)
        with closing(store.db):
            store.db.execute("BEGIN")
            viewer = "Riley" if sample else local_user()
            chosen = page_settings(path, sample)
            status, tag, report = live_board.page(store, params, viewer, now, etag, daily, board, chosen)
            if report is not None:
                report["demo"] = sample
                if chosen:
                    report["settings"] = chosen
            return status, tag, report
    if mode in pages.MODES:
        if not vault.selected(path) and not path.is_file():
            return 200, "", dict(projects=[], demo=sample)
        return list_page(path, params, etag, sample, daily, board, now)
    if mode == "attachment-budget":
        require(not sample and (vault.selected(path) or path.is_file()), "Local budget unavailable.")
        store = Store(path, read_only=True)
        with closing(store.db):
            store.db.execute("BEGIN")
            feature = store.read(params.get("key", ""))
            require(feature.key, "Unknown issue.")
            rules = file_limits.effective(store.db, feature, now)
            return 200, "", dict(usage=rules.get("project_usage"), source=rules["source"])
    if mode == "storage":
        from . import space

        require(not sample, "Storage is available in local workspaces only.")
        report = space.inspect(path, int(params.get("reserve", 0)), details=params.get("breakdown") == "1")
        return (503 if "error" in report else 200), "", report
    if mode == "withdrawal":
        require(not sample and (vault.selected(path) or path.is_file()), "Delivery status unavailable.")
        store = Store(path, read_only=True)
        with closing(store.db):
            return 200, "", hook_scope.report(store, params.get("key", ""), params.get("note", ""))
    if mode == "insights":
        from . import dashboard_reports

        require(not sample and not vault.selected(path) and path.is_file(), "Insights unavailable.")
        store = Store(path, read_only=True)
        with closing(store.db):
            _, report = dashboard_reports.capture(
                store, local_user(), params.get("id"), int(params.get("revision", 0))
            )
            return 200, "", {key: report[key] for key in ("timing", "captured", "totals")}
    if mode == "views":
        require(not sample and (vault.selected(path) or path.is_file()), "Local dashboards unavailable.")
        store = Store(path, read_only=True)
        with closing(store.db):
            store.db.execute("BEGIN")
            try:
                revision = int(params["revision"]) if "revision" in params else None
            except ValueError:
                return 400, "", {"error": "Choose a positive revision."}
            if params.get("remaining") == "1":
                try:
                    result = dashboards.remaining(store, local_user(), params.get("id"), revision, now)
                except Error as exc:
                    return 400, "", {"error": str(exc)}
                return 200, "", result
            result = dashboards.read(
                store.db, local_user(), now, params.get("id"), revision, int(params.get("page", 1))
            )
            if "definition" in result and not vault.selected(path):
                result["template"] = dashboards.template(result["definition"])
            return 200, "", result
    if mode == "photo":
        require(not sample and photos.mode(vault.selected(path)) != "initials", "Photo unavailable.")
        store = Store(path, read_only=True)
        with closing(store.db):
            return 200, "", dict(image=photos.read(store.db, local_user()))
    if mode == "inbox":
        require(not sample and (vault.selected(path) or path.is_file()), "Inbox unavailable.")
        store = Store(path, read_only=True)
        with closing(store.db):
            store.db.execute("BEGIN")
            report = inbox.query(
                store.db, local_user(), now, params.get("filter", "all"), int(params.get("page", 1))
            )
            report["profile"]["photo_mode"] = photos.mode(store.workspace)
            report["handoffPreview"] = continuity.handoff_enabled()
            return 200, "", report
    if mode == "thread":
        require(not sample and (vault.selected(path) or path.is_file()), discussions.UNAVAILABLE)
        store = Store(path, read_only=True)
        with closing(store.db):
            store.db.execute("BEGIN")
            report = discussions.read(
                store.db,
                params.get("key"),
                local_user(),
                params.get("message"),
                int(params["page"]) if "page" in params else None,
            )
            return 200, "", report
    if mode == "lookup":
        require(not sample and (vault.selected(path) or path.is_file()), "Local search unavailable.")
        store = Store(path, read_only=True)
        with closing(store.db):
            store.db.execute("BEGIN")
            return (
                200,
                "",
                decisions.search(
                    store.db,
                    params.get("q", ""),
                    project=params.get("project", ""),
                    key=params.get("key", ""),
                    uid=params.get("decision", ""),
                    page=int(params.get("page", 0)),
                ),
            )
    if mode == "handoff":
        require(
            continuity.handoff_enabled() and not sample and (vault.selected(path) or path.is_file()),
            "Handoff preview unavailable.",
        )
        store = Store(path, read_only=True)
        with closing(store.db):
            store.db.execute("BEGIN")
            key = params.get("key", "")
            issue = store.read(key)
            shift = shifts.status(issue)
            pin = params.get("pin")
            state = shift["current"]
            shift.update(shifts.timing(state, now))
            if params.get("shift") == "1" and state and state["operation"] not in shifts.ENDING:
                pin = state.get("return_pin", state["request_pin"])
            report = handoff.preview_issue(store, issue, pin)
            focused = params.get("remaining") == "1"
            extra = {}
            if focused:
                draft = handoff.remaining(report)["draft"]
                extra["remaining"] = {
                    k: draft[k] for k in ("title", "tasks", "done", "total", "remaining", "delivery")
                }
            return (
                200,
                "",
                dict(
                    shift=shift,
                    shift_next=shift.get("next_actor"),
                    shift_action=shift.get("prompt"),
                    pin=report["pin"],
                    text="" if focused else handoff.render(report),
                    **extra,
                    comparison=handoff.comparison(report),
                    outdated=report["outdated"],
                ),
            )
    require(mode in ("work", "portfolio", "briefing", "activity", "forecast"), "Unknown view.")
    if not vault.selected(path) and not path.exists():
        return 200, "", {"rows": [], "count": 0, "projects": [], "demo": sample}
    graph_requested = mode == "work" and "dependencies" in params
    snapshots, warnings = shared.read(now) if graph_requested and shared else ([], [])
    store = Store(path, read_only=True)
    with closing(store.db):
        store.db.execute("BEGIN")
        source = store.db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        sequence = store.latest_sequence()
        project = params.get("project", "")
        plan_revision = None
        if mode in ("portfolio", "briefing") and project:
            plan_revision = store.db.execute(
                "SELECT max(revision) FROM milestone_plans WHERE project=? AND approved IS NOT NULL",
                (project,),
            ).fetchone()[0]
        # Approving a plan does not advance the issue event sequence. Work can
        # select an issue from any project, including the first matching result.
        if mode == "work":
            plan_revision = dict(
                store.db.execute(
                    "SELECT project, max(revision) FROM milestone_plans WHERE approved IS NOT NULL GROUP BY project"
                )
            )
        viewer = "Riley" if sample else local_user()
        root = None if sample or vault.selected(path) else seen.folder(path, source, viewer)
        chosen, chosen_priorities = None, None
        if root is not None:
            personal = seen.folder(path, source, viewer, area="settings")
            try:
                chosen = settings.current(settings.read(personal))
                if mode == "work":
                    chosen_priorities = settings.by_issue(settings.load(personal, settings.PRIORITY))
            except Error:
                pass  # The page keeps its own choice. Run dailies settings to see the problem.
        priority_enabled = chosen_priorities is not None
        saved_priorities = {
            key: row["value"] for key, row in (chosen_priorities or {}).items() if row["value"] != "normal"
        }
        live_revision = (
            live_tools.revision(store.db) if not sample and mode in ("work", "activity") else None
        )
        pauses, _ = sharing.state(store.db)
        revision = (
            pauses,
            source,
            sequence,
            live_revision,
            sources.revision(store.db),
            [(d["source"], d["revision"], d["published"]) for d in snapshots],
            warnings,
            plan_revision,
            int(now // 30),
            query,
            viewer,
            seen.version(root) if root else None,
            continuity.visible(sample),
            continuity.handoff_enabled(),
            chosen_priorities,
            chosen,
        )
        tag = '"' + sha256(repr(revision).encode()).hexdigest() + '"'
        if tag == etag:
            return 304, tag, None
        if mode in ("portfolio", "briefing"):
            scope = (project,) if mode == "briefing" and project else ()
            daily = daily or web_overview.DailyCache()
            summaries, revisions = daily.summaries(store, scope)
            rows = reports.choose(
                summaries, False, now, preserve_order=mode == "portfolio", revisions=revisions
            )
        if (
            (mode == "portfolio" or (mode == "briefing" and not project))
            and not params.get("q")
            and params.get("sort", "recent") == "recent"
        ):
            data = overview_page(rows, revisions, params, viewer, root, now, presorted=mode == "briefing")
        else:
            data = portfolio(store, params, now, viewer, root, saved_priorities, sample=sample)
        if pauses:
            data["publicationPauses"] = pauses
        data["priorityEnabled"] = priority_enabled
        if chosen:
            data["settings"] = chosen
        selected = data.pop("selected")
        data["demo"] = sample
        data["now"] = now
        if mode == "activity":
            hours = int(params.get("hours", 1))
            require(hours in web_activity.WINDOWS, "Choose a supported activity window.")
            search = params.get("q", "").casefold().strip()
            data["activity"] = (activity or web_activity.ActivityCache()).read(
                store, project, search, hours, int(params.get("page", 0)), now, source
            )
            unlinked = None if sample or project or search else live_tools.link_counts()
            if live_revision is not None:
                data["activity"]["live"] = live_tools.recent(
                    store.db, now, now - hours * 3600, project, search, unlinked=unlinked
                )
            if unlinked is not None:
                data["activity"]["hookStatus"] = live_tools.hook_status(
                    data["activity"].get("live", []), hours, unlinked
                )
        if mode in ("portfolio", "briefing"):
            if mode == "portfolio":
                cache = milestones or web_overview.MilestoneCache()
                task_scope = None
                milestone = params.get("milestone")
                key = params.get("taskIssue")
                if milestone and key:
                    task_page = int(params.get("taskPage", 0))
                    require(0 <= task_page < 10**7, "Invalid task page.")
                    task_scope = (
                        milestone,
                        key,
                        lambda leaves: web_overview.milestone_tasks(store, leaves, key, task_page, now),
                    )
                remaining = "releaseRemaining" in params
                require(
                    not remaining or params["releaseRemaining"] == "1", "Invalid remaining task filter."
                )
                inspecting = remaining or "releaseDelivery" in params
                require(
                    "releasePage" not in params or inspecting, "Choose tasks or delivery before paging."
                )
                require(
                    not inspecting or (project and params.get("release")),
                    "Choose a project and release.",
                )
                data["overview"] = web_overview.portfolio_data(
                    rows,
                    project,
                    now,
                    lambda: cache.read(store, project, now, source, sequence),
                    task_scope,
                    revisions=revisions,
                    releases=parse_qs(query).get("release", []),
                    remaining=remaining,
                    delivery_filter=params.get("releaseDelivery"),
                    delivery_page=int(params.get("releasePage", 1)),
                )
                if project and params.get("finished") == "1":
                    # Full writes out what the project finished, which its picture only draws.
                    span = live_board.period("overnight", now)
                    mine = [row for row in rows if row["project"] == project]
                    replayed = board or live_board.BoardCache()
                    with replayed.lock:
                        replayed.reset(source, sequence)
                        finished = live_board.done_section(
                            store, mine, revisions, span["since"], now, replayed
                        )
                    data["overview"]["done"] = dict(finished, label=span["label"])
            else:
                from . import rollup

                brief = data["briefing"] = daily.read(
                    store, rows, now, source, sequence, days=int(params.get("days", "1"))
                )
                cache = milestones or web_overview.MilestoneCache()
                web_overview.add_progress(
                    brief, rows, project, lambda: cache.read(store, project, now, source, sequence)
                )
                if keys := parse_qs(query).get("watch"):
                    brief["watch"] = rollup.watch(store, keys, now)
        if mode in ("work", "forecast") and data["rows"]:
            key = selected or data["rows"][0]["key"]
            feature = store.read(key)
            if not feature.key:
                feature = store.read(data["rows"][0]["key"])
            if mode == "forecast":
                cache = forecasts or web_forecast.ForecastHistory()
                data["forecast"] = web_forecast.forecast(
                    store, feature, now, params.get("hypothetical") == "1", cache, source
                )
            else:
                detail = reports.snapshot(feature, "show", now, store.history(feature))
                if not sample:
                    store.identify(detail)
                if continuity.handoff_enabled() and not sample:
                    detail["handoffPreview"] = True
                if continuity.visible(sample):
                    detail["resume"] = continuity.summary(feature, detail, viewer, now)
                detail["description"] = description(feature)
                if feature.project in plan_revision:
                    cache = milestones or web_overview.MilestoneCache()
                    detail["milestones"] = cache.memberships(
                        store, feature, source, plan_revision[feature.project]
                    )
                detail["attachments"] = artifacts.listing(store.db, feature.key)
                detail["file_limits"] = file_limits.summary(
                    file_limits.effective(store.db, feature, now, measure=False), detail["attachments"]
                )
                detail["revision"] = len(feature.events)
                detail["standing"] = pages.standing(store, feature.key, viewer, now)
                detail["priority"] = saved_priorities.get(feature.key, "normal")
                detail["priorityRevision"] = (
                    (chosen_priorities or {}).get(feature.key, {}).get("revision", 0)
                )
                detail["catchup"] = (
                    None if vault.selected(path) else seen.details(store.db, root, feature, now)
                )
                detail["pickup"] = pickup(feature, detail["sessions"])
                detail["prs"] = [dict(pictures.placed(pr), url=web_url(pr["ref"])) for pr in detail["prs"]]
                for task in detail["tasks"]:
                    if before := pictures.earlier(feature.tasks[task["id"]]):
                        task["before"] = before
                if live_revision is not None:
                    detail["live"] = live_tools.recent(store.db, now, now - 3600, "", "", key=feature.key)
                detail["stages"] = feature.delivery.report(now)
                detail["sources"] = sources.issue(store.db, feature, now)
                detail["repositories"] = repository_evidence.evidence(feature, now, limit=12)
                detail["preflight"] = preflight.evidence(feature, now, limit=preflight.OBSERVATIONS_LIMIT)
                hierarchy_offset = int(params.get("hierarchyOffset", 0))
                detail["hierarchy"] = hierarchy.read(store, feature.key, offset=hierarchy_offset)
                if graph_requested:
                    from . import dependencies

                    detail["hierarchy"]["dependencies"] = dependencies.read(
                        store.db, feature.key, now, snapshots, warnings, int(params["dependencies"])
                    )
                detail["events"] = changelog.history(
                    feature, int(params.get("history", 30)), dashboard=True
                )["entries"]
                for item in detail["events"]:
                    status_updates.relabel(feature.events[item["position"]], item)
                # Restrict the response to fields the view uses. In particular don't send raw events.
                for name in ("recent", "sessions", "signals", "running", "profile_digest"):
                    detail.pop(name)
                for flow in detail["flows"]:
                    flow.pop("attempts")
                    flow.pop("current")
                data["issue"] = detail
        return 200, tag, data


def pickup(feature, sessions):
    """Keep a durable note visible even after a burst of hook traffic."""
    latest = {}
    for position in reversed(range(len(feature.events))):
        event = feature.events[position]
        group = {
            "note": "note",
            "done": "work",
            "result": "work",
            "pause": "work",
            "start": "work",
            "wait": "work",
            "end": "step",
            "pr": "review",
        }.get(event["kind"])
        if group and group not in latest and not is_routine(event):
            latest[group] = changelog.web_entry(feature, event, position)
            if group == "review":
                latest[group]["label"] = "Pull request"
            if len(latest) == 4:
                break
    return dict(sessions=sessions, highlights=list(latest.values()))


def edit_thread(path, payload):
    require(
        isinstance(payload, dict)
        and isinstance(payload.get("key"), str)
        and payload["key"]
        and isinstance(payload.get("op"), str),
        "Choose a local thread.",
    )
    store = Store(path, existing=True)
    store.origin = "Web"
    with closing(store.db):
        user = local_user()
        return store.write(
            payload["key"],
            "thread",
            user,
            user=user,
            **{
                k: payload.get(k)
                for k in ("op", "target", "text", "request_id", "task", "file", "revision", "reason")
            },
        )[0]["payload"]


def edit_task(path, payload):
    """Only accept the issue and task operations exposed by the local form."""
    require(isinstance(payload, dict), "Expected a JSON object.")

    def field(key, limit=200):
        value = payload.get(key, "")
        require(isinstance(value, str) and value.isprintable() and len(value) <= limit, "Invalid field.")
        return value.strip()

    key, action = field("key"), field("action")
    task, revision = payload.get("task"), payload.get("revision")
    require(
        key
        and type(revision) is int
        and action in ("correct", "describe", "link", "wait", "start", "pause"),
        "Invalid edit.",
    )
    require(
        (action in ("correct", "describe", "link") and task is None) or (type(task) is int and task > 0),
        "Choose a task.",
    )
    data = dict(id=task, expected_events=revision)
    if action == "correct":
        data.update(title=field("title", 300), reason=field("reason", 300))
    if action == "describe":
        require(task is None and isinstance(payload.get("description"), str), "Expected issue description.")
        data = dict(description=payload["description"], expected_events=revision)
    if action == "link":
        data.update(refs=[field("url", 4096)], category=field("category") or "link", label=field("label"))
    if action == "wait":
        data.update(on=field("on"), detail=field("reason", 1000))
        require(data["detail"], "Explain what is needed.")
    store = Store(path, existing=True)
    store.origin = "Web"
    with closing(store.db):
        user = local_user()
        store.write(key, action, user, user=user, **data)


def answer(path, payload):
    """End a wait that names the viewer. Nothing else can be changed here."""
    require(
        isinstance(payload, dict)
        and set(payload) == {"key", "task", "asked", "text"}
        and isinstance(payload["key"], str)
        and type(payload["task"]) is int
        and type(payload["asked"]) in (int, float)
        and isinstance(payload["text"], str),
        "Invalid answer.",
    )
    store = Store(path, existing=True)
    store.origin = "Web"
    with closing(store.db):
        user = local_user()
        # The text box takes several lines. An answer is one paragraph, like the question.
        text = " ".join(payload["text"].split())
        store.write(
            payload["key"],
            "answer",
            user,
            user=user,
            id=payload["task"],
            asked=payload["asked"],
            detail=text,
        )


def compare_plan(path: Path, payload: dict) -> dict:
    """Compare in one local read snapshot. Never open a client-supplied path."""
    from . import milestones, policy

    require(
        isinstance(payload, dict) and set(payload) == {"project", "proposal", "releases"},
        "Expected a project, release selection and proposal.",
    )
    project, source, releases = payload["project"], payload["proposal"], payload["releases"]
    require(
        policy.label(project)
        and isinstance(source, str)
        and len(source.encode()) <= 1024 * 1024
        and isinstance(releases, list)
        and len(releases) <= 1000
        and all(policy.label(uid) for uid in releases),
        "Invalid release comparison.",
    )
    document = policy.load_yaml(source)
    store = Store(path, read_only=True)
    with closing(store.db):
        return milestones.Project(store, project).run("compare", document=document, releases=releases)


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def reply(self, status, body):
        content = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def settings_api(self):
        """Read or change settings from this page or from a local script with the private token."""
        if self.server.sample or vault.selected(self.server.database):
            self.send_error(404)
            return
        host = f"127.0.0.1:{self.server.server_port}"
        own = "http://" + host
        writing = self.command == "POST"
        origin = self.headers.get("Origin")
        # A browser always names the page that sends a change. Reads from this page carry no origin.
        page = self.headers.get("X-Dailies") == "1" and (origin == own or (not writing and origin is None))
        if self.headers.get("Host") != host or origin not in (None, own):
            self.send_error(403)
            return
        try:
            user = local_user()
            root = settings.location(self.server.database, user)
            if not page and not settings.authorized(root, self.headers.get("Authorization")):
                self.send_error(401)
                return
            if not writing:
                asked = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                name, issue = (asked.get(field, [None])[0] for field in ("history", "issue"))
                body = (
                    dict(settings=settings.everything(root))
                    if name is None
                    else dict(name=name, history=settings.history(root, name, issue))
                )
                self.reply(200, dict(schema=settings.SCHEMA, **body))
                return
            require(self.headers.get_content_type() == "application/json", "Send JSON.")
            length = int(self.headers.get("Content-Length", "0"))
            require(0 < length <= 4096, "Invalid edit size.")
            payload = json.loads(self.rfile.read(length))
            result = settings.request(
                self.server.database, root, payload, route="Screen" if page else "API", actor=user
            )
        except settings.Conflict as exc:
            self.reply(409, dict(error=str(exc), setting=exc.current))
        except (ValueError, RecursionError, sqlite3.Error, OSError) as exc:
            self.reply(
                400, dict(error=str(exc) if isinstance(exc, Error) else "Could not save the change.")
            )
        else:
            self.reply(200, dict(schema=settings.SCHEMA, setting=result))

    def do_POST(self):
        if self.path == "/api/settings":
            self.settings_api()
            return
        host = f"127.0.0.1:{self.server.server_port}"
        personal = (
            self.path in ("/api/seen", "/api/open")
            and not self.server.sample
            and not vault.selected(self.server.database)
        ) or (self.path == "/api/answer" and self.server.answers)
        comparison = self.path == "/api/milestones/compare" and not self.server.sample
        if (
            not comparison
            and not personal
            and (
                not self.server.edit
                or self.path not in ("/api/task", "/api/thread", "/api/inbox", "/api/views", "/api/photo")
            )
        ):
            self.send_error(404)
            return
        if (
            self.headers.get("Host") != host
            or self.headers.get("Origin") != "http://" + host
            or self.headers.get("X-Dailies") != "1"
            or self.headers.get_content_type() != "application/json"
        ):
            self.send_error(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = (
                7 * 1024 * 1024
                if self.path == "/api/photo" and vault.selected(self.server.database)
                else 32768
            )
            if comparison:
                limit = 2 * 1024 * 1024 + 65536
            require(0 < length <= limit, "Invalid edit size.")
            payload = json.loads(self.rfile.read(length))
            if comparison:
                result = compare_plan(self.server.database, payload)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(json.dumps(result).encode())
                return
            if self.path == "/api/photo":
                require(
                    vault.selected(self.server.database) and not self.server.sample,
                    "Protected workspace required.",
                )
                store = Store(self.server.database, existing=True)
                with closing(store.db):
                    result = photos.web_edit(store, local_user(), payload)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(json.dumps(result).encode())
                return
            if self.path == "/api/thread":
                entry = edit_thread(self.server.database, payload)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(json.dumps(entry).encode())
                return
            if self.path in ("/api/inbox", "/api/views"):
                store = Store(self.server.database, existing=True)
                with closing(store.db):
                    apply = inbox.update if self.path == "/api/inbox" else dashboards.change
                    apply(store.db, local_user(), store.clock(), payload)
            elif self.path == "/api/seen":
                seen.acknowledge(self.server.database, local_user(), payload)
            elif self.path == "/api/answer":
                answer(self.server.database, payload)
            elif self.path == "/api/open":
                settings.open_link(settings.location(self.server.database, local_user()), payload)
            else:
                edit_task(self.server.database, payload)
        except (ValueError, RecursionError, sqlite3.Error, vault.driver().Error, OSError) as exc:
            self.send_response(409)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            message = str(exc) if isinstance(exc, Error) else "Could not save the change."
            if comparison:
                message = (
                    "Cannot compare this plan. Check the project and selected milestones, "
                    "then export a fresh plan and reapply your proposed changes."
                )
            self.wfile.write(json.dumps({"error": message}).encode())
            return
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        # Keep search terms and issue identifiers out of the terminal.
        pass

    def do_GET(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if (
            self.headers.get("Host") != host
            or self.headers.get("Origin", "http://" + host) != "http://" + host
        ):
            self.send_error(403)
            return
        route = urlsplit(self.path)
        if route.path == "/api/settings":
            self.settings_api()
            return
        status, tag = 200, ""
        if route.path in ASSETS:
            name, mime = ASSETS[route.path]
            body = (Path(__file__).parent / "static" / name).read_bytes()
            if route.path in ("/", "/now") and vault.selected(self.server.database):
                body = body.replace(b"<html ", b"<html data-protected ", 1)
        elif route.path == "/api/update" and self.headers.get("X-Dailies") == "1":
            from . import updates

            mime = "application/json"
            automatic = route.query == "auto=1"
            if automatic and (self.server.sample or os.environ.get("DAILIES_UPDATE_CHECK") != "1"):
                body = b'{"status":"disabled"}'
            else:
                body = json.dumps(updates.check(automatic)).encode()
        elif route.path == "/api/work" and self.headers.get("X-Dailies") == "1":
            mime = "application/json"
            try:
                status, tag, result = view(
                    self.server.database,
                    route.query,
                    self.headers.get("If-None-Match"),
                    self.server.sample,
                    self.server.daily,
                    self.server.milestones,
                    self.server.activity,
                    self.server.forecasts,
                    self.server.shared,
                    sample_time=self.server.sample_time,
                    board=self.server.board,
                )
            except upgrade.Outdated as exc:
                status, result = 503, {"error": str(exc), "upgrade": exc.guide}
            except (ValueError, sqlite3.Error, vault.driver().Error, OSError):
                status, result = 503, {"error": "Cannot read the database. Check dailies info and retry."}
            except Exception as exc:
                # Always answer. A dropped connection looks like a stopped server.
                status, result = 500, {"error": fault(exc)}
            if result is not None and self.server.edit:
                result["editable"] = True
            if result is not None and self.server.answers:
                result["canAnswer"] = True
            body = b"" if result is None else json.dumps(result).encode()
        else:
            self.send_error(404)
            return
        self.send_response(status)
        self.send_header("Content-Type", mime)
        # A kept font is ready for the first paint. Everything else can hold private or changing work.
        self.send_header("Cache-Control", "max-age=86400" if mime == "font/woff2" else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
        )
        if tag:
            self.send_header("ETag", tag)
        if status != 304:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class LoopbackServer(ThreadingHTTPServer):
    # A browser asks for every file of a page at once. The default queue of 5 resets the rest.
    request_queue_size = 128

    def server_bind(self):
        # HTTPServer normally resolves the bound address with getfqdn.
        # Local dashboards use the numeric loopback address exclusively.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


def server(path, port, sample, shared=None, *, sample_time=None, edit=False):
    require(0 <= port <= 65535, "Choose a port from 0 to 65535.")
    http = LoopbackServer(("127.0.0.1", port), Handler)
    http.database = Path(path).expanduser()
    http.edit = edit and not sample
    # Anyone who can read a wait here can answer it, except in a protected workspace.
    http.answers = http.edit or not (sample or vault.selected(http.database))
    http.sample = sample
    http.sample_time = sample_time
    http.shared = shared
    http.daily = web_overview.DailyCache()
    http.milestones = web_overview.MilestoneCache()
    http.board = live_board.BoardCache()
    http.activity = web_activity.ActivityCache()
    http.forecasts = web_forecast.ForecastHistory()
    return http


def populate_demo(store):
    """Load the same sample issues for the live viewer and offline captures."""
    store.origin = "Demo"
    milestone_demo(store)
    seed_demo(store)
    activity_demo(store)
    forecast_demo(store)
    repository_demo(store)
    preflight_demo(store)
    hierarchy_demo(store)
    review_demo(store)


def serve(
    path,
    *,
    demo,
    port,
    no_open,
    team_folder=None,
    edit=False,
    run=None,
    team_trust=None,
    recipient_key=None,
):
    require(not (demo and edit), "The demo is read-only.")
    require(not (team_folder and demo), "Choose a real team folder or the isolated demo.")
    require(not recipient_key or team_trust, "Use --recipient-key with --team-trust.")
    require(not team_trust or team_folder, "Use --team-trust with --team-folder.")
    with TemporaryDirectory() as folder:
        if demo:
            path = Path(folder) / "demo.db"
            started = time.time()
            sample = Store(path, clock=lambda: started)
            with closing(sample.db):
                populate_demo(sample)
            team_folder = folder
            team_demo(folder, started)
        shared = (
            team.Folder(team_folder, trust=team_trust, recipient_key=recipient_key, workspace=path)
            if team_folder
            else None
        )
        with server(path, port, demo, shared, sample_time=started if demo else None, edit=edit) as http:
            if run:
                run(http)
                return 0
            url = f"http://127.0.0.1:{http.server_port}/"
            if demo:
                url += "#view=team&tour=team"
            elif shared:
                url += "#view=team"
            else:
                url += "now"
            print(f"Dailies · {url}  (Ctrl+C to stop)", flush=True)
            if not no_open:
                webbrowser.open(url)
            http.serve_forever()
    return 0
