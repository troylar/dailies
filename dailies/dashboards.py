"""Versioned personal layouts. Portable YAML carries no selectors or cached results."""

import json
import re
from collections import Counter
from pathlib import Path

import yaml

from . import policy, privacy, roadmap, rollup
from .tracker import Error, require

WIDGETS = ("progress", "states", "requests", "issues")
SORTS = ("recent", *roadmap.SORTS)
PAGE = 25
LIMIT = 10000
FIELDS = {"version", "widgets", "order"}
MUTATIONS = ("save", "restore", "pin", "unpin")


def register(parser):
    parser.add_argument("view_id", nargs="?", help="personal dashboard ID")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--save", metavar="YAML", help="save a local layout or bind a portable template")
    mode.add_argument("--validate", metavar="YAML", help="check a layout without writing")
    mode.add_argument(
        "--restore", type=int, metavar="N", help="copy a previous definition into a new revision"
    )
    mode.add_argument("--pin", type=int, metavar="N", help="keep using a particular layout revision")
    mode.add_argument("--unpin", action="store_true")
    mode.add_argument(
        "--share", action="store_true", help="print portable YAML without titles, selectors or results"
    )
    mode.add_argument("--diff", type=int, nargs=2, metavar="N")
    parser.add_argument("--base", type=int, help="expected latest revision, 0 for a new dashboard")
    parser.add_argument("--revision", type=int, help="inspect an exact layout revision with live data")
    parser.add_argument("--title", help="local title for a portable template")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--project", action="append", help="bind a portable template to a local project")
    scope.add_argument("--issue", action="append", help="bind a portable template to particular issues")
    parser.add_argument("--page", type=int, default=1)


def writing(opts):
    return any(opts[k] is not None for k in MUTATIONS[:-1]) or opts["unpin"]


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS dashboards(
        viewer TEXT NOT NULL,slug TEXT NOT NULL,rev INTEGER NOT NULL,created REAL NOT NULL,
        body TEXT NOT NULL,restored INTEGER,PRIMARY KEY(viewer,slug,rev))""")
    db.execute("""CREATE TABLE IF NOT EXISTS dashboard_pins(
        viewer TEXT NOT NULL,slug TEXT NOT NULL,rev INTEGER NOT NULL,PRIMARY KEY(viewer,slug))""")


def valid_id(slug):
    require(
        isinstance(slug, str) and re.fullmatch("[a-z][a-z0-9-]{0,47}", slug),
        "Choose a short dashboard ID using lowercase letters, numbers and hyphens.",
    )


def validate(doc, *, portable=False):
    require(
        isinstance(doc, dict)
        and set(doc) == (FIELDS if portable else FIELDS | {"title", "scope"})
        and type(doc["version"]) is int
        and doc["version"] == 1,
        "Expected a version 1 dashboard with known fields.",
    )
    widgets = doc["widgets"]
    require(
        isinstance(widgets, list)
        and 1 <= len(widgets) <= len(WIDGETS)
        and all(w in WIDGETS for w in widgets)
        and len(set(widgets)) == len(widgets),
        "Choose distinct supported widgets.",
    )
    require(doc["order"] in SORTS, "Choose a supported issue order.")
    if portable:
        return
    title, scope = doc["title"], doc["scope"]
    require(
        isinstance(title, str) and title.isprintable() and title.strip() and len(title) <= 100,
        "Choose a dashboard title up to 100 characters.",
    )
    require(
        isinstance(scope, dict) and set(scope) in ({"projects"}, {"issues"}), "Choose projects or issues."
    )
    keys = next(iter(scope.values()))
    require(
        isinstance(keys, list)
        and 1 <= len(keys) <= 25
        and all(isinstance(k, str) and k.isprintable() and k.strip() and len(k) <= 200 for k in keys)
        and len(set(keys)) == len(keys),
        "Choose 1–25 distinct local projects or issues.",
    )
    privacy.screen(doc, "dashboard")


def parse(text):
    require(isinstance(text, str) and len(text.encode()) <= 16384, "Use up to 16 KiB of dashboard YAML.")
    try:
        doc = policy.load_yaml(text)
    except policy.ConfigError as exc:
        raise Error("Invalid dashboard YAML. Use explicit fields without aliases or duplicates.") from exc
    validate(doc, portable=isinstance(doc, dict) and set(doc) == FIELDS)
    return doc


def index(db, viewer):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dashboards'").fetchone():
        return {}
    rows = db.execute(
        """SELECT d.slug,max(d.rev),p.rev FROM dashboards d
        LEFT JOIN dashboard_pins p ON p.viewer=d.viewer AND p.slug=d.slug
        WHERE d.viewer=? GROUP BY d.slug ORDER BY p.rev IS NULL,d.slug""",
        (viewer,),
    )
    return {slug: dict(head=head, pin=pin) for slug, head, pin in rows}


def get(db, viewer, slug, revision):
    require(type(revision) is int and 1 <= revision < 2**63, "Choose a positive revision.")
    row = db.execute(
        "SELECT body,created,restored FROM dashboards WHERE viewer=? AND slug=? AND rev=?",
        (viewer, slug, revision),
    ).fetchone()
    require(row, "Dashboard revision unavailable.")
    definition = json.loads(row[0])
    validate(definition)
    return dict(definition=definition, revision=revision, created=row[1], restored=row[2])


def change(db, viewer, now, payload):
    require(isinstance(payload, dict), "Choose a dashboard change.")
    slug, op, base = payload.get("id"), payload.get("op"), payload.get("base")
    valid_id(slug)
    require(op in MUTATIONS, "Unsupported dashboard change.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        ensure(db)
        views = index(db, viewer)
        head = views.get(slug, {}).get("head", 0)
        require(
            type(base) is int and head == base,
            "Dashboard changed. Review the latest revision and preserve your draft.",
        )
        require(
            head or op == "save" and len(views) < 100,
            "Choose an existing dashboard or stay within 100 dashboards.",
        )
        revision = payload.get("revision")
        if op == "save":
            doc = payload.get("definition")
            validate(doc)
        elif op == "unpin":
            db.execute("DELETE FROM dashboard_pins WHERE viewer=? AND slug=?", (viewer, slug))
            return
        else:
            doc = get(db, viewer, slug, revision)["definition"]
            if op == "pin":
                db.execute("INSERT OR REPLACE INTO dashboard_pins VALUES(?,?,?)", (viewer, slug, revision))
                return
        # Reject oversized queries before committing a layout that cannot be opened.
        render(db, viewer, doc, now)
        db.execute(
            "INSERT INTO dashboards VALUES(?,?,?,?,?,?)",
            (viewer, slug, head + 1, now, json.dumps(doc), revision if op == "restore" else None),
        )


def render(db, viewer, doc, now, page=1, *, members=None):
    """Constrain the query before looking at counts, issue labels or ordering."""
    validate(doc)
    require(type(page) is int and 1 <= page <= LIMIT // PAGE, "Invalid dashboard page.")
    scope = doc["scope"]
    column = "project" if "projects" in scope else "feature"
    keys = next(iter(scope.values()))
    order = doc["order"]
    sort = (
        "coalesce(json_extract(body,'$.change_at'),json_extract(body,'$.updated')) DESC"
        if order == "recent"
        else f"json_extract(body,'$.roadmap.{roadmap.SORTS[order]}') ASC NULLS LAST"
    )
    results = db.execute(
        f"""SELECT body FROM summaries WHERE {column} IN (SELECT value FROM json_each(?))
        ORDER BY {sort},feature LIMIT ?""",
        (json.dumps(keys), LIMIT + 1),
    )
    rows = []
    states = Counter()
    requests = []
    found = set()
    count = without_stages = 0
    for (raw,) in results:
        require(len(rows) < LIMIT, "Dashboard exceeds 10,000 issues. Narrow the scope.")
        row = json.loads(raw)
        found.add(row["project" if column == "project" else "key"])
        state = row["status"]
        without_stages += rollup.lacks_stages(row, state)
        if state != "paused" and any(r["expires"] < now for r in row["running"] + row["steps"]):
            state = "stale"
        states[state] += 1
        rows.append(
            dict(
                key=row["key"],
                title=row["title"],
                project=row["project"],
                status=state,
                done=row["done"],
                total=row["total"],
                roadmap={k: v for k, v in row.get("roadmap", {}).items() if k in roadmap.FIELDS},
            )
        )
        if "requests" in doc["widgets"]:
            for wait in row["requests"]:
                if wait["on"].casefold() == viewer.casefold():
                    count += 1
                    if members is not None or len(requests) < PAGE:
                        requests.append(dict(key=row["key"], task=wait["task"], title=wait["name"]))
    if members is not None:
        members.extend(rows)
    offset = (page - 1) * PAGE
    values = dict(
        progress=rollup.progress(rows, without_stages=without_stages),
        states=dict(sorted(states.items())),
        requests=dict(total=count, items=requests),
        issues=dict(
            page=page,
            more=members is None and len(rows) > offset + PAGE,
            items=rows if members is not None else rows[offset : offset + PAGE],
        ),
    )
    return dict(
        captured=now,
        **({"totals": values["progress"]} if members is not None else {}),
        unmatched=len(keys) - len(found),
        widgets=[dict(type=w, value=values[w]) for w in doc["widgets"]],
    )


def read(db, viewer, now, slug=None, revision=None, page=1):
    views = index(db, viewer)
    if slug is None:
        return dict(
            views=[
                dict(id=k, title=get(db, viewer, k, v["pin"] or v["head"])["definition"]["title"], **v)
                for k, v in views.items()
            ]
        )
    saved = layout(db, viewer, slug, revision, views)
    return dict(**saved, **render(db, viewer, saved["definition"], now, page))


def layout(db, viewer, slug, revision, views):
    valid_id(slug)
    require(slug in views, "Dashboard unavailable.")
    entry = views[slug]
    saved = get(db, viewer, slug, (entry["pin"] or entry["head"]) if revision is None else revision)
    return dict(id=slug, **entry, **saved)


def scope_keys(db, saved: dict, limit: int) -> list[str]:
    """Expand the full saved selection in the caller's snapshot, independent of pagination."""
    scope = saved["definition"]["scope"]
    if "issues" in scope:
        keys = scope["issues"]
    else:
        projects = scope["projects"]
        rows = db.execute(
            """SELECT feature, project FROM summaries
            WHERE project IN (SELECT value FROM json_each(?)) LIMIT ?""",
            (json.dumps(projects), limit + 1),
        ).fetchall()
        require(
            len(rows) <= limit,
            f"More than {limit} issues. Narrow the dashboard scope.",
        )
        require(
            {row[1] for row in rows} == set(projects),
            "Resolve unmatched projects before checking this dashboard.",
        )
        keys = sorted(row[0] for row in rows)
    return keys


def remaining(store, viewer, slug, revision, now):
    """Resolve the chosen layout and current task histories in the caller's read transaction."""
    db = store.db
    saved = layout(db, viewer, slug, revision, index(db, viewer))
    keys = scope_keys(db, saved, rollup.LIMIT)
    result = rollup.watch(store, keys, now)
    result["dashboard"] = dict(id=slug, revision=saved["revision"], captured=now)
    return result


def display(report):
    if "views" in report:
        for row in report["views"]:
            print(row["id"], row["title"], "· latest", row["head"], "· pinned", row["pin"] or "—")
        return
    print(
        report["definition"]["title"],
        "· v",
        report["revision"],
        "· latest",
        report["head"],
        "· pinned",
        report["pin"] or "—",
    )
    if report["unmatched"]:
        print("Partial scope · unmatched selectors", report["unmatched"])
    for widget in report["widgets"]:
        kind, v = widget["type"], widget["value"]
        if kind == "progress":
            rate = f"{100 * v['done'] // v['total']}%" if v["total"] else "No tasks"
            print(
                rate,
                "·",
                v["done"],
                "of",
                v["total"],
                "tasks ·",
                rollup.delivery_text(v),
                "·",
                v["unplanned"],
                "without tasks",
            )
        elif kind == "states":
            print("Status ·", json.dumps(v))
        elif kind == "requests":
            print("Needs you ·", v["total"], "· showing", len(v["items"]))
            for r in v["items"]:
                print(r["key"], "#" + str(r["task"]), r["title"])
        else:
            print("Issues · page", v["page"], "· more" if v["more"] else "")
            for r in v["items"]:
                print(
                    r["key"], r["title"], r["status"], f"{r['done']}/{r['total']}", *r["roadmap"].values()
                )


def portable(doc):
    return {k: doc[k] for k in ("version", "widgets", "order")}


def template(doc):
    return yaml.safe_dump(portable(doc))


def command(store, opts, as_json):
    db, viewer, slug = store.db, opts["user"], opts["view_id"]
    now = store.clock()
    revision = opts["revision"]
    require(
        all(opts[k] is None or bool(opts[k]) for k in ("save", "validate", "restore", "pin")),
        "Supply a file or positive revision.",
    )
    if opts["save"] or opts["validate"]:
        with Path(opts["save"] or opts["validate"]).expanduser().open("rb") as stream:
            try:
                doc = parse(stream.read(16385).decode())
            except UnicodeError as exc:
                raise Error("Expected UTF-8 dashboard YAML.") from exc
        if opts["validate"]:
            print(json.dumps(dict(valid=True)) if as_json else "Valid dashboard")
            return
        if set(doc) == FIELDS:
            doc.update(
                title=opts["title"],
                scope={"projects": opts["project"]} if opts["project"] else {"issues": opts["issue"]},
            )
        else:
            require(
                not (opts["project"] or opts["issue"] or opts["title"]), "Bind only a portable template."
            )
    require(
        slug or not (writing(opts) or opts["diff"] or opts["share"] or revision is not None),
        "Choose a dashboard.",
    )
    if writing(opts):
        require(opts["page"] == 1, "Choose a page when reading only.")
        require(revision is None, "Use --base for edits.")
        op = next(k for k in MUTATIONS if opts[k])
        change(
            db,
            viewer,
            now,
            dict(
                id=slug,
                op=op,
                base=opts["base"],
                revision=opts[op],
                definition=doc if op == "save" else None,
            ),
        )
        if op in ("save", "restore"):
            revision = opts["base"] + 1
    db.execute("BEGIN")
    if opts["diff"]:
        require(slug in index(db, viewer), "Dashboard unavailable.")
        a, b = [get(db, viewer, slug, n)["definition"] for n in opts["diff"]]
        print(json.dumps({k: [a[k], b[k]] for k in a if a[k] != b[k]}, ensure_ascii=False))
        return
    report = read(db, viewer, now, slug, revision, opts["page"])
    if opts["share"]:
        doc = report["definition"]
        layout = portable(doc)
        print(json.dumps(layout) if as_json else yaml.safe_dump(layout), end="\n")
    elif as_json:
        print(json.dumps(report))
    else:
        display(report)
