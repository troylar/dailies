"""Build a self-contained offline HTML demo from the packaged Dailies viewer."""

import argparse
import base64
import json
import os
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from dailies import pages, pictures, reports, web
from dailies.storage import Store
from dailies.web_activity import WINDOWS
from dailies.web_overview import BRIEFING_DAYS

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ("shared.js", "tour.js", "pictures.js", "split.js", "pages.js", "app.js")
SAMPLE_TIME = 1780412400  # Fixed sample day for repeatable builds.


def seed_catchup(store):
    """Give the offline briefing real changes at each calendar boundary."""
    old = SAMPLE_TIME - 10 * 86400
    last_week = SAMPLE_TIME - 5 * 86400
    two_days_ago = SAMPLE_TIME - 2 * 86400
    key = "PORTAL-51"
    store.write(
        key,
        "plan",
        "Riley",
        title="Roll out profile recovery to customer support",
        project="Portal",
        now=old,
    )
    store.write(key, "add", "Riley", name="Verify recovery with a second browser", now=old)
    store.write(key, "add", "Riley", name="Review the release instructions", now=old)
    store.write(key, "start", "Riley", id=1, now=last_week - 1800)
    store.write(key, "done", "Riley", id=1, detail="Recovery passed in Safari and Chromium.", now=last_week)
    store.write(key, "add", "Sam", name="Check the expired-link copy", now=two_days_ago)
    store.write(
        key,
        "wait",
        "Riley",
        id=2,
        user="Riley",
        detail="Support to approve the release instructions.",
        now=SAMPLE_TIME - 3600,
    )

    key = "PORTAL-52"
    store.write(key, "plan", "Sam", title="Refresh the billing guide", project="Portal", now=old)
    store.write(key, "add", "Sam", name="Confirm new invoice fields", now=old)
    store.write(
        key,
        "note",
        "Sam",
        detail="Checked in. Still parked until the billing review.",
        check_in=True,
        now=SAMPLE_TIME - 60,
    )


def snapshot(folder):
    path = folder / "sample.db"
    store = Store(path, clock=lambda: SAMPLE_TIME)
    with closing(store.db):
        web.populate_demo(store)
        seed_catchup(store)
    web.team_demo(folder, SAMPLE_TIME)
    shared = web.team.Folder(folder)

    def read(**params):
        return web.view(path, urlencode(params), None, True, shared=shared, sample_time=SAMPLE_TIME)[2]

    workspace = read(view="work")
    rows = workspace["rows"]
    projects = workspace["projects"]
    issues = {row["key"]: read(key=row["key"], history=1000)["issue"] for row in rows}
    overview = {p: read(view="portfolio", project=p, finished=1)["overview"] for p in ["", *projects]}
    scopes = {}
    for project in projects:
        for group in overview[project].get("plan", {}).get("groups", []):
            milestone = group["id"] or "unassigned"
            for issue in group["issues"]:
                key = issue["key"]
                scopes.setdefault(project, {}).setdefault(milestone, {})[key] = read(
                    view="portfolio", project=project, milestone=milestone, taskIssue=key
                )["overview"]["taskScope"]
    activity = {}
    for hours in WINDOWS:
        page = 0
        window = read(view="activity", hours=hours)["activity"]
        lanes = list(window["lanes"])
        while window["more"]:
            page += 1
            window = read(view="activity", hours=hours, page=page)["activity"]
            lanes.extend(window["lanes"])
        activity[hours] = {"from": window["from"], "to": window["to"], "hours": hours, "lanes": lanes}
    # Every group arrives open. The offline script filters and closes them like the server does.
    everything = ",".join(f"{name}:1" for name in (*pages.LABELS, *pages.PROJECT_GROUPS))
    lists = {mode: read(view=mode, open=everything) for mode in ("issues", "projects", "people", "more")}
    project_pages = {p: read(view="project", project=p, open=everything) for p in projects}
    people = {row["name"] for group in lists["people"]["groups"] for row in group["rows"]}
    for page in (lists["people"], *project_pages.values()):
        people |= {row["name"] for row in page["pictures"]["people"]["rows"]}
    chosen = [dict(view="person", name=name) for name in sorted(people)]
    for project, page in project_pages.items():
        chosen += [dict(view="milestone", project=project, milestone=m["id"]) for m in page["milestones"]]
        chosen += [dict(view="pulls", project=project, stage=stage) for stage in pictures.STAGES]
    return {
        "lists": lists,
        "projectPages": project_pages,
        "drills": [dict(choice, page=read(**choice, open=everything)) for choice in chosen],
        "listLimits": {
            "short": pages.SHORT,
            "first": pages.FIRST,
            "spare": pages.SPARE,
            "more": pages.MORE,
            "closed": {
                "issues": [state for state in pages.STATES if state not in pages.URGENT],
                "projects": ["calm", "done"],
                "people": [],
            },
        },
        "releases": web.changelog.RELEASES,
        "now": workspace["now"],
        "projects": projects,
        "rows": rows,
        "delivery": {
            row["key"]: state
            for state in reports.DELIVERY_FILTERS
            for row in read(view="work", delivery=state)["rows"]
        },
        "issues": issues,
        "overview": overview,
        "scopes": scopes,
        "briefing": {
            p: {days: read(view="briefing", project=p, days=days)["briefing"] for days in BRIEFING_DAYS}
            for p in ["", *projects]
        },
        "activity": activity,
        "activityPageSize": web.web_activity.ISSUES_PER_PAGE,
        "forecast": {
            row["key"]: [
                read(view="forecast", key=row["key"], hypothetical=flag)["forecast"] for flag in (0, 1)
            ]
            for row in rows
        },
        "team": read(view="team")["team"],
    }


def build(output):
    os.environ["TZ"] = "UTC"
    time.tzset()
    with TemporaryDirectory() as directory:
        data = snapshot(Path(directory))

    assets = ROOT / "dailies" / "static"
    page = (assets / "index.html").read_text(encoding="utf-8")
    fonts = ("schibsted-grotesk.woff2", "rethink-sans.woff2", "fraunces-headline.woff2")
    fonts = {name: base64.b64encode((assets / name).read_bytes()).decode() for name in fonts}
    for name in ("shared.css", "app.css", "pictures.css", "split.css"):
        style = (assets / name).read_text(encoding="utf-8")
        for font, encoded in fonts.items():
            style = style.replace("/" + font, "data:font/woff2;base64," + encoded)
        page = page.replace(f'<link rel="stylesheet" href="/{name}" />', f"<style>{style}</style>")
    # One file has nothing to wait for, so it needs no start script and no preloaded fonts.
    page = page.replace('    <script src="/start.js"></script>\n', "")
    for font in fonts:
        page = page.replace(
            f'    <link rel="preload" href="/{font}" as="font" type="font/woff2" crossorigin />\n', ""
        )
    for name in SCRIPTS:
        page = page.replace(f'    <script defer src="/{name}"></script>\n', "")
    page = (
        page.replace(
            "This view follows the local tracker. Update tasks, test runs and reviews from your terminal or\n        coding assistant.",
            "This file contains a fixed sample workspace. Use the tour or browse the sample issues freely.",
        )
        .replace(
            # The Now page needs the local server, so a single offline file cannot open it.
            '          <a href="/now">Now</a>\n',
            "",
        )
        .replace('<a class="brand" href="/now">', '<a class="brand" href="#view=portfolio">')
        .replace(
            "Press <kbd>Ctrl</kbd> + <kbd>C</kbd> in the terminal to stop the server.",
            "Copy this HTML file to share the same demo. It opens directly in a browser.",
        )
    )
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", r"\u003c")
    scripts = [
        (ROOT / "tools" / "demo_offline.js").read_text(encoding="utf-8"),
        *((assets / name).read_text(encoding="utf-8") for name in SCRIPTS),
    ]
    inline = f'<script id="demo-data" type="application/json">{payload}</script>\n' + "\n".join(
        f"<script>{script}</script>" for script in scripts
    )
    output.write_text(page.replace("</body>", inline + "\n</body>"), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="path to the generated HTML file")
    args = parser.parse_args()
    build(args.output)
    print(args.output.resolve())


if __name__ == "__main__":
    main()
