"""Read-only, loopback-only web view of the local tracker."""

import json
import sqlite3
import time
import webbrowser
from contextlib import closing
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from . import (
    changelog,
    hierarchy,
    preflight,
    reports,
    repository_evidence,
    team,
    team_view,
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
from .storage import Store
from .tracker import require

ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css"),
    "/tour.js": ("tour.js", "text/javascript"),
    "/app.js": ("app.js", "text/javascript"),
}
PAGE_SIZE = 60


def portfolio(store, params, now):
    """Page through summaries. Only replay events for the selected issue."""
    project = params.get("project", "")
    search = params.get("q", "").casefold().strip()
    page = int(params.get("page", 0))
    require(0 <= page < 10**7, "Invalid page")
    projects = [
        row[0] for row in store.db.execute("SELECT DISTINCT project FROM summaries ORDER BY project")
    ]
    where, values = (" WHERE project=?", [project]) if project else ("", [])
    if search:
        store.db.create_function(
            "matches",
            1,
            lambda body: web_activity.matches(json.loads(body), search),
        )
        where += (" AND " if where else " WHERE ") + "matches(body)"
    total = store.db.execute("SELECT count(*) FROM summaries" + where, values).fetchone()[0]
    query = "SELECT feature,body FROM summaries" + where + " ORDER BY revision DESC LIMIT ? OFFSET ?"
    records = store.db.execute(query, [*values, PAGE_SIZE, page * PAGE_SIZE])
    rows = reports.choose({key: json.loads(body) for key, body in records}, False, now)
    fields = ("key", "title", "project", "status", "done", "total", "updated")
    return {
        "projects": projects,
        "count": total,
        "pageSize": PAGE_SIZE,
        "rows": [{name: row[name] for name in fields} for row in rows],
    }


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
):
    params = {key: values[0] for key, values in parse_qs(query).items()}
    mode = params.get("view", "work")
    # Demo chapters refer to specific attempts in a fixed time window.
    now = sample_time if sample and sample_time is not None else time.time()
    if mode == "team":
        snapshots, warnings = shared.read(now) if shared else ([], [])
        revisions = sorted((doc["source"], doc["revision"], doc["published"]) for doc in snapshots)
        tag = '"' + sha256(repr((query, revisions, warnings, int(now // 30))).encode()).hexdigest() + '"'
        if tag == etag:
            return 304, tag, None
        board = team_view.dashboard(snapshots, warnings, now, params)
        return 200, tag, dict(team=board, configured=bool(shared), demo=sample)
    require(mode in ("work", "portfolio", "briefing", "activity", "forecast"), "Unknown view.")
    if not path.exists():
        return 200, "", {"rows": [], "count": 0, "projects": [], "demo": sample}
    store = Store(path, read_only=True)
    with closing(store.db):
        store.db.execute("BEGIN")
        source = store.db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        sequence = store.latest_sequence()
        project = params.get("project", "")
        plan_revision = None
        if mode == "portfolio" and project:
            plan_revision = store.db.execute(
                "SELECT max(revision) FROM milestone_plans WHERE project=? AND approved IS NOT NULL",
                (project,),
            ).fetchone()[0]
        revision = (source, sequence, plan_revision, int(now // 30), query)
        tag = '"' + sha256(repr(revision).encode()).hexdigest() + '"'
        if tag == etag:
            return 304, tag, None
        data = portfolio(store, params, now)
        data["demo"] = sample
        if mode == "activity":
            hours = int(params.get("hours", 1))
            require(hours in web_activity.WINDOWS, "Choose a supported activity window.")
            search = params.get("q", "").casefold().strip()
            data["activity"] = (activity or web_activity.ActivityCache()).read(
                store, project, search, hours, int(params.get("page", 0)), now, source
            )
        if mode in ("portfolio", "briefing"):
            summaries = {}
            scope = (project,) if mode == "briefing" and project else ()
            store.refresh(summaries, projects=scope)
            rows = reports.choose(summaries, False, now)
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
                        lambda leaves: web_overview.milestone_tasks(store, leaves, key, task_page),
                    )
                data["overview"] = web_overview.portfolio_data(
                    rows,
                    project,
                    now,
                    lambda: cache.read(store, project, now, source, sequence),
                    task_scope,
                )
            else:
                data["briefing"] = (daily or web_overview.DailyCache()).read(
                    store, rows, now, source, sequence
                )
        if mode in ("work", "forecast") and data["rows"]:
            key = params.get("key") or data["rows"][0]["key"]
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
                detail["stages"] = feature.delivery.report(now)
                detail["repositories"] = repository_evidence.evidence(feature, now, limit=12)
                detail["preflight"] = preflight.evidence(feature, now, limit=preflight.OBSERVATIONS_LIMIT)
                hierarchy_offset = int(params.get("hierarchyOffset", 0))
                detail["hierarchy"] = hierarchy.read(store, feature.key, offset=hierarchy_offset)
                detail["events"] = changelog.history(feature, int(params.get("history", 30)))["entries"]
                # Restrict the response to fields the view uses. In particular don't send raw events.
                for name in ("recent", "sessions", "signals", "running", "profile_digest"):
                    detail.pop(name)
                for flow in detail["flows"]:
                    flow.pop("attempts")
                    flow.pop("current")
                data["issue"] = detail
        return 200, tag, data


class Handler(BaseHTTPRequestHandler):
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
        status, tag = 200, ""
        if route.path in ASSETS:
            name, mime = ASSETS[route.path]
            body = (Path(__file__).parent / "static" / name).read_bytes()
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
                )
            except (ValueError, sqlite3.Error, OSError):
                status, result = 503, {"error": "Cannot read the database. Check dailies info and retry."}
            body = b"" if result is None else json.dumps(result).encode()
        else:
            self.send_error(404)
            return
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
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


def server(path, port, sample, shared=None, *, sample_time=None):
    require(0 <= port <= 65535, "Choose a port from 0 to 65535.")
    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    http.database = Path(path).expanduser()
    http.sample = sample
    http.sample_time = sample_time
    http.shared = shared
    http.daily = web_overview.DailyCache()
    http.milestones = web_overview.MilestoneCache()
    http.activity = web_activity.ActivityCache()
    http.forecasts = web_forecast.ForecastHistory()
    return http


def populate_demo(store):
    """Load the same sample issues for the live viewer and offline captures."""
    milestone_demo(store)
    seed_demo(store)
    activity_demo(store)
    forecast_demo(store)
    repository_demo(store)
    preflight_demo(store)
    hierarchy_demo(store)
    review_demo(store)


def serve(path, *, demo, port, no_open, team_folder=None):
    require(not (team_folder and demo), "Choose a real team folder or the isolated demo.")
    with TemporaryDirectory() as folder:
        if demo:
            path = Path(folder) / "demo.db"
            started = time.time()
            sample = Store(path, clock=lambda: started)
            with closing(sample.db):
                populate_demo(sample)
            team_folder = folder
            team_demo(folder, started)
        shared = team.Folder(team_folder) if team_folder else None
        with server(path, port, demo, shared, sample_time=started if demo else None) as http:
            url = f"http://127.0.0.1:{http.server_port}/"
            if demo:
                url += "#view=team&tour=team"
            elif shared:
                url += "#view=team"
            print(f"Dailies · {url}  (Ctrl+C to stop)", flush=True)
            if not no_open:
                webbrowser.open(url)
            http.serve_forever()
    return 0
