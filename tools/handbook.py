"""Verify the actual offline handbook palette and keyboard journey after mkdocs build."""

import re
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright


def _luminance(rgb: str) -> float:
    assert rgb.startswith("rgb("), rgb
    channels = [int(value) / 255 for value in re.findall(r"\d+", rgb)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))


def _contrast(page: Page, selector: str) -> None:
    """Check opaque guide text against its nearest painted ancestor."""
    page.evaluate("""() => Promise.all(document.getAnimations()
        .filter(a => a.effect.getTiming().iterations !== Infinity)
        .map(a => a.finished.catch(() => null)))""")
    colors = page.locator(selector).first.evaluate(
        """el => {
            let bg = el;
            while (getComputedStyle(bg).backgroundColor === "rgba(0, 0, 0, 0)") bg = bg.parentElement;
            return [getComputedStyle(el).color, getComputedStyle(bg).backgroundColor];
        }"""
    )
    low, high = sorted(map(_luminance, colors))
    assert (high + 0.05) / (low + 0.05) >= 4.5, (selector, colors)


def _buttons(page: Page, folder: Path) -> None:
    page.goto((folder / "index.html").as_uri())
    for mode in ("light", "dark"):
        page.emulate_media(media="screen", color_scheme=mode)
        for selector in (".md-button--primary", ".md-button:not(.md-button--primary)"):
            button = page.locator(selector)
            page.mouse.move(0, 0)
            button.blur()
            _contrast(page, selector)
            button.hover()
            _contrast(page, selector)
            page.mouse.move(0, 0)
            button.focus()
            _contrast(page, selector)


def _launch(page: Page, folder: Path) -> None:
    for mode in ("light", "dark"):
        page.emulate_media(media="screen", color_scheme=mode)
        page.goto((folder / "index.html").as_uri())
        page.get_by_role("link", name="Watch five issues", exact=True).press("Enter")
        page.wait_for_url("**/features.html#five-issues-one-launch")
        article = page.locator("article")
        assert "33% of tasks complete" in article.inner_text()
        assert "0 of 5 issues delivered" in article.inner_text()
        meter = article.get_by_role("progressbar", name="Completed practice tasks")
        assert meter.evaluate("el => el.value === 2 && el.max === 6")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        article.get_by_role("link", name="Save a layout", exact=True).press("Enter")
        page.wait_for_url("**/web.html#saved-dashboards")
        assert page.locator("#saved-dashboards").count() == 1


def _check(page: Page, folder: Path) -> None:
    url = (folder / "pilot.html").as_uri() + "#rehearse-records-failures-offline"
    page.goto(url)
    page.locator("#rehearse-records-failures-offline").wait_for()
    page.locator("button.lookup").focus()
    for mode, background in (("light", "rgb(250, 250, 246)"), ("dark", "rgb(20, 34, 45)")):
        page.emulate_media(color_scheme=mode)
        assert page.evaluate("getComputedStyle(document.body).backgroundColor") == background, mode
        assert page.url == url and page.locator("button.lookup:focus").count()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        for selector in ("h1", ".md-typeset h2", "article p", "article code", "th", "td"):
            _contrast(page, selector)
        page.keyboard.press("/")
        search = page.locator("#lookup input")
        assert search.evaluate("el => el === document.activeElement")
        assert page.locator("#lookup").evaluate("el => getComputedStyle(el).backgroundColor") == background
        assert page.locator(".matches a").count()
        search.fill("zz-no-such-record-test")
        assert "No matches" in page.locator(".matches").inner_text()
        search.fill("rehearse records")
        page.keyboard.press("ArrowDown")
        assert page.locator(".matches a:focus").count()
        for selector in ("#lookup input", ".matches a:focus strong", ".matches a:focus span"):
            _contrast(page, selector)
        page.keyboard.press("Escape")
        assert page.locator("button.lookup:focus").count()
    page.emulate_media(media="print")
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(250, 250, 246)"


def exercise(folder: Path) -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge" if sys.platform == "win32" else None)
        try:
            for width in (375, 1366):
                page = browser.new_page(
                    viewport={"width": width, "height": 860}, offline=True, reduced_motion="reduce"
                )
                page.set_default_timeout(5000)
                _check(page, folder.resolve())
                _buttons(page, folder.resolve())
                _launch(page, folder.resolve())
                page.close()
                print(f"Offline handbook passed at {width}px in light, dark and print")
        finally:
            browser.close()


if __name__ == "__main__":
    exercise(Path(sys.argv[1]))
