"""Keyboard and responsive checks for the local handoff dialog on a disposable store."""

import os
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright

from dailies import handoff, web
from dailies.storage import Store


def main():
    with TemporaryDirectory() as home:
        os.environ.update(
            HOME=home, DAILIES_DB=str(Path(home) / "work.db"), DAILIES_USER="Maya", DAILIES_CONTINUITY="1"
        )
        path = Path(home) / "work.db"
        store = Store(path)
        with closing(store.db), web.server(path, 0, False, edit=True) as srv, sync_playwright() as pw:

            def add(kind, **kv):
                return store.write("WEB-7", kind, "Sam", user="Sam", **kv)

            add("plan", title="Review checkout", project="Shop")
            add("add", name="Update receipt")
            add("add", name="Check checkout")
            add("add", name="Verify empty cart", parent=2, test=True)
            add("done", id=1)
            pin = handoff.preview(store, "WEB-7")["pin"]
            add("result", id=3, outcome="pass")
            add("add", name="Check <b>invoice</b> " + "A" * 165)
            Thread(target=srv.serve_forever, daemon=True).start()
            browser = pw.chromium.launch()
            for w in [375, 683, 1366]:
                for theme in ["dark", "light"]:
                    page = browser.new_page(
                        viewport=dict(width=w, height=880), color_scheme=theme, reduced_motion="reduce"
                    )
                    page.set_default_timeout(7000)
                    errors = []
                    page.on("pageerror", lambda e, found=errors: found.append(str(e)))
                    page.goto(f"http://127.0.0.1:{srv.server_port}/#view=work&issue=WEB-7")
                    page.locator("#preview-plan").press("Enter")
                    dialog = page.locator("#plan-draft")
                    rem = page.locator("#remaining-plan")
                    full = page.locator("#plan-draft > pre")
                    field = dialog.locator("input")
                    focus = dialog.get_by_text("Remaining work", exact=True)
                    full.get_by_text("Verify empty cart").wait_for()
                    focus.press("Enter")
                    rem.get_by_text("1 left · 2 of 3 done").wait_for()
                    assert focus.evaluate("el=>el===document.activeElement")
                    assert not rem.locator("b").count() and "Verify empty cart" not in rem.inner_text()
                    assert dialog.evaluate("el=>el.scrollWidth<=el.clientWidth")
                    field.fill(pin)
                    assert not rem.inner_text()
                    page.locator("#compare-handoff-pin").press("Enter")
                    rem.get_by_text("Verify empty cart").wait_for()
                    assert page.locator("dialog[open]").count() == 1
                    assert "Plan changed" in dialog.inner_text() and "Test" in rem.inner_text()
                    dialog.evaluate("el=>el.scrollTop=0")
                    dialog.get_by_text("Full plan", exact=True).press("Enter")
                    full.get_by_text("Update receipt").wait_for()
                    assert field.input_value() == pin and "invoice" not in full.inner_text()
                    field.fill("bad")
                    page.locator("#compare-handoff-pin").press("Enter")
                    dialog.get_by_text("Cannot open", exact=False).wait_for()
                    assert not full.inner_text() and not rem.inner_text()
                    page.locator("#latest-plan").press("Enter")
                    full.get_by_text("invoice").wait_for()
                    page.keyboard.press("Escape")
                    assert not errors, errors
                    page.close()
                    print(w, theme)
            browser.close()
            srv.shutdown()


if __name__ == "__main__":
    main()
