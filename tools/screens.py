"""Check fixed-clock Dailies output against the published screenshots."""

import argparse
import hashlib
import html
import json
import os
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from dailies import dashboard, milestone_view, publishing, reports
from dailies.demo import demo, milestone_demo
from dailies.milestones import Project
from dailies.storage import Store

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


def sources():
    os.environ["TZ"] = "UTC"
    os.environ.pop("NO_COLOR", None)
    time.tzset()
    store = Store(":memory:")
    with closing(store.db), patch("time.time", return_value=NOW), patch.object(dashboard, "TRUE", True):
        key = demo(store)
        feature = store.read(key)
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
            file = Path(tmp) / "report.html"
            publishing.publish(store, key, file)
            yield "report", file.read_text(encoding="utf-8")


def capture(pages):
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
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Render new PNGs using Playwright")
    args = parser.parse_args()
    pages = dict(sources())
    if args.refresh:
        IMAGES.mkdir(exist_ok=True)
        capture(pages)
    fingerprint = {}
    for name, source in pages.items():
        image = (IMAGES / f"{name}.png").read_bytes()
        fingerprint[name] = {
            "source": hashlib.sha256(source.encode()).hexdigest(),
            "image": hashlib.sha256(image).hexdigest(),
        }
    if args.refresh:
        MANIFEST.write_text(json.dumps(fingerprint, indent=2) + "\n", encoding="utf-8")
    expected = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if expected != fingerprint:
        changed = [k for k in expected.keys() | fingerprint.keys() if expected.get(k) != fingerprint.get(k)]
        raise SystemExit(f"Stale screenshots {changed}. Run python -m tools.screens --refresh")
    print(f"Checked {len(pages)} demo screens")


if __name__ == "__main__":
    main()
