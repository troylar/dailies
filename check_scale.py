"""Standalone scale exercise. Creates a temporary event database, never the user's."""

import argparse
import io
import json
import statistics
import sys
import tempfile
import time
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import (
    dashboard,
    dashboards,
    decisions,
    dependencies,
    display,
    handoff,
    hooks,
    inbox,
    live_board,
    mcp,
    readiness,
    recovery,
    reports,
    subscriptions,
    web,
    web_activity,
    web_forecast,
    web_overview,
)
from dailies.demo import forecast_demo
from dailies.milestones import Project
from dailies.storage import Store
from tools import scale_report as scale


def large_portfolio(path: Path) -> dict:
    """Isolate read cost with 10,000 projections and one real writer."""
    store = Store(path)
    cache = web_overview.DailyCache()
    elapsed = []
    with closing(store.db) as db:
        store.write("LIVE", "plan", "Sam", title="Live issue", project="Portal")
        template = json.loads(db.execute("SELECT body FROM summaries").fetchone()[0])
        with db:
            db.executemany(
                "INSERT INTO summaries(feature,project,revision,body) VALUES (?,?,?,?)",
                (
                    (str(i), "Portal", i + 100, json.dumps(dict(template, key=str(i), title=f"Issue {i}")))
                    for i in range(9999)
                ),
            )
        for i in range(21):
            store.write("LIVE", "add", "Sam", name=f"Task {i}")
            now = time.time()
            start = time.perf_counter()
            args = (path, "view=portfolio", None, True)
            result = web.view(*args, daily=cache, sample_time=now)
            elapsed.append(1000 * (time.perf_counter() - start))
            status, tag, payload = result
            assert status == 200 and len(json.dumps(payload).encode()) < 64 * 1024
            assert payload["count"] == 10000 and len(payload["rows"]) == web.PAGE_SIZE
            assert payload["overview"]["projects"][0]["total"] == i + 1
            if i in (1, 20):
                assert result == web.view(*args, sample_time=now)
            assert web.view(path, "view=portfolio", tag, True, daily=cache, sample_time=now) == (
                304,
                tag,
                None,
            )
        assistant = mcp.Server(str(path), "Sam")
        timings = []
        for query in ({}, dict(query="999"), dict(limit=mcp.MAX_PAGE), dict(waiting_on="me"), {}):
            start = time.perf_counter()
            answer = assistant.call(dict(name="find_issues", arguments=query), None)
            timings.append(1000 * (time.perf_counter() - start))
            assert not answer["isError"]
            assert len(answer["content"][0]["text"].encode()) < 32 * 1024
        print(f"10,000 issues through MCP: median {statistics.median(timings):.1f} ms")
        # Idle reminders appear on the clock boundary, with no writes to invalidate the cache.
        later = now + 86401
        idle = web.view(*args, daily=cache, sample_time=later)[2]
        summaries = cache.summaries(store, ())[0]
        alerts = reports.attention_items(summaries.values(), later, include_title=True)
        assert len(alerts) == 10000
        assert idle["overview"]["focus"] == alerts[: web_overview.MAX_ITEMS]
        assert len(json.dumps(idle).encode()) < 64 * 1024
        # A single private chain. The final page crosses ten thousand links.
        with db:
            db.executemany(
                "UPDATE summaries SET body=json_set(body,'$.dependencies',json(?)) WHERE feature=?",
                (
                    (json.dumps({f"local:{i - 1}" if i else "local:LIVE": "Review"}), str(i))
                    for i in range(9999)
                ),
            )
            db.execute(
                "INSERT INTO summaries(feature,project,revision,body) VALUES (?,?,?,?)",
                (
                    "9999",
                    "Portal",
                    20000,
                    json.dumps(dict(template, key="9999", dependencies={"local:9998": "Review"})),
                ),
            )
        start = time.perf_counter()
        chain = dependencies.read(db, "LIVE", time.time(), offset=9984)
        elapsed_ms = (time.perf_counter() - start) * 1000
        impact = chain["impact"]
        assert impact["total"] == 10000 and impact["direct"] == 1 and impact["indirect"] == 9999
        assert impact["cycle_members"] == 0
        assert len(impact["items"]) == 16 and impact["items"][-1]["distance"] == 10000
        assert impact["items"][-1]["via"] == "9998"
        assert impact["items"][-1]["conditions"] == ["Review"]
        size = len(json.dumps(chain).encode())
        assert size < 16 * 1024
        print(f"10,000 dependency links, last page {elapsed_ms:.1f} ms, {size} bytes")
        with db:
            db.execute(
                "UPDATE summaries SET body=json_set(body,'$.dependencies',json(?)) WHERE feature='0'",
                (json.dumps({"local:LIVE": "Review", "local:9999": "Wait"}),),
            )
        closed = dependencies.read(db, "LIVE", time.time(), offset=9984)
        impact = closed["impact"]
        assert impact["cycle_members"] == 10000 and impact["first_cycle_offset"] == 0
        assert not closed["cyclic"] and not any(row["cycle"] for row in impact["items"])
        assert impact["items"][-1]["cycle_via"] == "9998"
        assert len(json.dumps(closed).encode()) < 16 * 1024
    warm = elapsed[1:]
    result = scale.view(elapsed[:1], warm)
    print(
        f"10,000 summaries, one writer: cold {elapsed[0]:.1f} ms, median {statistics.median(warm):.1f} ms, "
        f"p95 {result['warm']['p95_ms']:.1f} ms"
    )

    return result


def exercise():
    with tempfile.TemporaryDirectory() as folder:
        views = {"large_portfolio": large_portfolio(Path(folder) / "portfolio.db")}
        path = Path(folder) / "scale.db"
        initial = Store(path)
        with closing(initial.db) as db:
            subscriptions.apply(
                initial, "Scale", "create", name="refresh", project="Project-0", kind=["add"], minutes=60
            )
            # Load fixture history directly, then use the real v0 -> v2 index rebuild.
            db.execute("DROP TABLE summaries")
            db.execute("PRAGMA user_version=0")

            def records():
                rows = [
                    {
                        "kind": "add",
                        "id": i,
                        "name": f"Task {i}",
                        "parent": 0,
                        "test": False,
                        "at": i,
                        "actor": "agent",
                    }
                    for i in range(1, 101)
                ]
                for i in range(1, 91):
                    rows.extend(
                        [
                            {
                                "kind": "start",
                                "id": i,
                                "state": "active",
                                "actor": "agent",
                                "at": 100 + 2 * i,
                            },
                            {"kind": "done", "id": i, "state": "done", "actor": "agent", "at": 101 + 2 * i},
                        ]
                    )
                common = [json.dumps(row) for row in rows]
                for i in range(1000):
                    key = f"A-{i}"
                    yield (
                        key,
                        json.dumps(
                            {
                                "kind": "plan",
                                "key": key,
                                "title": "Issue " + key,
                                "project": f"Project-{i % 20}",
                                "refs": [],
                                "actor": "agent",
                                "at": 0,
                            }
                        ),
                    )
                    for e in common:
                        yield key, e

            with db:
                db.executemany("INSERT INTO events(feature,event) VALUES (?,?)", records())
        start = time.perf_counter()
        store = Store(path)
        with closing(store.db):
            print("Rebuild summaries (one time)", round(time.perf_counter() - start, 3), "s")
            start = time.perf_counter()
            all_rows = {}
            revision = store.refresh(all_rows)
            assert len(all_rows) == 1000 and sum(r["total"] for r in all_rows.values()) == 100000
            assert sum(r["done"] for r in all_rows.values()) == 90000
            print("Read 1000 summaries", round((time.perf_counter() - start) * 1000, 2), "ms")
            start = time.perf_counter()
            page = inbox.query(store.db, "Scale", int(time.time()), "needs-you")
            assert not page["items"]
            print("Check personal inbox", round((time.perf_counter() - start) * 1000, 2), "ms")
            start = time.perf_counter()
            with redirect_stdout(io.StringIO()) as feed:
                hooks.dispatch(store, [], project="Project-0", metadata_only=True, limit=5000)
            changes = [json.loads(line) for line in feed.getvalue().splitlines()]
            assert len(changes) == 281 and changes[-1]["seq"] == 281
            assert all(e["project"] == "Project-0" and "data" not in e for e in changes)
            print(
                "Scoped changes (5000 scanned)",
                round((time.perf_counter() - start) * 1000, 2),
                "ms",
                len(feed.getvalue()),
                "bytes",
            )
            start = time.perf_counter()
            notices = subscriptions.apply(store, "Scale", "read", name="refresh")
            assert len(notices["changes"]) == 100 and notices["through"] == 250
            assert subscriptions.apply(store, "Scale", "read", name="refresh") == notices
            advanced = subscriptions.apply(
                store, "Scale", "ack", name="refresh", receipt=notices["receipt"]
            )
            assert advanced["scanned_through"] == 250
            print(
                "Pull, replay and acknowledge 250 rows",
                round((time.perf_counter() - start) * 1000, 2),
                "ms",
            )
            limited = {}
            store.refresh(limited, projects=["Project-0"])
            assert len(limited) == 50
            project = Project(store, "Project-0")
            document = project.run("export")
            document["milestones"] = [
                {
                    "id": "pilot",
                    "name": "Pilot",
                    "goal": "All pilot tasks complete",
                    "tasks": {key: list(range(1, 101)) for key in limited},
                }
            ]
            start = time.perf_counter()
            draft = project.run("draft", document=document)
            plan = project.run("apply", draft=draft["draft"])
            assert plan["milestones"][0]["total"] == 5000
            assert plan["milestones"][0]["done"] == 4500
            print(
                "Draft and approve 5,000 milestone tasks",
                round((time.perf_counter() - start) * 1000, 2),
                "ms",
            )
            daily = web_overview.DailyCache()
            milestones = web_overview.MilestoneCache()
            activity = web_activity.ActivityCache()
            board = live_board.BoardCache()
            for i in range(12):
                store.write(f"A-{i}", "begin", "test", lane="scale", name="check", now=time.time() - 60)
                store.write(f"A-{i}", "end", "test", lane="scale", name="check", outcome="ok")
            store.write("A-20", "depends", "test", add="local:A-0", condition="Check scope")
            store.write("A-999", "roadmap", "test", rank=100, due="2029-01-01")
            store.write("A-999", "depends", "test", add="local:A-998", condition="Approve the contract")
            revision = store.refresh(all_rows, revision)
            view_latencies = {
                "view=work&sort=roadmap": [],
                "view=work&status=ready,blocked&page=4": [],
                "view=work&status=ready,blocked&delivery=unknown&page=4": [],
                "view=work&key=A-999&dependencies=0": [],
                "view=portfolio": [],
                "view=portfolio&project=Project-0": [],
                "view=portfolio&project=Project-0&release=pilot&releaseRemaining=1": [],
                "view=portfolio&project=Project-0&release=pilot&releaseDelivery=unknown": [],
                "view=portfolio&project=Project-0&milestone=pilot&taskIssue=A-0&taskPage=4": [],
                "view=briefing": [],
                "view=briefing&days=7": [],
                "view=briefing&project=Project-0&watch=A-0&watch=A-20&watch=A-40&watch=A-60&watch=A-80": [],
                "view=activity": [],
                "view=now&since=7d": [],
                "view=projects": [],
                "view=project&project=Project-0": [],
                "view=people": [],
                "view=issues": [],
                "view=issues&sort=due&open=next:1,todo:1": [],
            }

            cold = {query: [] for query in view_latencies}
            for query, samples in cold.items():
                for _ in range(5):
                    started = time.perf_counter()
                    status, _, payload = web.view(path, query, None, False)
                    samples.append(1000 * (time.perf_counter() - started))
                    assert status == 200 and len(json.dumps(payload).encode()) < 64 * 1024

            def check_web_views(*, active=0, compare=False):
                for query, timings in view_latencies.items():
                    with patch("dailies.storage.time.time", return_value=time.time()):
                        started = time.perf_counter()
                        status, tag, payload = web.view(
                            path, query, None, False, daily, milestones, activity, board=board
                        )
                        timings.append(1000 * (time.perf_counter() - started))
                        assert status == 200
                        assert len(payload.get("rows", ())) <= web.PAGE_SIZE
                        assert len(json.dumps(payload).encode()) < 64 * 1024
                        assert web.view(
                            path, query, tag, False, daily, milestones, activity, board=board
                        ) == (
                            304,
                            tag,
                            None,
                        )
                        if compare:
                            assert web.view(path, query, None, False) == (status, tag, payload)
                    if query == "view=work&sort=roadmap":
                        assert payload["rows"][0]["key"] == "A-999"
                    if "&releaseRemaining=" in query:
                        scope = payload["overview"]["roadmap"]
                        remaining = scope["remaining_page"]
                        assert remaining["count"] == scope["left"] > 0
                        assert len(remaining["items"]) == min(remaining["count"], 20)
                    if "&releaseDelivery=" in query:
                        scope = payload["overview"]["roadmap"]
                        issues = scope["delivery_page"]
                        assert issues["count"] == scope["delivery"]["unplanned"] > 0
                        assert len(issues["items"]) == min(issues["count"], 20)
                    if "&status=" in query:
                        assert payload["count"] == 1000 - active
                        assert payload["page"] == 4
                        assert all(item["status"] == "ready" for item in payload["rows"])
                    if "&dependencies=" in query:
                        assert payload["issue"]["hierarchy"]["dependencies"]["needs"][0]["local"] == "A-998"
                    if "&days=7" in query:
                        brief = payload["briefing"]
                        assert brief["days"] == 7 and brief["counts"]["remaining"] == 10000
                        assert len(brief["changes"]) == web_overview.MAX_ITEMS
                    if "&watch=" in query:
                        brief = payload["briefing"]
                        assert brief["watch"]["total"] == 500 and brief["overall"]["total"] == 5000
                        assert brief["goals"][0]["total"] == 5000
                        assert brief["watch"]["order"]["after"] == [{"key": "A-20", "needs": ["A-0"]}]
                        # Each task has a one-second history. Active work can exceed
                        # that range during refresh, leaving the order but no timing.
                        watch = brief["watch"]
                        if not active:
                            assert watch["order"]["seconds"] == [20, 20, 20]
                        estimates = {row["key"]: row["eta"] for row in watch["members"]}
                        if all(estimates.values()):
                            assert watch["order"]["seconds"] == [
                                a + b for a, b in zip(estimates["A-0"], estimates["A-20"], strict=True)
                            ]
                        else:
                            assert watch["order"]["seconds"] is None
                    if query == "view=now&since=7d":
                        # The finished tasks in this fixture are decades old, so the period must leave them out.
                        current = payload["now"]
                        assert payload["done"]["total"] == 0
                        assert current["counts"]["working"] == active
                        assert len(current["items"]) == min(active, live_board.NOW_ITEMS)
                        assert payload["next"]["milestones"][0]["total"] == 5000
                    if query.startswith(("view=issues", "view=project&")):
                        # A list sends its first rows, but its counts cover every open issue.
                        assert payload["counts"].get("working", 0) >= active * (
                            query != "view=project&project=Project-0"
                        )
                        # The only group on a page opens by itself, so the press in the query adds 50 more.
                        rows = 102 if "&open=" in query and len(payload["groups"]) == 1 else 52
                        assert all(len(group["rows"]) <= rows for group in payload["groups"])
                        assert sum(payload["counts"].values()) == payload["issues"]
                    if query == "view=activity":
                        view = payload["activity"]
                        assert view["more"] and len(view["lanes"]) == web_activity.ISSUES_PER_PAGE
                        assert 0 < view["activeElapsed"] < view["effort"]
                    if "taskIssue" in query:
                        scope = payload["overview"]["taskScope"]
                        assert (
                            scope["total"] == 100
                            and len(scope["tasks"]) == web_overview.MILESTONE_TASK_PAGE
                        )
                    if query == "view=portfolio":
                        assert sum(p["total"] for p in payload["overview"]["projects"]) == 100000

            check_web_views()
            writes, reads = [], []
            for i in range(50):
                start = time.perf_counter()
                store.write(f"A-{i}", "start", "test", user=f"person-{i % 5}", id=91)
                writes.append(1000 * (time.perf_counter() - start))
                start = time.perf_counter()
                delta = {}
                revision = store.refresh(delta, revision)
                assert list(delta) == [f"A-{i}"]
                all_rows.update(delta)
                rows = display.choose(all_rows, False, time.time())
                screen, offset, count = dashboard.screen(
                    rows, None, None, "show", time.time(), 110, 30, 0 if i % 2 else 99999
                )
                assert len(screen) == 30 and count == 3000 and offset in (0, count - 25)
                reads.append(1000 * (time.perf_counter() - start))
                check_web_views(active=i + 1, compare=i in (0, 49))
            for query, timings in view_latencies.items():
                samples = cold[query]
                views[query] = scale.view(samples, timings[1:])
                warm_p95 = views[query]["warm"]["p95_ms"]
                print(
                    f"{query}: cold median {statistics.median(samples):.1f} ms "
                    f"({min(samples):.1f}–{max(samples):.1f}), "
                    f"update median {statistics.median(timings[1:]):.1f} ms, p95 {warm_p95:.1f} ms"
                )
            assert project.run()["milestones"][0]["active"] == 3
            # Time all 25 watched histories independently of dashboard pagination.
            selection = [f"A-{i}" for i in range(25)]
            dashboards.change(
                store.db,
                web.local_user(),
                store.clock(),
                dict(
                    op="save",
                    id="watch",
                    base=0,
                    definition=dict(
                        title="Scale sample",
                        scope={"issues": selection},
                        order="recent",
                        version=1,
                        widgets=["progress"],
                    ),
                ),
            )
            started = time.perf_counter()
            status, _, saved = web.view(path, "view=views&id=watch&remaining=1", None, False)
            print(f"Saved dashboard 2,500 tasks {(time.perf_counter() - started) * 1000:.1f} ms")
            assert status == 200 and len(json.dumps(saved).encode()) < 64 * 1024
            assert saved["issues"] == 25 and saved["total"] == 2500 and saved["done"] == 2250
            assert saved["order"]["after"] == [{"key": "A-20", "needs": ["A-0"]}]
            assert len(display.choose(all_rows, True, time.time())) == 50
            assert len(display.choose(all_rows, True, time.time(), ["person-1"])) == 10
            for name, values in [("Write", writes), ("Read delta + 30-row window", reads)]:
                print(
                    name,
                    "ms median",
                    round(statistics.median(values), 2),
                    "p95",
                    round(scale.distribution(values)["p95_ms"], 2),
                )
            with store.db:
                store.db.execute("BEGIN")
                pin = handoff.preview(store, "A-0")["pin"]
                started = time.perf_counter()
                preview = handoff.preview(store, "A-0", pin)
                assert len(preview["draft"]["tasks"]) == 100 and not preview["outdated"]
                print(f"Pinned plan comparison {1000 * (time.perf_counter() - started):.1f} ms")
            with patch.dict("os.environ", DAILIES_CONTINUITY="1"):
                resume_times = []
                for _ in range(20):
                    started = time.perf_counter()
                    status, _, payload = web.view(path, "view=work&key=A-999", None, False)
                    resume_times.append(1000 * (time.perf_counter() - started))
                    assert status == 200 and payload["issue"]["resume"]["action"]
                    assert payload["issue"]["total"] == 100
                print(f"Resume 100 tasks median {statistics.median(resume_times):.1f} ms")
            t = time.time()
            full = list(display.board(rows, t))
            for offset in (0, 2, 7, 100, 300, 1200, 3000, 99999):
                window, start, count = display.board_window(rows, t, offset, 30)
                assert window == full[start : start + 30] and count == len(full)
            forecast_demo(store)
            history = web_forecast.ForecastHistory()
            query = "view=forecast&project=Launch+checks&key=REL-17&hypothetical=1"
            forecast_latencies = []
            for _ in range(21):
                with patch("dailies.storage.time.time", return_value=time.time()):
                    started = time.perf_counter()
                    status, tag, payload = web.view(path, query, None, False, forecasts=history)
                    forecast_latencies.append(1000 * (time.perf_counter() - started))
                    assert status == 200 and len(json.dumps(payload).encode()) < 64 * 1024
                    assert len(payload["forecast"]["samples"]) == web_forecast.SAMPLE_SIZE
                    assert web.view(path, query, tag, False, forecasts=history) == (304, tag, None)
            views["forecast"] = scale.view(forecast_latencies[:1], forecast_latencies[1:])
            cold, warm = forecast_latencies[0], views["forecast"]["warm"]["p95_ms"]
            print(f"view=forecast: cold {cold:.1f} ms, update p95 {warm:.1f} ms")
            with store.db:
                store.db.execute("BEGIN IMMEDIATE")
                for i in range(10000):
                    decisions.change(
                        store.db, f"A-{i % 1000}", i, "planner", "CLI", add=f"Decision number {i}"
                    )
            searches = []
            for _ in range(21):
                started = time.perf_counter()
                match = decisions.search(store.db, "Decision number 9999")
                searches.append((time.perf_counter() - started) * 1000)
                assert [row["key"] for row in match["items"]] == ["A-999"]
            search = scale.distribution(searches[1:])
            print(f"Search 10000 decisions and 1000 issues p95 {search['p95_ms']:.1f} ms")
            events = store.db.execute("SELECT count(*) FROM events").fetchone()[0]
            print("Events", events)
        offline = Path(folder) / "offline.db"
        recovery.snapshot(path, offline)
        started = time.perf_counter()
        report = readiness.inspect(offline)
        assert report["integrity"] == "quick-check passed" and not report["ready"]
        print(f"Offline storage check {(time.perf_counter() - started) * 1000:.1f} ms")

    return dict(events=events, views=views, writes=scale.distribution(writes), search=search)


def server_journal() -> None:
    """Check the team server's journal too, where its parts are installed."""
    try:
        from tools import server_scale
    except ModuleNotFoundError as missing:
        print(f"Team server journal not checked: {missing.name} is not installed.")
        return
    found = server_scale.check()
    print(
        f"Team server journal: {found['bytes']:.0f} bytes an entry, write p95 {found['write_ms']:.2f} ms,"
        f" first page p95 {found['read_ms']:.2f} ms"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budgets", type=Path, help="path to reviewed YAML limits")
    parser.add_argument("--format", choices=("text", "json", "markdown"), default="text")
    args = parser.parse_args(argv)
    if not __debug__:
        parser.error("The scale fixture requires Python assertions. Disable optimization.")
    try:
        limits = scale.budgets(args.budgets) if args.budgets else {}
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(f"Invalid scale budgets. {exc}")
    with redirect_stdout(sys.stdout if args.format == "text" else sys.stderr):
        report = scale.evaluate(exercise(), limits)
        server_journal()
    if args.format == "json":
        print(json.dumps(report, allow_nan=False))
    elif args.format == "markdown":
        scale.summary(report)
    else:
        for name, row in report["checks"].items():
            value = "unavailable" if row["value"] is None else f"{row['value']:.3f}"
            print(scale.LABELS[name], value, row["status"], f"limit {row['limit']}" if row["limit"] else "")
    return int(not report["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
