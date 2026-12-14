"""Build a self-contained offline HTML demo from the packaged Dailies viewer."""

import argparse
import json
import os
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from dailies import web
from dailies.storage import Store
from dailies.web_activity import WINDOWS

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_TIME = 1780412400  # Fixed sample day for repeatable builds.


def snapshot(folder):
    path = folder / "sample.db"
    store = Store(path, clock=lambda: SAMPLE_TIME)
    with closing(store.db):
        web.populate_demo(store)
    web.team_demo(folder, SAMPLE_TIME)
    shared = web.team.Folder(folder)

    def read(**params):
        return web.view(path, urlencode(params), None, True, shared=shared, sample_time=SAMPLE_TIME)[2]

    workspace = read(view="work")
    rows = workspace["rows"]
    projects = workspace["projects"]
    issues = {row["key"]: read(key=row["key"], history=1000)["issue"] for row in rows}
    overview = {p: read(view="portfolio", project=p)["overview"] for p in ["", *projects]}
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
    return {
        "releases": web.changelog.RELEASES,
        "now": workspace["now"],
        "projects": projects,
        "rows": rows,
        "issues": issues,
        "overview": overview,
        "scopes": scopes,
        "briefing": {p: read(view="briefing", project=p)["briefing"] for p in ["", *projects]},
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
    page = page.replace(
        '<link rel="stylesheet" href="/app.css" />',
        "<style>" + (assets / "app.css").read_text(encoding="utf-8") + "</style>",
    )
    for name in ("tour.js", "app.js"):
        page = page.replace(f'    <script defer src="/{name}"></script>\n', "")
    page = page.replace(
        "This view follows the local tracker. Update tasks, test runs and reviews from your terminal or\n        coding assistant.",
        "This file contains a fixed sample workspace. Use the tour or browse the sample issues freely.",
    ).replace(
        "Press <kbd>Ctrl</kbd> + <kbd>C</kbd> in the terminal to stop the server.",
        "Copy this HTML file to share the same demo. It opens directly in a browser.",
    )
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", r"\u003c")
    scripts = [
        (ROOT / "tools" / "demo_offline.js").read_text(encoding="utf-8"),
        *((assets / name).read_text(encoding="utf-8") for name in ("tour.js", "app.js")),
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
