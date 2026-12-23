"""Check fixed-clock Dailies output against the published screenshots."""

import argparse
import hashlib
import html
import io
import json
import os
import sys
import tempfile
import time
from contextlib import closing, redirect_stdout
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from dailies import (
    assistants,
    changelog,
    client_board,
    dashboard,
    milestone_view,
    publishing,
    reports,
    rollouts,
    web,
    welcome,
)
from dailies.demo import (
    demo,
    milestone_demo,
    team_demo,
)
from dailies.milestones import Project
from dailies.storage import Store
from tools.checkpoint import pending_count, pending_notice

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "docs" / "images"
MANIFEST = ROOT / "tools" / "screens.json"
NOW = datetime(2026, 12, 11, 15, tzinfo=timezone.utc).timestamp()
HEIGHTS = {
    "board": 24,
    "show": 30,
    "activity": 20,
    "today": 24,
    "timeline": 20,
    "prs": 15,
    "attention": 20,
    "delivery": 26,
    "sessions": 17,
}
FONTS = ("/rethink-sans.woff2", "/fraunces-headline.woff2")
# The Now page has its own files. No published screenshot shows it, so a change there leaves them current.
NOW_PAGE = ("/now", "/now.css", "/now.js", *FONTS)
ASSETS = {route: asset for route, asset in web.ASSETS.items() if route not in NOW_PAGE}


def terminal_row(line):
    """Translate the dashboard's true-color SGR sequences to inline terminal cells."""
    start = 0
    style = {}
    parts = []
    for match in dashboard.ESC.finditer(line):
        if match.start() > start:
            css = ";".join(f"{k}:{v}" for k, v in style.items())
            text = html.escape(line[start : match.start()])
            parts.append(f'<span style="{css}">{text}</span>')
        codes = iter(int(n) for n in match.group()[2:-1].split(";"))
        for code in codes:
            if code == 0:
                style.clear()
            elif code in (1, 22):
                style["font-weight"] = "bold" if code == 1 else "normal"
            elif code in (38, 48):
                if next(codes) != 2:
                    raise ValueError("Expected true color")
                field = "color" if code == 38 else "background-color"
                style[field] = f"rgb({next(codes)},{next(codes)},{next(codes)})"
            else:
                raise ValueError(f"Unexpected SGR code {code}")
        start = match.end()
    parts.append(html.escape(line[start:]))
    return "".join(parts)


def terminal_html(lines):
    body = "\n".join(terminal_row(line) for line in lines)
    return (
        '<!doctype html><meta charset="utf-8"><style>'
        "body{margin:0;background:#0d1627}pre{width:max-content;margin:0;padding:12px;"
        'font:16px/22px Menlo,"DejaVu Sans Mono",monospace;font-variant-ligatures:none}'
        f"span{{line-height:22px}}</style><pre>{body}</pre>"
    )


def policy_screen(folder):
    """Show the managed project after the second rollout in the handbook exercise."""
    store = Store(":memory:", clock=lambda: NOW - 300)
    key = folder / "practice.dailies-key"
    public = rollouts.generate(key)["public_key"]
    head = "1" * 40
    ref = "team/web#83"

    def write(action, at, **data):
        store.write("WEB-8", action, "Riley", user="Riley", now=NOW - at, **data)

    with closing(store.db):
        for number, config in [(41, "teams.yaml"), (42, "web-revision-2.yaml")]:
            package = folder / f"web-{number}.json"
            rollouts.sign(
                "Portal",
                ROOT / "examples" / config,
                "web",
                number,
                date(2099, 1, 1),
                "Demo",
                key,
                package,
                [],
            )
            options = (
                {"trust": public, "checkpoint": 41, "baseline": ROOT / "examples/organization.yaml"}
                if number == 41
                else {}
            )
            rollouts.activate(store, "Portal", package, **options)
            if number == 41:
                write("plan", 3600, title="Improve keyboard navigation", project="Portal")
                write("stage", 1200, name="build")
                write("pr", 1100, ref=ref, head=head, status="review")
            for check, source in [("tests", "ci"), ("accessibility", "human"), ("code-review", "human")]:
                write(
                    "review",
                    900 if number == 41 else 60,
                    ref=ref,
                    head=head,
                    check=check,
                    source=source,
                    outcome="pass",
                    detail=f"Demo {number}",
                )
            if number == 41:
                write("stage", 600, name="review")
        feature = store.read("WEB-8")
        data = reports.snapshot(feature, "delivery", NOW, {})
        lines, _, _ = dashboard.screen([data], feature.key, data, "delivery", NOW, 94, 27)
        return terminal_html(lines)


def sources():
    os.environ["TZ"] = "UTC"
    os.environ.pop("NO_COLOR", None)
    time.tzset()
    store = Store(":memory:", clock=lambda: NOW)
    with closing(store.db), patch.object(dashboard, "TRUE", True):
        key = demo(store)
        feature = store.read(key)
        chosen = {"claude", "codex", "kiro"}
        tools = [
            dict(id=k, name=p.name, status="missing", executable=k in chosen)
            for k, p in assistants.PROVIDERS.items()
        ]
        yield "setup", terminal_html(welcome.picker(tools, chosen, "portal", 76))
        yield "release", terminal_html(changelog.release_lines(82, changelog.product_releases(latest=True)))
        yield "changes", terminal_html(changelog.issue_lines(changelog.history(feature, 6), 82))
        cache = {}
        store.refresh(cache)
        rows = reports.choose(cache, False, NOW)
        for mode, height in HEIGHTS.items():
            focus = None if mode in ("attention", "board") else key
            data = None
            if focus and mode != "prs":
                data = reports.snapshot(feature, mode, NOW, store.history(feature))
            lines, _, _ = dashboard.screen(rows, focus, data, mode, NOW, 114, height)
            yield mode, terminal_html(lines)
        project = Project(store, milestone_demo(store))
        lines, _ = milestone_view.screen(project.run(), 114, 18, index=1)
        yield "milestones", terminal_html(lines)
        with tempfile.TemporaryDirectory() as tmp:
            yield "policy", policy_screen(Path(tmp))
            file = Path(tmp) / "report.html"
            publishing.publish(store, key, file)
            yield "report", file.read_text(encoding="utf-8")


WATCH_QUERY = "view=briefing&watch=API-24&watch=UI-92&watch=WEB-14&watch=QA-12&watch=DOC-4"


OVERLAP_QUERY = "view=briefing&watch=API&watch=WEB"


def overlap_sample(path):
    store = Store(path, clock=lambda: NOW)
    with closing(store.db):
        for key, count in (("API", 5), ("WEB", 6)):
            store.write(key, "plan", "Sam", title=f"Update {key}", project="Portal", now=NOW - 1000)
            for i in range(1, count + 1):
                at = NOW - 1000 + 100 * i
                store.write(key, "add", "Sam", name=f"Task {i}", now=at)
                if i < 4:
                    store.write(key, "start", "Sam", id=i, now=at)
                    store.write(key, "done", "Sam", id=i, now=at + 60)
        store.write("WEB", "depends", "Sam", add="local:API", condition="Confirm error format", tasks=[4])
    return web.view(path, OVERLAP_QUERY, None, True)[2]


def watch_sample(path):
    """A fork and a join with three measured tasks per issue."""
    store = Store(path, clock=lambda: NOW)
    with closing(store.db):
        for key, title, minutes in (
            ("API-24", "Publish the customer schema", 12),
            ("UI-92", "Confirm the sign-in layout", 8),
            ("WEB-14", "Connect the profile form", 15),
            ("QA-12", "Verify profile changes", 7),
            ("DOC-4", "Write the support checklist", 6),
        ):
            now = NOW - 9000
            store.write(key, "plan", "Sam", title=title, project="Portal", now=now)
            for n in range(1, 5):
                store.write(key, "add", "Sam", name=f"Task {n}", now=now)
                if n < 4:
                    store.write(key, "start", "Sam", id=n, now=now)
                    now += 60 * (minutes + n - 2)
                    store.write(key, "done", "Sam", id=n, now=now)
        for child, parent in (
            ("WEB-14", "API-24"),
            ("WEB-14", "UI-92"),
            ("QA-12", "WEB-14"),
            ("DOC-4", "API-24"),
        ):
            store.write(child, "depends", "Sam", add="local:" + parent, condition="Confirm the plan")
    return web.view(path, WATCH_QUERY, None, True)[2]


def browser_sample():
    """Use the normal response and packaged assets without a running server."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sample.db"
        store = Store(path, clock=lambda: NOW)
        with closing(store.db):
            web.populate_demo(store)
        team_demo(tmp, NOW)
        with patch("dailies.storage.time.time", return_value=NOW):
            queries = {
                "web": "view=work&key=GH-52&history=8",
                "web-issues": "view=issues",
                "web-review": "view=work&key=UI-92&project=Portal&history=8",
                "web-preflight": "view=work&key=API-142&project=Platform",
                "web-hierarchy": "view=work&key=PORTAL-200&project=Platform&dependencies=0",
                "web-milestones": "view=portfolio&project=Portal&milestone=profile&taskIssue=API-24&release=access&release=profile",
                "web-remaining": "view=portfolio&project=Portal&release=access&release=profile&releaseRemaining=1",
                "web-release-issues": "view=portfolio&project=Portal&release=access&release=profile&releaseDelivery=unknown",
                "web-briefing": "view=briefing&project=Portal",
                "briefing-week": "view=briefing&project=Portal&days=7",
                "web-activity": "view=activity&hours=1",
                "web-forecast": "view=forecast&key=REL-17&project=Launch+checks&hypothetical=1",
                "forecast-blocked": "view=forecast&key=REL-17&project=Launch+checks",
            }
            responses = {name: web.view(path, query, None, True)[2] for name, query in queries.items()}
            reader = Store(path, read_only=True)
            with closing(reader.db):
                project = Project(reader, "Portal")
                proposal = project.run("export")
                proposal["milestones"][2]["tasks"].pop("QA-12")
                proposal["milestones"][1]["tasks"]["QA-12"].append(3)
                responses["comparison"] = project.run(
                    "compare", document=proposal, releases=["access", "profile"]
                )
            responses["web-overlap"] = overlap_sample(Path(tmp) / "overlap.db")
            responses["web-order"] = watch_sample(Path(tmp) / "watch.db")
            responses["web-team"] = web.view(path, "view=team", None, True, shared=web.team.Folder(tmp))[2]
    assets = {route: (ROOT / "dailies/static" / name).read_text() for route, (name, _) in ASSETS.items()}
    return {**assets, **{name: json.dumps(body, sort_keys=True) for name, body in responses.items()}}


# Use the same fixed-clock responses as the full dashboard. Capture panels at
# double resolution so the numbers remain legible in the README's two columns.
README_PANELS = {
    "attempts": ("web-activity", "view=activity", "dark", "#agent-history", 25, 314),
    "checks": (
        "web-preflight",
        "issue=API-142&project=Platform&tab=Preflight",
        "light",
        ".preflight-verdict",
        12,
        314,
    ),
    "team": ("web-team", "view=team", "light", ".team-board .overview-heading", 17, 350),
    "today": ("web-briefing", "view=briefing&project=Portal", "dark", ".overview-heading", 14, 370),
}
README_PROGRESS = {"progress": 914, "compact": 442}


def capture_readme(page):
    def open_view(name, fragment, width, scheme, height=1420):
        page.set_viewport_size({"width": width, "height": height})
        page.emulate_media(color_scheme=scheme)
        page.goto(f"http://127.0.0.1/?capture={name}#{fragment}")

    for size, width in README_PROGRESS.items():
        for scheme in ("light", "dark"):
            name = f"readme-{size}-{scheme}"
            open_view(name, "issue=GH-52", width, scheme)
            page.locator(".now").wait_for()
            page.locator(".progress").screenshot(path=IMAGES / f"{name}.png", animations="disabled")

    for scheme in ("light", "dark"):
        open_view("readme-dashboard", "issue=GH-52", 1280, scheme, height=880)
        page.locator(".now").wait_for()
        page.locator("#build-version").filter(has_text=changelog.RELEASES[0]["version"]).wait_for()
        page.screenshot(path=IMAGES / f"readme-dashboard-{scheme}.png", animations="disabled")

    for name, (_, fragment, scheme, selector, margin, height) in README_PANELS.items():
        open_view(name, fragment, 520, scheme)
        if name == "attempts":
            page.locator("[data-activity-lane]").filter(has_text="API-24 · email-checks").click()
        panel = page.locator(selector).first
        panel.wait_for()
        # Measure from the top of the page, because opening a lane can scroll it.
        top = round(panel.evaluate("node => node.getBoundingClientRect().top + scrollY") - margin)
        page.screenshot(
            path=IMAGES / f"readme-{name}.png",
            full_page=True,
            clip={"x": 0, "y": top, "width": 520, "height": height},
        )


WITHDRAWAL = [
    dict(hook="Project journal", status="pending", attempted=1733213100),
    dict(hook="Review queue", status="filtered", attempted=1733213100),
    dict(hook="Team archive", status="hook accepted", attempted=1733213100),
    dict(hook="Earlier integration", status="unconfirmed", attempted=None),
]


def discussion_sample():
    with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
        source = ROOT / "examples" / "client-discussion.yaml"
        output = Path(tmp) / "discussion.html"
        client_board.export(str(source), str(output), True)
        return output.read_text(encoding="utf-8")


def capture_discussion(browser, source):
    page = browser.new_page(viewport={"width": 1160, "height": 820}, color_scheme="dark", offline=True)
    page.set_content(source)
    page.locator(".parent").press("Enter")
    assert page.locator("#published-access").evaluate("node=>node===document.activeElement")
    page.get_by_role("button", name="Reply to team · units").press("Enter")
    assert page.locator("#note").evaluate("node=>node===document.activeElement")
    page.locator("#note").fill("Yes, please show both.")
    page.locator("#panel").screenshot(path=IMAGES / "client-discussion.png")
    page.set_viewport_size({"width": 375, "height": 820})
    page.locator(".open").last.press("Enter")
    assert page.locator("#reply-context").is_hidden()
    page.locator(".open").first.press("Enter")
    assert page.locator("#note").input_value() == "Yes, please show both."
    assert page.locator("#reply-label").inner_text() == "Replying to team · units"
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.locator("#add").press("Enter")
    assert page.evaluate("feedbackNotes()") == [
        {"story": "HB-38", "text": "Yes, please show both.", "replyTo": "units"}
    ]
    image = {"name": "sample.png", "mimeType": "image/png", "buffer": page.locator("#cards").screenshot()}
    status = page.locator("#attachment-status")
    for _ in range(3):
        page.locator("#attachment").set_input_files(image)
        page.locator("#example img").wait_for()
        assert "HB-38" in status.inner_text()
        page.locator(".open").last.press("Enter")
        assert "HB-38" not in status.inner_text()
        page.locator(".open").first.press("Enter")
        page.locator("#add").press("Enter")
    assert "3 screenshots" in status.inner_text() and page.locator("#attach").is_disabled()
    for n in range(16):
        page.locator("#note").fill(f"Note {n}")
        page.locator("#add").press("Enter")
    page.locator("#note").fill("One more")
    assert page.locator("#add").is_disabled() and "20 notes" in status.inner_text()
    assert page.locator("#feedback").is_enabled()
    page.close()


def receipt_sample():
    """Build the real handoff from the public example. No workspace access."""
    with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
        source = ROOT / "examples" / "client-board.yaml"
        board = client_board.read(source)
        request = Path(tmp) / "request.json"
        next_board = Path(tmp) / "next.yaml"
        output = Path(tmp) / "return.html"
        proposal = dict(
            version=2,
            board=board["name"],
            baseRevision=board["revision"],
            boardDigest=client_board.digest(board),
            orderedStories=[story["id"] for story in reversed(board["stories"])],
        )
        request.write_text(json.dumps(proposal), encoding="utf-8")
        client_board.review(str(source), str(request), client_board.digest(proposal), str(next_board), True)
        client_board.export(str(next_board), str(output), True, receipt=[str(source), str(request)])
        return output.read_text(encoding="utf-8")


def capture_receipt(page, source):
    page.set_content(source)
    page.locator("#history-title").press("Enter")
    assert page.locator("#moves b").all_text_contents() == ["3 → 1", "1 → 3"]
    page.locator("#history-title").blur()
    page.screenshot(path=IMAGES / "client-receipt.png", full_page=True)
    for width, scheme in [(375, "dark"), (1160, "light")]:
        page.set_viewport_size({"width": width, "height": 820})
        page.emulate_media(color_scheme=scheme)
        page.locator("#note").fill("Keep this note")
        page.get_by_role("button", name="Move HB-38 down").press("Enter")
        page.locator("#request").press("Enter")
        assert page.locator("#accept").is_hidden() and page.locator("#competing").is_hidden()
        assert "Nothing has been sent" in page.locator("#receipt").inner_text()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.locator("#edit-order").press("Enter")
        page.locator("#reset").press("Enter")
        assert page.locator("#note").input_value() == "Keep this note"
        assert page.locator(".open small").first.inner_text().startswith("HB-38")


def check_receipt_and_note(page, sample):
    """Exercise the same receipt renderer and note colors used in the issue view."""
    data = json.loads(sample["web-preflight"])["issue"]["preflight"]
    item = data["observations"][0]
    item.update(ready=False, checks=[dict(item["checks"][0], state="stale")])
    data["observations"] = [item]
    for hold, expected in [(None, "Policy changed"), ("Recorded PR head changed.", "Stale evidence")]:
        item["hold"] = hold
        label = page.evaluate(
            """data => {
                const container = document.createElement("div");
                container.innerHTML = preflightView(data);
                return container.querySelector(".preflight-row .status").textContent;
            }""",
            data,
        )
        assert label == expected, (hold, label)

    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        # Measure the rendered note text against the issue page in linear sRGB.
        ratio = page.evaluate(
            """() => {
                const note = document.createElement("div");
                note.innerHTML = formattedNote("Run `tests`");
                document.querySelector("main").append(note);
                const luminance = color => {
                    const [r, g, b] = color.match(/[0-9]+/g).slice(0, 3).map(n => {
                        const c = n / 255;
                        return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
                    });
                    return 0.2126*r + 0.7152*g + 0.0722*b;
                };
                const ink = luminance(getComputedStyle(note.querySelector("code")).color);
                const paper = luminance(getComputedStyle(document.documentElement).backgroundColor);
                note.remove();
                return (Math.max(ink, paper) + 0.05) / (Math.min(ink, paper) + 0.05);
            }"""
        )
        assert ratio >= 4.5, (scheme, ratio)


def check_agent_groups(page):
    """An unlinked burst must leave space for the workflow timeline."""
    page.evaluate("""() => {
        const base = {provider:"Claude Code", scope:"session1", name:"Shell",
          outcome:"finished", started:data.now-20, finished:data.now-19};
        const calls = Array.from({length:98}, () => base);
        const pull = {url:"https://github.com/example/project/pull/2", state:"open"};
        calls.push({...base, outcome:"failed"}, {...base, outcome:"running", finished:null});
        document.querySelector(".activity-ledger").insertAdjacentHTML("beforebegin",
          liveTools([...calls, {...base, issue:"APP-1", pull},
            {...base, issue:"APP-1", name:"Build", finished:data.now-2}, {...base, provider:"Codex"},
            {...base, scope:"session2", outcome:"uncertain"}]));
    }""")
    groups = page.locator(".live-tools details")
    assert groups.count() == 4
    summary = groups.first.locator("summary")
    assert "100 calls" in summary.inner_text() and "1 failed" in summary.inner_text()
    assert "Shell running" in summary.inner_text()
    assert not page.locator(".live-tools li:visible").count()
    summary.press("Enter")
    rows = groups.first.locator("li:visible")
    assert rows.count() == 100
    assert "Running" in rows.first.inner_text() and "Failed" in rows.nth(1).inner_text()
    assert "current-branch" in groups.first.inner_text()
    assert "1 incomplete" in groups.nth(1).inner_text()
    summary.press("Space")
    assert not rows.count()
    linked = groups.filter(has_text="APP-1")
    assert "Last · Build" in linked.locator("summary").inner_text()
    linked.locator("summary").press("Enter")
    links = linked.locator("a")
    assert links.count() == 2
    for link in links.all():
        assert link.get_attribute("id")
        assert link.evaluate("el => document.getElementById(el.id) === el")
    page.locator(".live-tools").evaluate("el => el.remove()")
    page.evaluate("""() => {
        const report = {limit:100, providers:[{name:"Codex", calls:7, ended:6, linked:1}],
          unlinked:{noEvidence:1, noMatch:2, multiple:3}, noMatchBreakdown:{commonBranch:1, other:1}};
        document.querySelector(".activity-ledger").insertAdjacentHTML("beforebegin", hookStatus(report));
    }""")
    reasons = page.locator("#hook-status .link-reasons li:visible")
    assert not reasons.count()
    page.locator("#hook-status-toggle").press("Enter")
    assert [item.inner_text().split(" · ")[0].split() for item in reasons.all()] == [
        ["1", "No", "branch", "or", "PR"],
        ["1", "Common", "branch", "name"],
        ["1", "No", "matching", "issue"],
        ["3", "Multiple", "issues"],
    ]
    assert "dailies run ISSUE ASSISTANT" in reasons.nth(1).inner_text()
    assert page.locator("#hook-status").evaluate("el => el.scrollWidth <= el.clientWidth")
    page.locator("#hook-status").evaluate("el => el.remove()")


# These screens show the evidence that an issue keeps under Full detail.
FULL_DETAIL = "localStorage.setItem('dailies.now.detail', 'full')"


def settle(page):
    """Put the Ask bar at the end of the page, so that it does not cross the middle of a full-page capture."""
    page.add_style_tag(content="#ask{position:static}")


def capture_comparison(browser, sample):
    """Exercise the local-only dialog against a fixed, synthetic proposal."""
    page = browser.new_page(
        viewport={"width": 1366, "height": 920},
        color_scheme="dark",
        locale="en-US",
        timezone_id="UTC",
        reduced_motion="reduce",
    )
    page.clock.set_fixed_time(datetime.fromtimestamp(NOW, timezone.utc))

    def respond(route):
        from urllib.parse import urlsplit

        path = urlsplit(route.request.url).path
        if path in ASSETS:
            route.fulfill(content_type=ASSETS[path][1], body=sample[path])
        elif path in FONTS:
            route.fulfill(content_type="font/woff2", path=ROOT / "dailies/static" / path[1:])
        elif path == "/api/milestones/compare":
            assert route.request.post_data_json["releases"] == ["access", "profile"]
            route.fulfill(content_type="application/json", body=sample["comparison"])
        elif path == "/api/work":
            key = (
                "web-release-issues" if "releaseDelivery=unknown" in route.request.url else "web-milestones"
            )
            if "releaseRemaining=1" in route.request.url:
                key = "web-remaining"
            route.fulfill(json=dict(json.loads(sample[key]), demo=False))
        else:
            route.abort()

    page.route("**/*", respond)
    page.goto("http://127.0.0.1/#view=portfolio&project=Portal&release=access&release=profile")
    button = page.locator("#compare-plan")
    button.press("Enter")
    dialog = page.locator("#plan-compare")
    field = dialog.locator("input[type=file]")
    assert field.evaluate("x=>x===document.activeElement")
    field.set_input_files({"name": "release.yaml", "mimeType": "application/yaml", "buffer": b"version: 1"})
    dialog.locator(".compare-totals").wait_for()
    assert "2 left" in dialog.inner_text() and "3 left" in dialog.inner_text()
    dialog.screenshot(path=IMAGES / "web-comparison.png")
    page.set_viewport_size({"width": 375, "height": 812})
    page.emulate_media(color_scheme="light")
    assert dialog.evaluate("x=>x.scrollWidth<=x.clientWidth")
    page.keyboard.press("Escape")
    dialog.wait_for(state="detached")
    assert button.evaluate("x=>x===document.activeElement")
    remaining = page.locator("#release-remaining")
    remaining.press("Enter")
    tasks = page.locator(".remaining-tasks .release-issue")
    tasks.nth(1).wait_for()
    assert tasks.count() == 2 and "releaseRemaining=1" in page.url
    assert "API-24 #5" in tasks.first.inner_text() and "QA-12 #2" in tasks.last.inner_text()
    assert page.locator(".remaining-tasks").evaluate("x=>x.scrollWidth<=x.clientWidth")
    page.locator(".release-roadmap").screenshot(path=IMAGES / "web-remaining.png")
    tasks.last.focus()
    page.evaluate("() => document.querySelector('#refresh').onclick()")
    assert tasks.last.evaluate("x=>x===document.activeElement")
    toggle = page.locator("#release-unknown")
    toggle.press("Enter")
    rows = page.locator(".release-issue")
    rows.nth(2).wait_for()
    assert tasks.count() == 0 and "releaseRemaining" not in page.url
    assert rows.count() == 3
    assert "releaseDelivery=unknown" in page.url
    inspector = page.locator(".release-inspector")
    assert inspector.evaluate("x=>x.scrollWidth<=x.clientWidth")
    inspector.screenshot(path=IMAGES / "web-release-issues.png")
    toggle.press("Enter")
    rows.first.wait_for(state="detached")
    assert "releaseDelivery" not in page.url
    page.close()


def capture(pages, sample):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1160, "height": 820}, device_scale_factor=1.5)
        for mode, source in pages.items():
            page.set_content(source)
            path = IMAGES / f"{mode}.png"
            if mode == "report":
                page.screenshot(path=path, full_page=True)
            else:
                page.locator("pre").screenshot(path=path)
        capture_receipt(page, sample["client-receipt"])
        capture_discussion(browser, sample["client-discussion"])
        browser_page = browser.new_page(
            viewport={"width": 1440, "height": 1080},
            locale="en-US",
            timezone_id="UTC",
            reduced_motion="reduce",
        )

        portfolio_wait_fixture = False
        blocker_cleared = False

        def respond(route):
            from urllib.parse import parse_qs, urlsplit

            url = urlsplit(route.request.url)
            if url.path in ASSETS:
                route.fulfill(content_type=ASSETS[url.path][1], body=sample[url.path])
                return
            if url.path in FONTS:
                route.fulfill(content_type="font/woff2", path=ROOT / "dailies/static" / url.path[1:])
                return
            query = parse_qs(url.query)
            mode = query.get("view", ["work"])[0]
            if mode == "withdrawal":
                route.fulfill(json={"recipients": WITHDRAWAL})
                return
            key = {
                "issues": "web-issues",
                "work": {
                    "UI-92": "web-review",
                    "API-142": "web-preflight",
                    "PORTAL-200": "web-hierarchy",
                }.get(query.get("key", [""])[0], "web"),
                "portfolio": "web-milestones",
                "team": "web-team",
                "briefing": "briefing-week" if query.get("days") == ["7"] else "web-briefing",
                "activity": "web-activity",
                "forecast": "web-forecast" if query.get("hypothetical") == ["1"] else "forecast-blocked",
            }[mode]
            if mode == "briefing" and query.get("watch"):
                key = "web-overlap" if query["watch"] == ["API", "WEB"] else "web-order"
            body = sample[key]
            if mode == "portfolio" and blocker_cleared:
                payload = json.loads(body)
                overview = payload["overview"]
                overview["roadmap"]["blocked"] = 0
                for group in overview["plan"]["groups"]:
                    group["blocked"] = 0
                body = json.dumps(payload)
            if mode == "portfolio" and portfolio_wait_fixture:
                payload = json.loads(body)
                scope = payload["overview"]["taskScope"]
                scope["issue"] = query.get("taskIssue", [scope["issue"]])[0]
                started = payload["now"] - 60
                scope["tasks"][0].update(
                    status="waiting",
                    waits=[
                        dict(
                            start=started,
                            end=None,
                            actor="Riley",
                            origin="CLI",
                            seconds=60,
                            on="Sam",
                            reason="Confirm the revised test results. " * 12,
                        )
                    ],
                )
                body = json.dumps(payload)
            route.fulfill(content_type="application/json", body=body)

        browser_page.route("**/*", respond)
        browser_page.add_init_script(FULL_DETAIL)
        for name, fragment, ready, scheme in (
            ("web", "issue=GH-52", ".now", "light"),
            ("web-changelog", "issue=GH-52", ".now", "dark"),
            ("web-picker", "view=work", ".row", "dark"),
            ("web-catchup", "issue=GH-52", "#catchup", "dark"),
            ("web-team", "view=team", ".team-total", "light"),
            ("web-tour", "view=team&tour=team", ".tour-options", "light"),
            ("web-review", "issue=UI-92&project=Portal&tab=Delivery&tour=review", ".review-checks", "dark"),
            (
                "web-preflight",
                "issue=API-142&project=Platform&tab=Preflight",
                ".preflight-verdict",
                "light",
            ),
            ("web-hierarchy", "issue=PORTAL-200&project=Platform&tab=Hierarchy", ".tree-summary", "dark"),
            ("web-repositories", "issue=GH-52&tab=Repositories", ".repository-observation", "dark"),
            (
                "web-milestones",
                "view=portfolio&project=Portal&milestone=profile&taskIssue=API-24&release=access&release=profile",
                "#scoped-tasks [data-milestone-group]",
                "light",
            ),
            ("web-briefing", "view=briefing&project=Portal", ".brief-headline", "light"),
            ("web-activity", "view=activity", "#agent-history", "dark"),
            (
                "web-forecast",
                "view=forecast&issue=REL-17&project=Launch+checks",
                "#forecast-scenario",
                "light",
            ),
            (
                "web-dark",
                "view=portfolio&project=Portal&milestone=profile&taskIssue=API-24&release=access&release=profile",
                "#scoped-tasks [data-milestone-group]",
                "dark",
            ),
        ):
            browser_page.emulate_media(color_scheme=scheme)
            browser_page.goto(f"http://127.0.0.1/?capture={name}#{fragment}")
            browser_page.locator(ready).first.wait_for()
            settle(browser_page)
            if name in {"web", "web-review"}:
                badge = browser_page.locator(".facts [data-tab] small").first
                contrast = badge.evaluate("""element => {
                    const luminance = rgb => {
                        const [r, g, b] = rgb.match(/\\d+/g).map(value => {
                            const c = Number(value) / 255;
                            return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
                        });
                        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
                    };
                    let painted = element;
                    while (getComputedStyle(painted).backgroundColor === "rgba(0, 0, 0, 0)") {
                        painted = painted.parentElement;
                    }
                    const fg = luminance(getComputedStyle(element).color);
                    const bg = luminance(getComputedStyle(painted).backgroundColor);
                    return (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05);
                }""")
                assert contrast >= 4.5, (name, scheme, contrast)
            if name in {"web", "web-review"}:
                markers = browser_page.locator("#detail .task > :is(.mark, .live-ring)")
                assert markers.count() > 0
                assert markers.evaluate_all("""icons => icons.every(icon =>
                    icon.getAttribute("aria-hidden") === "true" && !icon.hasAttribute("aria-label") &&
                    (icon.parentElement.querySelector(".task-first strong") ||
                     icon.parentElement.querySelector(":scope > small"))?.innerText.trim()
                )""")
            if name == "web-changelog":
                browser_page.locator("#build-version").click()
                browser_page.locator(".edition").first.wait_for()
                build = changelog.RELEASES[0]
                footer = browser_page.locator("#build-version").inner_text()
                day = date.fromisoformat(build["date"])
                assert footer == f"Dailies {build['version']} · Updated {day:%b} {day.day}, {day.year}"
            if name == "web-picker":
                browser_page.locator("#pick-status").press("Enter")
                dialog = browser_page.locator("#status-dialog")
                dialog.locator('input[value="tasks-done"]').check()
                dialog.locator("#delivery-filter").select_option("unknown")
                dialog.screenshot(path=IMAGES / "web-delivery-filter.png")
                browser_page.keyboard.press("Escape")
                dialog.wait_for(state="detached")
                browser_page.locator("#project").click()
                browser_page.locator("#project:open").wait_for()
            if name == "web-catchup":
                browser_page.locator("#catchup summary").click()
                assert browser_page.locator("#catchup li").count() == 5
            if name == "web-review":
                assert "90%" in browser_page.locator(".review-checks").inner_text()
            if name == "web-team":
                assert browser_page.evaluate("pct({done:199,total:200})") == 99
                assert browser_page.locator(".team-item").count() == 7
            if name == "web-forecast":
                browser_page.locator("#forecast-scenario").click()
                browser_page.locator(".forecast-chart").wait_for()
            if name == "web-activity":
                check_agent_groups(browser_page)
                browser_page.locator("[data-activity-lane]").filter(
                    has_text="API-24 · email-checks"
                ).click()
            browser_page.screenshot(path=IMAGES / f"{name}.png", full_page=name != "web-changelog")
            if name == "web-hierarchy":
                graph = browser_page.locator(".dependency-list")
                assert "Unresolved" in graph.inner_text()
                assert graph.locator('[data-key="SEC-18"]').count() == 1
            if name == "web":
                picker = browser_page.locator("#issue-priority")
                picker.press("Space")
                browser_page.locator("#issue-priority:open").wait_for()
                assert picker.locator("option").evaluate_all(
                    "options => options.length === 3 && options.every(o => "
                    "o.offsetHeight <= 44 && o.scrollWidth <= o.clientWidth)"
                )
                browser_page.keyboard.press("Escape")
            if name == "web-milestones":
                assert (
                    "0 of 4 delivered · 1 pending · 3 unknown (no stages)"
                    in browser_page.locator(".overview-heading").first.inner_text()
                )
                delivery = browser_page.locator(".release-delivery")
                assert delivery.locator("b").inner_text() == "Delivery unknown"
                assert delivery.locator("span").inner_text() == "3 without stages"
                assert browser_page.locator(".release-roadmap strong").inner_text() == "75%"
                assert (
                    browser_page.locator(".release-activity").inner_text()
                    == "6 finished today · 1 working · 0 stale"
                )
                assert (
                    "1 stuck"
                    in browser_page.locator(".release-blockers [data-open-blocked=profile]").inner_text()
                )
                browser_page.locator('[data-milestone="profile"]').press("Enter")
                browser_page.locator("#milestone-title").wait_for(state="detached")
                original = browser_page.viewport_size
                browser_page.set_viewport_size({"width": 375, "height": 812})
                assert delivery.evaluate(
                    "el => el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().right <= innerWidth"
                )
                browser_page.locator('[data-open-blocked="profile"]').press("Enter")
                browser_page.locator("#milestone-title:focus").wait_for()
                assert browser_page.locator('[data-release][aria-pressed="true"]').count() == 2

                # Resolve and measure in one browser turn. Refresh replaces the DOM,
                # so an element handle captured earlier can return a detached zero rect.
                def focused_top():
                    top, bottom, header, height = browser_page.evaluate("""() => {
                        const title = document.querySelector("#milestone-title:focus");
                        const box = title.getBoundingClientRect();
                        return [box.top, box.bottom,
                            document.querySelector("header").getBoundingClientRect().bottom, innerHeight];
                    }""")
                    assert header <= top < bottom <= height
                    return top

                # A live response removes the shortcut above the focused heading.
                top = focused_top()
                blocker_cleared = True
                browser_page.evaluate("() => load(true)")
                assert not browser_page.locator(".release-blockers").count()
                assert abs(focused_top() - top) <= 1
                # Keep focus but scroll away. A refresh must not pull the reader back.
                browser_page.evaluate("window.scrollTo(0, 0)")
                blocker_cleared = False
                browser_page.evaluate("() => load(true)")
                assert browser_page.locator(".release-blockers").count() == 1
                assert browser_page.evaluate(
                    'document.activeElement.id === "milestone-title" && scrollY === 0'
                )
                browser_page.set_viewport_size(original)
                assert browser_page.evaluate("""() => {
                    const node = document.createElement("div");
                    node.innerHTML = releaseRoadmap({
                        plan: {approved:"v1",groups:[{id:"pilot",name:"Pilot",done:0,total:2}]},
                        roadmap: {included:["pilot"], missing:["retired"], changed:[],
                                  delivery:{issues:2,delivered:1,pending:0,unplanned:1},
                                  percent:null,done:0,total:2,left:2,blocked:0,finished_today:0,active:0,stale:0}
                    });
                    return node.querySelectorAll('[data-release][aria-pressed="true"]').length === 2
                        && node.textContent.includes("2 selected · 1 missing")
                        && node.textContent.includes("1 of 2 issues delivered")
                        && node.textContent.includes("1 unknown (no stages)")
                        && !node.querySelector("progress");
                }""")
            if name == "web":
                # The demo hides editing controls. Exercise the read-only CLI preview.
                browser_page.evaluate("openEditor('link', 1)")
                dialog = browser_page.locator("dialog[open]")
                dialog.locator('[name="category"]').select_option("issue")
                dialog.locator('[name="url"]').fill("org/repo#23")
                command = dialog.locator("pre").inner_text()
                assert "'org/repo#23' --kind issue --task 1" in command
                dialog.locator("#cancel-edit").press("Enter")
            if name == "web-briefing":
                browser_page.locator("#briefing-days").select_option("7")
                browser_page.get_by_role("heading", name="Work in this window").wait_for()
                change = browser_page.locator(".brief-grid .workspace-line:has(time)").first
                assert change.locator("span").first.bounding_box()["width"] > 100
                browser_page.locator('[data-journey="profile"]').press("Enter")
                browser_page.locator("#milestone-title:focus").wait_for()
                browser_page.evaluate("load(true)")
                assert browser_page.locator("#milestone-title:focus").count()
                browser_page.keyboard.press("Tab")
                assert browser_page.locator("#milestone-detail [data-scope-issue]:focus").count()
            if name == "web-changelog":
                browser_page.locator("#release-search").fill("#60")
                # Search matches partial text, so #60 also finds #600 to #609.
                refs = browser_page.locator(".edition li .change-heading").all_inner_texts()
                assert sum("#60" in ref.split() for ref in refs) == 1
                assert all("#60" in ref for ref in refs)
                browser_page.keyboard.press("Escape")
                assert not browser_page.locator("#release-search").input_value()
                browser_page.keyboard.press("Escape")
                browser_page.locator("#releases").wait_for(state="hidden")
                assert browser_page.locator("#build-version:focus").count()
            if name == "web-picker":
                browser_page.keyboard.press("Escape")
                browser_page.locator("#search").fill("publish")
                browser_page.locator("#project").click()
                browser_page.keyboard.press("Escape")
                assert browser_page.locator("#search").input_value() == "publish"
                browser_page.locator("#project").click()
                browser_page.keyboard.press("ArrowDown")
                browser_page.keyboard.press("Enter")
                assert browser_page.locator("#project").input_value()
            if name == "web-catchup":
                browser_page.locator("#mark-seen").click()
                assert not browser_page.locator("#catchup").count()
        browser_page.emulate_media(color_scheme="dark")
        browser_page.goto(f"http://127.0.0.1/?capture=web-order#{WATCH_QUERY}")
        settle(browser_page)
        toggle = browser_page.locator("#order-toggle")
        toggle.press("Enter")
        panel = browser_page.locator(".journey-time")
        lines = panel.inner_text().splitlines()
        assert lines.index("WEB-14 after API-24, UI-92") < lines.index("QA-12 after WEB-14")
        assert "31m–37m" in panel.inner_text()
        assert browser_page.evaluate("watchRange([205, 205, 205])") == "3m 25s"
        assert browser_page.evaluate("watchRange([1.5, 10, 42])") == "1.50s–42s"
        impact = browser_page.locator("#order-toggle-impact")
        assert "API-24 · 3 issues affected" in impact.inner_text()
        impact.press("Enter")
        assert "2 direct · DOC-4, WEB-14" in panel.inner_text()
        assert "1 indirect · QA-12" in panel.inner_text()
        panel.evaluate("node => node.scrollIntoView({block:'center'})")
        panel.screenshot(path=IMAGES / "web-order.png")
        for width in (375, 1366, 683):
            for theme in ("light", "dark"):
                browser_page.emulate_media(color_scheme=theme)
                browser_page.set_viewport_size({"width": width, "height": 900})
                assert panel.evaluate("node => node.scrollWidth <= node.clientWidth + 1")
                assert browser_page.evaluate("""() => {
                    const el = document.querySelector('.watch-impact');
                    const value = el.innerHTML;
                    const label = "<demo>" + "W".repeat(200);
                    el.innerHTML = watchImpact({ranking:[],cycles:[label]}, "cycle-preview");
                    const ok = el.querySelector('.cycle').textContent.includes(label) &&
                        !el.querySelector('demo') && el.scrollWidth <= el.clientWidth + 1;
                    el.innerHTML = value;
                    return ok;
                }""")
        impact.press("Space")
        toggle.press("Space")
        assert not panel.locator("details[open]").count()
        snapshot = browser_page.evaluate(
            """() => {
                const node = document.createElement('section');
                node.innerHTML = remainingSnapshot({...data.briefing.watch,
                    dashboard: {revision: 2, captured: 1700000000}});
                return [node.textContent, node.querySelector('#dashboard-order').textContent,
                        node.querySelector('#dashboard-order-impact').textContent];
            }"""
        )
        assert "API-24 · 3 issues affected" in snapshot[2]
        assert "layout v2" in snapshot[0] and "31m–37m" in snapshot[0]
        assert "Time by issue (5)" in snapshot[0] and "See task order" in snapshot[1]
        browser_page.set_viewport_size({"width": 390, "height": 844})
        browser_page.emulate_media(color_scheme="dark")
        browser_page.goto(f"http://127.0.0.1/?capture=web-overlap#{OVERLAP_QUERY}")
        settle(browser_page)
        toggle.press("Enter")
        assert "WEB · 2 tasks can overlap" in panel.inner_text()
        assert "WEB · 1 task after API" in panel.inner_text()
        assert "With dependencies · 3m" in panel.inner_text()
        assert "5m sequential" in panel.inner_text()
        panel.screenshot(path=IMAGES / "web-overlap.png")
        browser_page.goto("http://127.0.0.1/?capture=web-mobile#issue=GH-52")
        browser_page.locator(".now").first.wait_for()
        assert browser_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser_page.screenshot(path=IMAGES / "web-mobile.png")
        for width in (320, 768, 1440):
            browser_page.set_viewport_size({"width": width, "height": 844})
            assert browser_page.evaluate("""() => {
                const step = {name:"verify", lane:"ci", actor:"Jo", seconds:3,
                    expires:data.now+100, last:data.now-10};
                const issue = {at:data.now, status:"stale", tasks:[], steps:[
                    {...step, stale:true, name:"quiet"}, step, step, step,
                    {...step, name:"<em>"+"x".repeat(200)}]};
                const fixture = document.createElement("section");
                fixture.className = "progress";
                fixture.innerHTML = currentWork(issue);
                document.querySelector(".progress").after(fixture);
                const quiet = fixture.querySelector(".quiet");
                const extra = fixture.querySelector("details");
                extra.open = true;
                const ok = quiet.innerText.includes("Last report") && !quiet.querySelector(".live-ring")
                    && extra.innerText.includes("1 more working") && !extra.querySelector("em")
                    && fixture.querySelectorAll(".live-ring").length === 1
                    && document.documentElement.scrollWidth <= innerWidth
                    && !currentWork({...issue,status:"paused"}) && !currentWork({...issue,status:"delivered"})
                    && !currentWork({...issue,steps:issue.steps.slice(0,1)}).includes("live-ring");
                fixture.remove();
                return ok;
            }""")
            assert browser_page.evaluate("""() => {
                const reason = "Review is blocked until the failing checks pass. ".repeat(18);
                const issue = {tasks: [], blocked: [reason, "f".repeat(256)], delivery: {}};
                const progress = document.querySelector(".progress");
                progress.insertAdjacentHTML("beforeend", attentionBar(issue));
                const notice = progress.lastElementChild;
                const [, label, evidence] = notice.children;
                const text = document.createRange();
                text.selectNodeContents(label);
                const labelBox = label.getBoundingClientRect();
                const evidenceBox = evidence.getBoundingClientRect();
                const separated = innerWidth <= 700
                    ? evidenceBox.top >= labelBox.bottom : evidenceBox.left >= labelBox.right;
                const fits = text.getClientRects().length === 1 && separated &&
                    evidence.scrollWidth <= evidence.clientWidth + 1;
                notice.remove();
                return fits;
            }"""), f"Attention callout at {width}px"
        for width in (390, 1440):
            browser_page.set_viewport_size({"width": width, "height": 844})
            browser_page.evaluate("""() => {
                const notes = "Two checks remain open. ".repeat(12) + "\\n<em>original evidence</em>";
                const event = {label:"Test", title:"#19 Intake", outcome:"fail", detail:notes, at:data.now};
                const waits = [
                    {start:data.now-460, end:data.now-60, seconds:400, actor:"Riley", reason:"Review pending"},
                    {start:data.now-60, end:null, seconds:60, actor:"Riley", on:"Sam", reason:notes}
                ];
                const test = document.createElement("section");
                test.id = "update-layout-fixture";
                const pr = {label:"Pull request", title:"example/project#19", outcome:"open",
                    detail:"Recheck the keyboard order.", head:"1234567890abcdef", tasks:[19,20], at:data.now};
                test.innerHTML = updateRow(event, "test-update") + updateRow(pr, "test-pr")
                    + waitHistory({id:19, waits});
                document.querySelector("main").append(test);
            }""")
            fixture = browser_page.locator("#update-layout-fixture")
            assert fixture.get_by_text("Failed", exact=True).is_visible()
            assert fixture.get_by_text("1234567890abcdef", exact=True).is_visible()
            assert fixture.get_by_text("Tasks #19, #20", exact=True).is_visible()
            assert fixture.get_by_text("Recheck the keyboard order.", exact=True).is_visible()
            update = fixture.locator('[data-evidence="test-update"]')
            assert not update.locator("p").is_visible()
            update.locator("summary").click()
            assert update.locator("p").inner_text().endswith("<em>original evidence</em>")
            assert not update.locator("em").count()
            fixture.locator(".wait-history > summary").click()
            assert "2 waits" in fixture.inner_text()
            assert "Began" in fixture.inner_text() and "Ended" in fixture.inner_text()
            assert "Current wait" in fixture.inner_text() and "Still waiting" in fixture.inner_text()
            assert browser_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            fixture.evaluate("(el) => el.remove()")
        portfolio_wait_fixture = True
        browser_page.goto(
            "http://127.0.0.1/#view=portfolio&project=Portal&milestone=profile&taskIssue=API-24&release=access&release=profile"
        )
        history = browser_page.locator("#scoped-tasks .wait-history").first
        history.locator(":scope > summary").click()
        update = history.locator(".update-more")
        disclosure = update.locator("summary")
        disclosure.click()
        node = update.element_handle()
        browser_page.locator("#refresh").evaluate("(button) => button.click()")
        browser_page.wait_for_function("(old) => !old.isConnected", arg=node)
        assert update.locator("p").is_visible()
        assert disclosure.evaluate("(el) => el === document.activeElement")

        browser_page.locator('[data-scope-issue="QA-12"]').click()
        browser_page.locator('[data-scope-issue="QA-12"][aria-expanded="true"]').wait_for()
        assert history.get_attribute("open") is None
        assert update.get_attribute("open") is None
        portfolio_wait_fixture = False

        browser_page.goto("http://127.0.0.1/#view=work&issue=GH-52")
        priority = browser_page.locator("#issue-priority")
        priority.select_option("pinned")
        browser_page.evaluate("load(true)")
        assert priority.input_value() == "pinned"
        priority.select_option("deprioritized")
        assert priority.locator("option:checked").inner_text() == "Later"
        priority.select_option("normal")

        browser_page.emulate_media(color_scheme="dark")
        browser_page.evaluate("withdrawalStatus('DOC-14','fixture','help')")
        report = browser_page.locator("#withdrawal-report")
        report.locator("li").first.wait_for()
        report.screenshot(path=IMAGES / "web-withdrawal.png")
        browser_page.keyboard.press("Escape")
        report.wait_for(state="detached")

        readme = browser.new_page(
            device_scale_factor=2, locale="en-US", timezone_id="UTC", reduced_motion="reduce"
        )
        readme.route("**/*", respond)
        readme.add_init_script(FULL_DETAIL)
        check_receipt_and_note(browser_page, sample)
        capture_readme(readme)
        capture_comparison(browser, sample)
        browser.close()


def fingerprints(pages, images, manifest, *, refreshed, pending=None):
    """Hash each screen's source and published PNG.

    A screen with no committed manifest entry and no PNG is new. It is left out and reported as
    unpublished while a fragment is pending, because only a checkpoint may add the PNG.
    Every other missing PNG, and any missing PNG after a refresh or with nothing pending, is fatal.
    """
    known = {}
    if not refreshed and Path(manifest).exists():
        try:
            known = json.loads(Path(manifest).read_text(encoding="utf-8"))
        except ValueError:
            raise SystemExit(
                f"{Path(manifest).name} is not valid JSON. Run python -m tools.screens --refresh"
            ) from None
    waiting = pending_count(ROOT) if pending is None else pending
    fingerprint, unpublished = {}, []
    for name, source in pages.items():
        path = Path(images) / f"{name}.png"
        if not path.exists():
            if refreshed or not waiting or name in known:
                raise SystemExit(f"Missing screenshot {path.name}. Run python -m tools.screens --refresh")
            unpublished.append(name)
            continue
        fingerprint[name] = {
            "source": hashlib.sha256(source.encode()).hexdigest(),
            "image": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    return fingerprint, sorted(unpublished)


def prepare():
    """Build the screen sources and sample data. Needs no browser."""
    pages = dict(sources())
    sample = browser_sample()
    sample["client-receipt"] = receipt_sample()
    sample["client-discussion"] = discussion_sample()
    return pages, sample


def derive(pages, sample):
    """Add every screen built from the sample data, so `pages` names each published screenshot."""
    pages["client-receipt"] = sample["client-receipt"]
    pages["client-discussion"] = sample["client-discussion"]
    assets = {route: sample[route] for route in ASSETS}
    for name in (
        "web",
        "web-milestones",
        "web-briefing",
        "web-order",
        "web-overlap",
        "web-activity",
        "web-preflight",
        "web-hierarchy",
        "web-team",
        "web-review",
    ):
        pages[name] = json.dumps({**assets, "response": sample[name]}, sort_keys=True)
    pages["web-withdrawal"] = json.dumps([pages["web"], WITHDRAWAL, "dark"])
    pages["web-changelog"] = json.dumps({"scheme": "dark", "changelog": pages["web"]}, sort_keys=True)
    pages["web-picker"] = json.dumps(
        {**assets, "scheme": "dark", "issues": sample["web-issues"]}, sort_keys=True
    )
    pages["web-delivery-filter"] = json.dumps(
        {"scheme": "dark", "delivery_filter": pages["web-picker"]}, sort_keys=True
    )
    pages["web-catchup"] = json.dumps({"scheme": "dark", "catchup": pages["web"]}, sort_keys=True)
    pages["web-tour"] = json.dumps({"tour": "team", "board": pages["web-team"]}, sort_keys=True)
    pages["web-repositories"] = json.dumps({"scheme": "dark", "issue": pages["web"]}, sort_keys=True)
    pages["web-forecast"] = json.dumps(
        {**assets, "blocked": sample["forecast-blocked"], "scenario": sample["web-forecast"]},
        sort_keys=True,
    )
    pages["web-remaining"] = json.dumps([pages["web-milestones"], sample["web-remaining"]])
    pages["web-release-issues"] = json.dumps([pages["web-milestones"], sample["web-release-issues"]])
    pages["web-comparison"] = json.dumps([pages["web-milestones"], sample["comparison"]])
    pages["web-dark"] = json.dumps({"scheme": "dark", "board": pages["web-milestones"]}, sort_keys=True)
    pages["web-mobile"] = json.dumps(
        {"scheme": "dark", "viewport": [390, 844], "issue": pages["web"]}, sort_keys=True
    )
    for size, width in README_PROGRESS.items():
        for scheme in ("light", "dark"):
            pages[f"readme-{size}-{scheme}"] = json.dumps([pages["web"], width, scheme])
    for scheme in ("light", "dark"):
        pages[f"readme-dashboard-{scheme}"] = json.dumps([pages["web"], 1280, 880, scheme])
    for name, (source, *settings) in README_PANELS.items():
        pages[f"readme-{name}"] = json.dumps([pages[source], settings])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Render new PNGs using Playwright")
    parser.add_argument(
        "--sources",
        action="store_true",
        help="Print the SHA-256 of each screen's source as JSON. Reads no image and starts no browser",
    )
    args = parser.parse_args()
    if args.sources and args.refresh:
        parser.error("--sources lists screens without a browser, so it cannot be combined with --refresh")
    if args.sources:
        with redirect_stdout(sys.stderr):
            pages, sample = prepare()
            derive(pages, sample)
        print(
            json.dumps(
                {n: hashlib.sha256(p.encode()).hexdigest() for n, p in pages.items()}, sort_keys=True
            )
        )
        return
    pages, sample = prepare()
    if args.refresh:
        IMAGES.mkdir(exist_ok=True)
        capture(pages, sample)
    derive(pages, sample)
    fingerprint, unpublished = fingerprints(pages, IMAGES, MANIFEST, refreshed=args.refresh)
    if args.refresh:
        MANIFEST.write_text(json.dumps(fingerprint, indent=2) + "\n", encoding="utf-8")
    expected = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if expected != fingerprint:
        changed = [k for k in expected.keys() | fingerprint.keys() if expected.get(k) != fingerprint.get(k)]
        if not pending_notice(ROOT):
            raise SystemExit(f"Stale screenshots {changed}. Run python -m tools.screens --refresh")
        print(f"Stale until the next checkpoint: {sorted(changed)}", file=sys.stderr)
    if unpublished:
        print(f"New screens published at the next checkpoint: {unpublished}", file=sys.stderr)
    print(f"Checked {len(pages)} demo screens")


if __name__ == "__main__":
    main()
