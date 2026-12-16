"""Operator-scoped progress notes for trusted local processes, never a remote login."""

import json
import re
import sys
from dataclasses import dataclass

from . import privacy, sharing, subscriptions, withdrawals
from .tracker import require

SCHEMA = "dailies.writer.v1"
PREFIX = "writer.v1:"
MAX_NOTES = 120


def register(sub, clean):
    parser = sub.add_parser("writer", help="Permit a trusted local tool to post progress to one issue")
    commands = parser.add_subparsers(dest="operation", required=True)
    listing = commands.add_parser("list", help="Inspect 50 writers in name order")
    listing.add_argument("--after", type=clean, help="continue after this writer")
    listing.add_argument("--json", action="store_true")
    for op, label in (
        ("create", "Allow one local writer for 1–1440 minutes"),
        ("status", "Read scope, revision and remaining allowance"),
        ("note", "Read one plain progress note from standard input"),
        ("revoke", "Permanently stop a writer"),
    ):
        p = commands.add_parser(op, help=label, description=label)
        p.add_argument("name", type=clean)
        if op in ("create", "note"):
            p.add_argument("--project", required=True, type=clean)
            p.add_argument("--feature", required=True, type=clean)
        if op == "create":
            p.add_argument("--minutes", required=True, type=int)
        if op == "note":
            p.add_argument("--request", required=True, type=clean, help="unique retry ID for this writer")
            p.add_argument("--revision", required=True, type=int, help="issue revision from writer status")
            p.add_argument("--check-in", action="store_true", help="keep the current work order")
        p.add_argument("--json", action="store_true")


def identifier(value: str) -> None:
    require(
        re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", value), "Use 1–64 letters, digits, underscores or hyphens."
    )


def load(db, name: str) -> dict | None:
    row = db.execute("SELECT value FROM metadata WHERE key=?", (PREFIX + name,)).fetchone()
    return json.loads(row[0]) if row else None


def save(db, item: dict) -> None:
    db.execute("INSERT OR REPLACE INTO metadata VALUES(?,?)", (PREFIX + item["name"], json.dumps(item)))


def revision(db, project: str, feature: str) -> int | None:
    """Read both ends of the indexed event history, independent of cached summaries."""
    row = db.execute(
        """
        SELECT (SELECT seq FROM events WHERE feature=? ORDER BY seq DESC LIMIT 1)
        FROM (SELECT event FROM events WHERE feature=? ORDER BY seq LIMIT 1)
        WHERE json_valid(event) AND json_extract(event,'$.kind')='plan'
          AND json_extract(event,'$.key')=? AND json_extract(event,'$.project')=?
        """,
        (feature, feature, feature, project),
    ).fetchone()
    return row[0] if row else None


def manage(store, operator: str, operation: str, name: str, **opts) -> dict:
    db = store.db
    with db:
        db.execute("BEGIN" if operation == "status" else "BEGIN IMMEDIATE")
        now = store.clock()
        restore = subscriptions.restore_id(db)
        item = load(db, name)
        if operation == "create":
            sharing.permit(store)
            require(not item, "Writer name already used.")
            require(1 <= opts["minutes"] <= 1440, "Choose a lifetime of 1–1440 minutes.")
            require(
                max(len(opts["project"]), len(opts["feature"])) <= 128, "Use labels up to 128 characters."
            )
            require(
                revision(db, opts["project"], opts["feature"]) is not None,
                "Choose an existing issue in this project.",
            )
            item = dict(
                name=name,
                project=opts["project"],
                feature=opts["feature"],
                created=now,
                created_by=operator,
                expires=now + opts["minutes"] * 60,
                restore=restore,
                revoked=None,
                count=0,
                last=None,
            )
            save(db, item)
        require(item, "Unknown writer.")
        if operation == "revoke" and item["revoked"] is None:
            item.update(revoked=now, revoked_by=operator)
            save(db, item)
        return summary(db, item, now, restore)


def summary(db, item: dict, now: float, restore: str | None) -> dict:
    state = subscriptions.state(item, now, restore)
    current = revision(db, item["project"], item["feature"])
    if state == "active" and current is None:
        state = "unavailable"
    if state == "active" and item["count"] >= MAX_NOTES:
        state = "exhausted"
    return dict(
        schema=SCHEMA,
        status=state,
        revision=current,
        paused=bool(sharing.state(db)[0]),
        remaining=MAX_NOTES - item["count"],
        **{k: v for k, v in item.items() if k != "restore"},
    )


@dataclass(frozen=True)
class Request:
    name: str
    project: str
    feature: str
    request: str
    revision: int

    @property
    def key(self) -> str:
        return f"writer-receipt.v1:{self.name}:{self.request}"

    def authorize(self, store, now: float, data: dict) -> dict | None:
        """Inside Store.write's transaction. Reserve capacity only for new notes."""
        sharing.permit(store)
        db = store.db
        item = load(db, self.name)
        require(
            item and (item["project"], item["feature"]) == (self.project, self.feature),
            "Writer scope mismatch.",
        )
        require(
            subscriptions.state(item, now, subscriptions.restore_id(db)) == "active",
            "Writer inactive. Check writer status.",
        )
        latest = revision(db, self.project, self.feature)
        require(latest is not None, "Writer target unavailable.")
        row = db.execute("SELECT value FROM metadata WHERE key=?", (self.key,)).fetchone()
        if row:
            receipt = json.loads(row[0])
            # Compare the original event rather than retaining note text or a digest after withdrawal.
            event = db.execute(
                "SELECT event FROM events WHERE seq=? AND feature=?", (receipt["revision"], self.feature)
            ).fetchone()
            original = json.loads(event[0]) if event else {}
            require(
                original
                and not original.get("withdrawn")
                and receipt["previous"] == self.revision
                and original["detail"] == data["detail"]
                and bool(original.get("check_in")) == data["check_in"]
                and withdrawals.identity(
                    withdrawals.source(db), receipt["revision"], self.feature, original
                )
                == receipt["note"],
                "Request ID already used or note withdrawn.",
            )
            return receipt
        require(latest == self.revision, "Issue changed. Check writer status.")
        require(item["count"] < MAX_NOTES, "Writer allowance exhausted.")
        require(
            item["last"] is None or now - item["last"] >= 5, "Wait at least five seconds between new notes."
        )
        item.update(count=item["count"] + 1, last=now)
        save(db, item)
        return None

    def record(self, db, seq: int, uid: str, at: float) -> dict:
        receipt = dict(
            schema=SCHEMA,
            name=self.name,
            project=self.project,
            feature=self.feature,
            request=self.request,
            previous=self.revision,
            revision=seq,
            note=uid,
            at=at,
        )
        db.execute("INSERT INTO metadata VALUES(?,?)", (self.key, json.dumps(receipt)))
        return receipt


def command(store, operator: str, as_json: bool, operation: str, name: str = "", **opts) -> None:
    require(not store.binding, "Use writers outside a bound assistant session.")
    if operation == "list":
        with store.db as db:
            db.execute("BEGIN")
            rows = db.execute(
                "SELECT value FROM metadata WHERE key>? AND key<? ORDER BY key LIMIT 51",
                (PREFIX + (opts["after"] or ""), "writer.v1;"),
            ).fetchall()
            now, restore = store.clock(), subscriptions.restore_id(db)
            items = [summary(db, json.loads(row[0]), now, restore) for row in rows[:50]]
        if as_json:
            print(json.dumps(dict(schema=SCHEMA, items=items, more=len(rows) > 50)))
        else:
            print(len(items), "writers")
            for item in items:
                print(item["name"], "·", item["status"], "·", item["project"], "·", item["feature"])
            if len(rows) > 50:
                print("Continue with --after", items[-1]["name"])
        return
    identifier(name)
    require(operator.isprintable() and len(operator) <= 128, "Use a short operator label.")
    privacy.screen((operator, name, opts), "writer")
    if operation == "note":
        identifier(opts["request"])
        detail = sys.stdin.read(2002).removesuffix("\n")
        require(
            0 < len(detail) <= 2000 and detail.strip() and detail.isprintable(),
            "Supply one plain line of up to 2,000 characters.",
        )
        check_in = opts.pop("check_in")
        request = Request(name=name, **opts)
        store.origin = "Local writer"
        result = store.write(
            request.feature,
            "note",
            "writer/" + name,
            writer_request=request,
            detail=detail,
            check_in=check_in,
        )[0]
    else:
        result = manage(store, operator, operation, name, **opts)
    if as_json:
        print(json.dumps(result))
    elif operation == "note":
        print("Note receipt", result["note"], "· revision", result["revision"])
    else:
        print(
            name,
            "·",
            result["status"],
            "·",
            result["project"],
            "·",
            result["feature"],
            "· revision",
            result["revision"],
        )
        print(
            result["remaining"],
            "notes remaining ·",
            "Publication paused" if result["paused"] else "Publication enabled",
        )
