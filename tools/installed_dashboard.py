"""Exercise the installed CLI and foreground dashboard with an isolated browser."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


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

    cli("plan", "Manila handoff", "--project", "Portal")
    cli("add", "Verify receipt")
    cli("add", "Confirm delivery")
    initial = cli("show")["event_count"]
    errors = []

    def open_page(url, width):
        page = browser.new_page(
            viewport={"width": width, "height": 850}, color_scheme="light" if width < 500 else "dark"
        )
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        expect(page.locator("#detail h1")).to_contain_text("Manila handoff", timeout=15000)
        return page

    with dashboard(root, env) as url:
        page = open_page(url, 1366)
        page.locator('[data-action="start"][data-task="1"]').click()
        expect(page.locator("#task-editor [type=submit]")).to_have_text("Copy command")
        page.locator("#cancel-edit").click()
        with page.expect_response("**/api/priority") as saved:
            page.locator("#issue-priority").select_option("pinned")
        assert saved.value.ok
        phone = open_page(url, 375)
        expect(phone.locator("#issue-priority")).to_have_value("pinned")
        assert cli("show")["event_count"] == initial
        for view in (page, phone):
            expect(view.locator(".numbers p")).to_contain_text("0 of 2 done")
        cli("done", "1")
        for view in (page, phone):
            expect(view.locator(".numbers p")).to_contain_text("1 of 2 done", timeout=15000)
            assert view.evaluate("document.documentElement.scrollWidth <= innerWidth")
            view.close()

    with dashboard(root, env, "--edit") as url:
        page = open_page(url, 1366)
        expect(page.locator("#issue-priority")).to_have_value("pinned")
        page.locator('[data-action="start"][data-task="2"]').click()
        page.get_by_role("button", name="Start timer", exact=True).click()
        expect(page.locator('[data-action="pause"][data-task="2"]')).to_be_visible()
        assert cli("show")["tasks"][1]["status"] == "active"
        page.close()
    assert not errors, errors
    print("CLI and foreground dashboard round trip passed at 375 and 1366 pixels")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="Dailies browser ") as folder, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge" if sys.platform == "win32" else None)
        try:
            exercise(Path(folder), browser)
        finally:
            browser.close()
