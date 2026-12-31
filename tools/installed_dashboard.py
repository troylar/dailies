"""Exercise the installed CLI and foreground dashboard with an isolated browser."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from dailies import upgrade


@contextmanager
def dashboard(root, env, *options):
    output = root / "startup.txt"
    with output.open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-I", "-X", "utf8", "-m", "dailies", "web", "--no-open", *options],
            env=env,
            cwd=root,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and process.poll() is None:
                match = re.search(rb"http://127[.]0[.]0[.]1:[0-9]+/", output.read_bytes())
                if match:
                    yield match.group().decode() + "#view=work&issue=WIN-2"
                    return
                time.sleep(0.1)
            raise RuntimeError(output.read_text(encoding="utf-8") or "No dashboard URL")
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def check_team_notices(page, url):
    """Exercise encrypted report notices without requiring native keys on Windows."""
    prefix = "Current encrypted snapshot is unavailable to this recipient · "
    publisher = "00000000-0000-4000-8000-000000000001"
    board = dict(
        warnings=[prefix + publisher, "Conflicting records"],
        projects=[],
        sources=[],
        items=[],
        count=0,
        page=0,
        unassigned=0,
        totals=dict(done=0, total=0, blocked=0, disputed=0),
    )

    def reply(route):
        route.fulfill(json=dict(team=board, configured=True, encrypted=True, signed=True, demo=False))

    page.route("**/api/work?*", reply)
    page.goto(url.split("#")[0] + "?team-check#view=team")
    notice = page.locator("#team-excluded-toggle")
    expect(notice).to_have_text("1 report excluded from totals")
    expect(page.locator(".team-board .attention")).to_have_text("Conflicting records")
    expect(page.locator(".team-board")).to_contain_text("No reports available with this key")
    expect(page.get_by_text(publisher)).to_be_hidden()
    notice.press("Enter")
    expect(page.get_by_text(publisher)).to_be_visible()
    board["warnings"].append(prefix + publisher[:-1] + "2")
    expect(notice).to_have_text("2 reports excluded from totals", timeout=15000)
    expect(notice).to_be_focused()
    expect(page.get_by_text(publisher)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    notice.press("Space")
    expect(page.get_by_text(publisher)).to_be_hidden()
    board["warnings"].clear()
    expect(page.locator(".team-board")).to_contain_text("No published work matches", timeout=15000)
    expect(notice).to_have_count(0)
    record = dict(
        owner="Riley",
        project="Portal",
        key="INV-8",
        status="Blocked",
        updated=1,
        published=1,
        source=publisher,
        revision=1,
        done=0,
        total=1,
        blockers=1,
        working=[],
        refs=[],
    )
    item = dict(
        id="inv",
        title="Check inventory",
        problems=[],
        depth=0,
        blocked=True,
        records=[record],
        done=0,
        total=1,
    )
    board.update(count=1, unassigned=1, items=[item], sources=[dict(record, count=1)])
    board["totals"].update(total=1, blocked=1)
    expect(page.locator(".team-total strong")).to_have_text("0 of 1 task complete", timeout=15000)
    expect(page.locator("#subline")).to_contain_text("1 item ·")
    page.locator(".team-item summary").press("Enter")
    expect(page.locator(".team-report")).to_contain_text("0 of 1 own task")
    expect(page.locator(".team-report")).to_contain_text("1 blocker")
    expect(page.locator(".team-report")).not_to_contain_text("1 blockers")
    expect(page.locator(".team-report")).not_to_contain_text("1 own tasks")


def check_filter_reopen(page):
    """Reopen in the same turn, before the browser dispatches the previous close event."""
    for action, expected in (("cancel", ""), ("apply", "unknown")):
        observed = page.evaluate(
            """action => {
                const trigger = document.querySelector("#pick-status");
                trigger.focus();
                trigger.click();
                const prior = document.querySelector("#status-dialog");
                prior.querySelector("select").value = "unknown";
                prior.close(action);
                trigger.click();
                return [document.querySelectorAll("#status-dialog").length,
                        document.querySelectorAll("#delivery-filter").length,
                        document.querySelector("#delivery-filter").value];
            }""",
            action,
        )
        assert observed == [1, 1, expected], (action, observed)
        expect(page.locator("#status-dialog [data-open-only]")).to_be_focused()
        page.keyboard.press("Escape")
        expect(page.locator("#pick-status")).to_be_focused()
    page.locator("#current-status").press("Enter")
    expect(page.locator("#current-status")).to_be_hidden()


def check_navigation(page, url):
    """Reach every page, filter the Issues page and find an issue with the keyboard only."""
    headline = page.locator("#headline")
    search = page.locator("#search")
    rows = page.locator("#detail .row a")
    for name, expected in (
        ("Projects", "1 project"),
        ("People", "1 needs you|working now|Nobody"),
        ("More", "Everything else"),
    ):
        page.locator(".views").get_by_text(name, exact=True).press("Enter")
        expect(headline).to_have_text(re.compile(expected))
        expect(page.locator(".views [aria-current]")).to_have_text(name)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
    page.locator("#more-work").press("Enter")
    expect(headline).to_have_text("1 open issue")
    expect(rows).to_have_count(1)
    check_filter_reopen(page)
    page.locator("#pick-status").press("Enter")
    delivery = page.locator("#delivery-filter")
    delivery.press("n")
    expect(delivery).to_have_value("unknown")
    page.locator("#status-dialog [value=apply]").press("Enter")
    expect(page.locator("#current-status")).to_contain_text("No stages")
    expect(rows).to_have_count(1)
    page.locator("#current-status").press("Enter")
    expect(page.locator("#current-status")).to_be_hidden()
    search.fill("no matches here")
    expect(rows).to_have_count(0)
    page.locator("#clear").press("Enter")
    expect(search).to_have_value("")
    expect(rows).to_have_count(1)
    page.evaluate("() => load(true)")
    # Open a result before the search box has acted on the last keystroke.
    page.evaluate("""() => {
        const search = document.querySelector("#search");
        search.value = "Manila";
        search.dispatchEvent(new Event("input", {bubbles: true}));
        const link = document.querySelector("#detail .row a");
        link.focus();
        link.click();
    }""")
    expect(headline).to_have_text("Manila handoff")
    page.wait_for_timeout(400)
    expect(headline).to_have_text("Manila handoff")
    expect(headline).to_be_focused()
    page.evaluate("() => load(true)")
    expect(headline).to_be_focused()
    for opener in (
        page.locator("#global-find"),
        page.locator('[data-tab="Pull requests"]'),
        page.locator('[data-action="start"][data-task="1"]'),
        page.locator('[data-action="start"][data-task="2"]'),
    ):
        opener.focus()
        page.evaluate("() => load(true)")
        expect(opener).to_be_focused()
        opener.press("/")
        expect(page.locator("#finder input")).to_be_focused()
        page.evaluate("() => load(true)")
        page.keyboard.press("Escape")
        expect(opener).to_be_focused()
    simple = page.locator('[name="detail"][value="simple"]')
    simple.press("Space")
    page.locator('[name="detail"][value="full"]').press("ArrowLeft")
    expect(page.locator(".facts")).to_have_count(0)
    simple.press("ArrowRight")
    expect(page.locator(".facts")).to_have_count(1)
    page.locator('.facts [data-view="forecast"]').press("Enter")
    expect(headline).to_have_text("Time left")
    page.goto(url)
    expect(page.locator(".facts")).to_be_visible()


def check_protected_names(browser, url):
    """Browser history keeps titles and link addresses. Neither may name protected work."""
    page = browser.new_page()

    def protect(route):
        response = route.fetch()
        route.fulfill(response=response, body=response.text().replace("<html ", "<html data-protected ", 1))

    root = url.split("#")[0]
    page.route(root, protect)
    try:
        page.goto(url)
        expect(page.locator("#headline")).to_have_text("Manila handoff")
        assert page.title() == "Dailies", page.title()
        page.locator(".views").get_by_text("More", exact=True).click()
        page.locator("#more-work").click()
        link = page.locator("#detail .row a")
        expect(link).to_have_attribute("href", "#view=work")
        link.click()
        expect(page.locator("#headline")).to_have_text("Manila handoff")
        assert page.title() == "Dailies", page.title()
    finally:
        page.close()


def check_expiring_step(page):
    """Keep the revision fixed and expire only the selected workflow timer."""
    endpoint = "**/api/work?*"
    data = page.evaluate("() => data")
    step = data["issue"]["steps"][0]
    step["expires"] = data["issue"]["at"]
    requests = []

    def respond(route):
        requests.append(route.request.headers.get("if-none-match"))
        if len(requests) == 2:
            step["stale"] = True
            data["issue"].update(status="stale", working=[])
        route.fulfill(json=data, headers={"ETag": '"fixed"'})

    page.route(endpoint, respond)
    try:
        page.evaluate("() => load(true)")
        expect(page.locator(".work-timers.quiet")).to_contain_text("Last report", timeout=10000)
        expect(page.locator(".work-timers .live-ring")).to_have_count(0)
        page.evaluate("() => load()")
        assert requests[:3] == [None, None, '"fixed"'], requests
    finally:
        page.unroute(endpoint, respond)


class Startup:
    """Keep bounded timing evidence without collecting URLs, bodies or browser error text."""

    def __init__(self, page):
        self.started = time.monotonic()
        self.events = deque(maxlen=16)
        self.first_status = {}
        self.errors = 0
        page.on("request", lambda request: self.network(request, "start"))
        page.on("response", lambda response: self.network(response.request, response.status))
        page.on("requestfinished", lambda request: self.network(request, "finish"))
        page.on("requestfailed", lambda request: self.network(request, "failed"))
        page.on("pageerror", self.page_error)
        page.on("crash", lambda _: self.mark("crash"))

    def mark(self, event):
        self.events.append((int((time.monotonic() - self.started) * 1000), event))

    def page_error(self, _):
        self.errors += 1
        self.mark("script-error")

    def network(self, request, state):
        url = urlsplit(request.url)
        if request.is_navigation_request():
            name = "document"
        elif url.path == "/app.js":
            name = "app"
        elif url.path == "/api/work" and "view=work" in url.query.split("&"):
            name = "work"
        else:
            return
        if isinstance(state, int):
            self.first_status.setdefault(name, state)
        self.mark(f"{name}-{state}")

    def describe(self, width, stage):
        observations = " ".join(f"{ms}ms/{event}" for ms, event in self.events)
        first = " ".join(
            f"{name}={self.first_status.get(name, 'none')}" for name in ("document", "app", "work")
        )
        return (
            f"Dashboard {width}px · {stage} · script errors {self.errors} · first {first} · {observations}"
        )


def show_full_detail(page):
    """Start with the choice that Full detail saves, in a browser that has not chosen yet."""
    page.add_init_script(
        "if (!localStorage.getItem('dailies.now.detail')) localStorage.setItem('dailies.now.detail', 'full')"
    )


def open_page(browser, url, width, checks, *, outage=False):
    page = browser.new_page(
        viewport={"width": width, "height": 850}, color_scheme="light" if width < 500 else "dark"
    )
    show_full_detail(page)
    startup = Startup(page)
    checks.append(startup)
    stage = "navigation"
    try:
        if outage:
            page.route("**/api/work?*", lambda route: route.fulfill(status=503, json={"error": "offline"}))
        page.goto(url)
        startup.mark("loaded")
        if outage:
            stage = "offline notice"
            expect(page.locator("#error")).to_be_visible()
            assert startup.first_status.get("work") == 503
            page.unroute("**/api/work?*")
        stage = "issue heading"
        expect(page.locator("#headline")).to_contain_text("Manila handoff", timeout=15000)
        if outage:
            stage = "recovery"
            expect(page.locator("#error")).to_be_hidden()
            expect(page.locator("#issue-priority")).to_have_value("pinned")
            assert any(event == "work-200" for _, event in startup.events)
            print("Verified automatic startup recovery from a synthetic 503 and retained the pin")
        return page
    except Exception:
        # Playwright exception text can include the target URL and actual DOM content.
        raise AssertionError(startup.describe(width, stage)) from None


def luminance(rgb: str) -> float:
    assert rgb.startswith("rgb("), rgb
    channels = [int(value) / 255 for value in re.findall(r"\d+", rgb)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))


COLORS = """node => {
    let bg = node;
    while (getComputedStyle(bg).backgroundColor === "rgba(0, 0, 0, 0)") {
        bg = bg.parentElement;
    }
    return [getComputedStyle(node).color, getComputedStyle(bg).backgroundColor];
}"""


def contrast(label):
    low, high = sorted(map(luminance, label.evaluate(COLORS)))
    return (high + 0.05) / (low + 0.05)


def check_label_contrast(browser, url):
    """Read actual text and nearest opaque background colors in the installed demo.

    The header, the facts of an issue and its repository labels are measured at desktop, phone and
    narrow widths in both themes. Hover and keyboard activation are exercised.
    """
    base = url.split("#")[0] + "#view=work&issue=GH-52"
    for width in (1366, 375, 320):
        page = browser.new_page(viewport={"width": width, "height": 850}, reduced_motion="reduce")
        show_full_detail(page)
        try:
            page.goto(base)
            tab = page.locator('[data-tab="Repositories"]')
            tab.focus()
            tab.press("Enter")
            for scheme in ("light", "dark"):
                page.emulate_media(color_scheme=scheme)
                for selector in ("#subline", ".views button", ".facts small", ".repository-branches small"):
                    labels = page.locator(selector)
                    expect(labels.first).to_be_visible()
                    for label in labels.all():
                        page.mouse.move(0, 0)
                        for hover in (False, True):
                            if hover:
                                label.hover()
                            ratio = contrast(label)
                            assert ratio >= 4.5, (width, scheme, selector, hover, ratio)
                        fits = label.evaluate("node => node.scrollWidth <= node.clientWidth + 1")
                        assert fits, (width, scheme, selector, "clipped")
        finally:
            page.close()


def check_answers(page, url, cli):
    """Answer by keyboard in the default view. Focus never sits behind the bar at the bottom."""
    for task, question in (("1", "Which inbox should we use?"), ("2", "Waiting for a go-ahead")):
        cli("wait", task, question, "--on", "me")
    page.goto(url.split("#")[0] + "now")
    buttons = page.locator("[data-ask]")
    expect(buttons).to_have_count(2)
    expect(page.locator("#now")).to_contain_text("Riley asks: Which inbox should we use?")
    expect(page.locator("#now")).to_contain_text("Riley says: Waiting for a go-ahead")
    for _ in range(25):
        page.keyboard.press("Tab")
        assert page.evaluate("""() => {
            const bar = document.querySelector("#ask"), item = document.activeElement;
            if (getComputedStyle(bar).position !== "sticky" || bar.contains(item) || item === document.body) return true;
            return item.getBoundingClientRect().bottom <= bar.getBoundingClientRect().top + 1;
        }""")
    buttons.first.press("Enter")
    field = page.locator("#answer-text")
    expect(field).to_be_focused()
    field.fill("Not finished")
    page.keyboard.press("Escape")
    expect(buttons.first).to_be_focused()
    buttons.first.press("Enter")
    expect(field).to_have_value("Not finished")
    # Somebody changes the question while the dialog is open.
    cli("wait", "1", "Which shared inbox?", "--on", "me")
    field.press("Control+Enter")
    expect(page.locator("#answer-box [role=status]")).to_contain_text("The question changed")
    expect(field).to_have_value("Not finished")
    page.keyboard.press("Escape")
    expect(page.locator("#now")).to_contain_text("Which shared inbox?", timeout=15000)
    for left, words in ((1, "Go ahead"), (0, "The shared one")):
        buttons.first.press("Enter")
        field.fill(words)
        page.get_by_role("button", name="Save answer").press("Enter")
        expect(page.locator("#answer-title")).to_have_text("Answer saved")
        expect(buttons).to_have_count(left)
        page.get_by_role("button", name="Done").press("Enter")
        expect(buttons if left else page.locator("h1")).to_be_focused()
    assert [task["answer"]["text"] for task in cli("show")["tasks"]] == ["The shared one", "Go ahead"]


def check_arcs_rise_once(browser, root):
    """Raise the arcs on a tab's first page only, even when a later one is slow to answer."""
    page = browser.new_page()
    show_full_detail(page)
    page.add_init_script("""
        window.risen = 0;
        document.addEventListener("transitionrun", (e) => { if (e.target.closest?.("#share")) risen++; }, true);
    """)

    def slow(route):
        answer = route.fetch()
        report = answer.json()
        report["next"].update(done=1, total=2, percent=50)  # Arcs show only with a milestone.
        time.sleep(0.7)  # Longer than start.js waits before it shows the page as it is.
        route.fulfill(response=answer, json=report)

    page.route("**/api/work?view=now*", slow)
    for first in (True, False):
        page.goto(root + "now")
        expect(page.locator("#share text")).to_have_text("50%", timeout=15000)
        page.wait_for_timeout(500)
        assert bool(page.evaluate("risen")) is first, ("arcs", first, page.evaluate("risen"))
        page.goto("about:blank")
    page.close()


def check_failed_page(browser, root):
    """A server that answered with a failure is never reported as out of reach."""
    page = browser.new_page()
    cause = "Dailies is running, but this page failed (KeyError, pages.py line 1). Your work is safe."
    page.route("**/api/work?*", lambda route: route.fulfill(status=500, json={"error": cause}))
    page.goto(root + "#view=portfolio")
    expect(page.locator("#error")).to_contain_text(cause, timeout=15000)
    expect(page.locator("#connection")).to_have_text("Updates paused")
    expect(page.locator("#headline")).to_have_text("Can’t read your work")
    expect(page.locator("#detail")).not_to_contain_text("Loading")
    page.unroute("**/api/work?*")
    expect(page.locator("#connection")).to_have_text("Up to date", timeout=15000)
    expect(page.locator("#headline")).not_to_have_text("Can’t read your work")
    page.close()


def check_upgrade_steps(browser, root):
    """Older data shows its upgrade steps in place of the page, and the page comes back by itself."""
    guide = upgrade.guide(5)
    for path in ("now", "#view=portfolio"):
        page = browser.new_page(viewport={"width": 375, "height": 812})
        page.add_init_script("navigator.clipboard.writeText = () => Promise.reject(new Error());")
        page.route(
            "**/api/work?*",
            lambda route: route.fulfill(status=503, json={"error": "old", "upgrade": guide}),
        )
        page.goto(root + path)
        expect(page.locator("#headline")).to_have_text(guide["title"], timeout=15000)
        expect(page.locator("#upgrade code")).to_have_text([step["command"] for step in guide["steps"]])
        expect(page.locator("#ask")).to_be_hidden()
        copy = page.get_by_role("button", name="Copy " + guide["steps"][0]["command"])
        copy.press("Enter")
        expect(page.locator("#upgrade li").first).to_contain_text("Couldn’t copy.")
        page.wait_for_timeout(6000)  # Retries must keep the focus and the message.
        expect(copy).to_be_focused()
        expect(page.locator("#upgrade li").first).to_contain_text("Couldn’t copy.")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), path
        page.unroute("**/api/work?*")
        expect(page.locator("#upgrade")).to_have_count(0, timeout=15000)
        expect(page.locator("#headline")).not_to_have_text(guide["title"])
        expect(page.locator("#ask")).to_be_visible()
        page.close()


def check_steady_pages(browser, url, cli):
    """Never show an empty page before a drawn one, and never rebuild what a refresh did not change."""
    root = url.partition("#")[0]
    watch = """
        localStorage.setItem("dailies.appearance", "dark");
        window.firstSeen = [];
        document.addEventListener("DOMContentLoaded", () => {
          const root = document.documentElement;
          const note = () => {
            const seen = getComputedStyle(document.body).visibility === "visible";
            if (seen && !firstSeen.length) firstSeen.push(document.querySelector("#headline").textContent);
          };
          firstSeen.theme = root.dataset.theme;
          note();
          new MutationObserver(note).observe(root, {attributes: true, attributeFilter: ["class"]});
        });
    """
    # Without the time limit of start.js, a slow test machine cannot reveal the page early.
    unlimited = """
        const later = window.setTimeout;
        window.setTimeout = (step, wait, ...rest) => wait === 400 ? 0 : later(step, wait, ...rest);
    """
    page = browser.new_page(viewport={"width": 1366, "height": 850}, color_scheme="light")
    page.add_init_script(watch + unlimited)
    show_full_detail(page)
    for path in ("now", "#view=portfolio", "now", "#view=work&issue=WIN-2"):
        page.goto(root + path)
        expect(page.locator("#headline")).to_be_visible(timeout=15000)
        first = page.evaluate("[...firstSeen]")
        assert len(first) == 1 and first[0] != "Loading your work", (path, first)
        assert page.evaluate("firstSeen.theme") == "dark", path
        page.goto("about:blank")

    page.goto(url)
    title = page.locator('[data-focus-task="1"]')
    expect(title).to_be_visible()
    page.evaluate("""() => {
        window.keptNodes = [...document.querySelectorAll("#tasks *, #issue-priority")];
        document.querySelector("#issue-priority")?.focus();
    }""")
    cli("note", "The refresh keeps every task in place")
    expect(page.locator("#detail")).to_contain_text("The refresh keeps every task in place", timeout=15000)
    assert page.evaluate("keptNodes.length > 5")
    assert not page.evaluate("keptNodes.filter(node => !node.isConnected).length")

    # A list that somebody opened stays open through a change.
    cli("link", "https://example.invalid/tracker/1")
    page.locator('[data-tab="Hierarchy"]').click()
    refs = page.locator("#panel details", has_text="Linked tracker references")
    refs.locator("summary").click()
    expect(refs).to_have_attribute("open", "")
    cli("note", "The refresh leaves an open list open")
    expect(page.locator("#detail")).to_contain_text("leaves an open list open", timeout=15000)
    expect(refs).to_have_attribute("open", "")
    page.close()

    check_arcs_rise_once(browser, root)
    check_failed_page(browser, root)
    check_upgrade_steps(browser, root)

    # A slow server gets an honest loading page instead of a blank one.
    page = browser.new_page(viewport={"width": 375, "height": 850})
    page.add_init_script(watch)
    held = []
    page.route("**/api/work?*", lambda route: held.append(route))
    page.goto(root + "now")
    expect(page.locator("#headline")).to_have_text("Loading your work")
    expect(page.locator("#headline")).to_be_visible()
    for route in held:
        route.abort()
    page.close()
    print("Pages stay hidden until they are drawn, and a refresh keeps what did not change")


def exercise(root, browser):
    env = dict(
        {k: v for k, v in os.environ.items() if not k.startswith("DAILIES_")},
        HOME=str(root),
        USERPROFILE=str(root),
        DAILIES_USER="Riley",
        DAILIES_DB=str(root / "Résumé data.db"),
        DAILIES_UPDATE_CHECK="0",
        PYTHONUTF8="1",
    )

    def cli(action, *args):
        return json.loads(
            subprocess.check_output(
                [sys.executable, "-I", "-X", "utf8", "-m", "dailies", action, "WIN-2", *args, "--json"],
                env=env,
                cwd=root,
                timeout=20,
                encoding="utf-8",
            )
        )

    with dashboard(root, env, "--demo") as url:
        check_label_contrast(browser, url)

    cli("plan", "Manila handoff", "--project", "Portal")
    cli("add", "Verify receipt")
    cli("add", "Confirm delivery")
    initial = cli("show")["event_count"]
    checks = []

    with dashboard(root, env) as url:
        page = open_page(browser, url, 1366, checks)
        page.locator('[data-action="start"][data-task="1"]').click()
        expect(page.locator("#task-editor [type=submit]")).to_have_text("Copy command")
        page.locator("#cancel-edit").click()
        with page.expect_response("**/api/settings") as saved:
            page.locator("#issue-priority").select_option("pinned")
        assert saved.value.ok
        phone = open_page(browser, url, 375, checks)
        expect(phone.locator("#issue-priority")).to_have_value("pinned")
        open_page(browser, url, 375, checks, outage=True).close()
        assert cli("show")["event_count"] == initial
        for view in (page, phone):
            expect(view.locator(".numbers p")).to_contain_text("0 of 2 done")
        check_navigation(phone, url)
        check_protected_names(browser, url)
        cli("wait", "2", "Review the receipt", "--on", "Sam")
        cli("begin", "verify", "--lane", "checks", "--task", "1")
        issue = cli("show")
        assert issue["status"] == "blocked" and issue["working"] == ["verify"]
        for view in (page, phone):
            timers = view.locator(".progress .work-timers")
            expect(timers).to_contain_text("verify", timeout=15000)
            expect(timers).to_contain_text("checks")
            expect(timers.locator(".live-ring")).to_have_count(1)
            expect(view.locator(".progress .wait-call")).to_contain_text("Review the receipt")
            assert view.evaluate("document.documentElement.scrollWidth <= innerWidth")
        check_expiring_step(phone)
        cli("end", "verify", "ok", "--lane", "checks")
        cli("pause", "2")
        cli("done", "1")
        for view in (page, phone):
            expect(view.locator(".numbers p")).to_contain_text("1 of 2 done", timeout=15000)
            assert view.evaluate("document.documentElement.scrollWidth <= innerWidth")
            check_team_notices(view, url)
            view.close()
        check_steady_pages(browser, url, cli)

    with dashboard(root, env) as url:
        cli("reopen", "1")
        for width in (1366, 375):
            page = open_page(browser, url, width, checks)
            check_answers(page, url, cli)
            page.close()
        cli("done", "1")

    with dashboard(root, env, "--edit") as url:
        page = open_page(browser, url, 1366, checks)
        expect(page.locator("#issue-priority")).to_have_value("pinned")
        page.locator('[data-action="start"][data-task="2"]').click()
        page.get_by_role("button", name="Start timer", exact=True).click()
        expect(page.locator('[data-action="pause"][data-task="2"]')).to_be_visible()
        assert cli("show")["tasks"][1]["status"] == "active"
        page.close()
    assert not any(check.errors for check in checks), "Unexpected dashboard script error"
    print("CLI and foreground dashboard round trip passed at 375 and 1366 pixels")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="Dailies browser ") as folder, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge" if sys.platform == "win32" else None)
        try:
            exercise(Path(folder), browser)
        finally:
            browser.close()
