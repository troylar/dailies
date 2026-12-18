"""Operator-scoped progress notes for trusted local processes, never a remote login."""

import json
import re
import sys
from dataclasses import dataclass

from . import privacy, sharing, subscriptions, withdrawals
from .display import clock
from .subscriptions import revision
from .tracker import Error, require

SCHEMA = "dailies.writer.v1"
PREFIX = "writer.v1:"
MAX_NOTES = 120
LABELLED = "writer.audience.v1:"
DIRECTORY = "dailies.writer-audiences.v1"
# Older CLIs reject colons in writer names before they can post a normal note.
ROUTINE = "check-in:"


def register(sub, clean):
    parser = sub.add_parser("writer", help="Permit a trusted local tool to post progress to one issue")
    commands = parser.add_subparsers(dest="operation", required=True)
    directory = commands.add_parser("audiences", help="Find writer groups, including past grants")
    directory.add_argument("--after", type=clean, help="continue after the last audience label")
    directory.add_argument("--json", action="store_true")
    listing = commands.add_parser("list", help="Inspect 50 writers in name order")
    listing.add_argument("--after", type=clean, help="continue after this writer")
    listing.add_argument("--json", action="store_true")
    audit = commands.add_parser("receipts", help="Check local notes without resending their text")
    audit.add_argument("name", type=clean)
    select = audit.add_mutually_exclusive_group()
    select.add_argument("--request", type=clean, help="look up one request ID")
    select.add_argument("--after", type=int, help="continue after a recorded revision")
    audit.add_argument("--json", action="store_true")
    for op, label in (
        ("create", "Allow one local writer for 1–1440 minutes"),
        ("status", "Read scope, revision and remaining allowance"),
        ("note", "Read one plain progress note from standard input"),
        ("revoke", "Permanently stop a writer"),
    ):
        p = commands.add_parser(op, help=label, description=label)
        p.add_argument("name", type=clean, help="use check-in:NAME for a check-in-only writer")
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
    for command in commands.choices.values():
        if command is directory:
            continue
        command.add_argument(
            "--audience",
            action="append",
            dest="audiences",
            help="one local writer group, independent of unlabelled grants",
        )


def identifier(value: str) -> None:
    require(
        re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", value), "Use 1–64 letters, digits, underscores or hyphens."
    )


def grants(audience: str | None) -> str:
    return f"{LABELLED}{audience}:" if audience else PREFIX


def scope(audience: str | None) -> dict:
    return {"audience": audience} if audience else {}


def actor(name: str, audience: str | None) -> str:
    return f"writer/{audience}/{name}" if audience else f"writer/{name}"


def decode(raw: str, name: str, audience: str | None) -> dict:
    try:
        item = json.loads(raw)
    except (json.JSONDecodeError, RecursionError, TypeError):
        raise Error(INVALID) from None
    require(
        isinstance(item, dict) and item.get("name") == name and item.get("audience") == audience, INVALID
    )
    return item


def load(db, name: str, audience: str | None = None) -> dict | None:
    row = db.execute("SELECT value FROM metadata WHERE key=?", (grants(audience) + name,)).fetchone()
    return decode(row[0], name, audience) if row else None


def save(db, item: dict) -> None:
    db.execute(
        "INSERT OR REPLACE INTO metadata VALUES(?,?)",
        (grants(item.get("audience")) + item["name"], json.dumps(item)),
    )


def manage(store, operator: str, operation: str, name: str, audience=None, **opts) -> dict:
    db = store.db
    with db:
        db.execute("BEGIN" if operation == "status" else "BEGIN IMMEDIATE")
        now = store.clock()
        restore = subscriptions.restore_id(db)
        item = load(db, name, audience)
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
                **scope(audience),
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
        check_in_only=item["name"].startswith(ROUTINE),
        remaining=MAX_NOTES - item["count"],
        **{k: v for k, v in item.items() if k != "restore"},
    )


RECEIPTS = "dailies.writer-receipts.v1"
INVALID = "Writer receipts do not match local history. Stop and review the workspace."
PAGE = 25


def receipt_prefix(name: str, audience: str | None = None) -> str:
    """Keep check-in:daily outside writer check-in's receipt range. Names exclude dots."""
    prefix = f"writer-receipt.audience.v1:{audience}:" if audience else "writer-receipt.v1:"
    return f"{prefix}{name.replace(':', '.')}:"


def history_keys(db, item: dict) -> list:
    """One indexed range for a writer. A grant never accepts more than 120 notes."""
    prefix = receipt_prefix(item["name"], item.get("audience"))
    rows = db.execute(
        "SELECT key FROM metadata WHERE key>? AND key<? LIMIT ?", (prefix, prefix[:-1] + ";", MAX_NOTES + 1)
    ).fetchall()
    require(len(rows) == item["count"] and len(rows) <= MAX_NOTES, INVALID)
    return [key[len(prefix) :] for (key,) in rows]


def verified(db, item: dict, request: str) -> tuple[dict, dict]:
    """Verify the stored receipt and its original note without returning arbitrary metadata."""
    identifier(request)
    key = receipt_prefix(item["name"], item.get("audience")) + request
    try:
        receipt = json.loads(db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()[0])
        seq = receipt["revision"]
        require(type(seq) is int and 0 < seq < 2**63, INVALID)
        row = db.execute(
            "SELECT event FROM events WHERE seq=? AND feature=?", (seq, item["feature"])
        ).fetchone()
        require(row, INVALID)
        event = json.loads(row[0])
        require(
            event["kind"] == "note"
            and event["actor"] == actor(item["name"], item.get("audience"))
            and (not item["name"].startswith(ROUTINE) or event.get("check_in") is True)
            and type(event["at"]) in (float, int)
            and item["created"] <= event["at"] < item["expires"],
            INVALID,
        )
        previous = db.execute(
            "SELECT max(seq) FROM events WHERE feature=? AND seq<?", (item["feature"], seq)
        ).fetchone()[0]
        expected = dict(
            schema=SCHEMA,
            name=item["name"],
            project=item["project"],
            feature=item["feature"],
            request=request,
            **scope(item.get("audience")),
            previous=previous,
            revision=seq,
            note=withdrawals.identity(withdrawals.source(db), seq, item["feature"], event),
            at=event["at"],
        )
        require(previous is not None and type(receipt["previous"]) is int and receipt == expected, INVALID)
        return expected, event
    except (KeyError, TypeError, json.JSONDecodeError, RecursionError):
        raise Error(INVALID) from None


def checked_history(db, item: dict) -> dict[str, tuple[dict, dict]]:
    """Use the same bounded evidence for inspection, retries and new writes."""
    history = {rid: verified(db, item, rid) for rid in history_keys(db, item)}
    require(len({receipt["revision"] for receipt, _ in history.values()}) == len(history), INVALID)
    return history


def receipts(store, name: str, request: str | None, after: int | None, audience=None) -> dict:
    """Read one consistent local snapshot. Inspection never renews a grant."""
    if request is not None:
        identifier(request)
    require(after is None or after >= 0, "Use a non-negative revision.")
    with store.db as db:
        db.execute("BEGIN")
        item = load(db, name, audience)
        require(item, "Unknown writer.")
        require(
            item["name"] == name and revision(db, item["project"], item["feature"]) is not None, INVALID
        )
        status = summary(db, item, store.clock(), subscriptions.restore_id(db))
        entries = []
        for record, event in checked_history(db, item).values():
            entries.append(dict(record, state="withdrawn" if event.get("withdrawn") else "recorded"))
        entries.sort(key=lambda r: r["revision"])
        matches = [
            r
            for r in entries
            if (request is None or r["request"] == request) and r["revision"] > (after or 0)
        ]
        return dict(
            schema=RECEIPTS,
            **scope(audience),
            name=name,
            feature=item["feature"],
            project=item["project"],
            status=status["status"],
            paused=status["paused"],
            items=matches[:PAGE],
            next_after=matches[PAGE - 1]["revision"] if len(matches) > PAGE else None,
        )


def display_receipts(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
        return
    if "audience" in result:
        print("Audience", result["audience"])
    print(result["name"], "·", result["status"], "·", result["project"], "·", result["feature"])
    if not result["items"]:
        print("No matching receipt in this local history.")
    for row in result["items"]:
        print(row["request"], "·", row["state"], "· revision", row["revision"])
        print("  ", clock(row["at"], "%Y-%m-%d %H:%M:%S"), "· Note", row["note"])
    if result["next_after"] is not None:
        print("Continue with --after", result["next_after"])


@dataclass(frozen=True)
class Request:
    name: str
    project: str
    feature: str
    request: str
    revision: int
    audience: str | None = None

    @property
    def key(self) -> str:
        return receipt_prefix(self.name, self.audience) + self.request

    def authorize(self, store, now: float, data: dict) -> dict | None:
        """Inside Store.write's transaction. Reserve capacity only for new notes."""
        sharing.permit(store)
        db = store.db
        item = load(db, self.name, self.audience)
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
        require(item["name"] == self.name, INVALID)
        if self.name.startswith(ROUTINE):
            # Normalize inside the transaction before comparing retries or saving the event.
            data["check_in"] = True
        history = checked_history(db, item)
        if self.request in history:
            receipt, original = history[self.request]
            require(
                not original.get("withdrawn")
                and receipt["previous"] == self.revision
                and original.get("detail") == data["detail"]
                and bool(original.get("check_in")) == data["check_in"],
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
            **scope(self.audience),
            previous=self.revision,
            revision=seq,
            note=uid,
            at=at,
        )
        db.execute("INSERT INTO metadata VALUES(?,?)", (self.key, json.dumps(receipt)))
        return receipt


def command(store, operator: str, as_json: bool, operation: str, name: str = "", **opts) -> None:
    require(not store.binding, "Use writers outside a bound assistant session.")
    if operation == "audiences":
        with store.db as db:
            db.execute("BEGIN")
            result = subscriptions.directory(db, opts["after"], prefix=LABELLED, schema=DIRECTORY)
        if as_json:
            print(json.dumps(result))
        else:
            print("Writer audiences · includes past grants", *result["items"], sep="\n")
            if result["next_after"]:
                print("Continue with --after", result["next_after"])
            print("For unlabelled grants, run dailies writer list.")
        return
    labels = opts.pop("audiences", None)
    if labels is not None:
        subscriptions.namespace(labels, labelled_prefix=LABELLED)
    audience = labels[0] if labels else None
    prefix = grants(audience)
    if operation == "list":
        with store.db as db:
            db.execute("BEGIN")
            rows = db.execute(
                "SELECT key,value FROM metadata WHERE key>? AND key<? ORDER BY key LIMIT 51",
                (prefix + (opts["after"] or ""), subscriptions.past_prefix(prefix)),
            ).fetchall()
            now, restore = store.clock(), subscriptions.restore_id(db)
            items = [
                summary(db, decode(raw, key[len(prefix) :], audience), now, restore)
                for key, raw in rows[:50]
            ]
        if as_json:
            print(json.dumps(dict(schema=SCHEMA, items=items, more=len(rows) > 50, **scope(audience))))
        else:
            print(len(items), "writers", *(["· Audience", audience] if audience else []))
            for item in items:
                print(
                    item["name"],
                    "·",
                    item["status"],
                    "·",
                    item["project"],
                    "·",
                    item["feature"],
                    "· Check-ins only" if item["check_in_only"] else "· Progress notes",
                )
            if len(rows) > 50:
                print("Continue with --after", items[-1]["name"])
        return
    identifier(name.removeprefix(ROUTINE))
    require(operator.isprintable() and len(operator) <= 128, "Use a short operator label.")
    privacy.screen((operator, name, opts), "writer")
    if operation == "receipts":
        return display_receipts(receipts(store, name, audience=audience, **opts), as_json)
    if operation == "note":
        identifier(opts["request"])
        detail = sys.stdin.read(2002).removesuffix("\n")
        require(
            0 < len(detail) <= 2000 and detail.strip() and detail.isprintable(),
            "Supply one plain line of up to 2,000 characters.",
        )
        check_in = opts.pop("check_in")
        request = Request(name=name, audience=audience, **opts)
        store.origin = "Local writer"
        result = store.write(
            request.feature,
            "note",
            actor(name, audience),
            writer_request=request,
            detail=detail,
            check_in=check_in,
        )[0]
    else:
        result = manage(store, operator, operation, name, audience=audience, **opts)
    if audience and not as_json:
        print("Audience", audience)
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
            "Check-ins only ·" if result["check_in_only"] else "Progress notes ·",
            result["remaining"],
            "notes remaining ·",
            "Publication paused" if result["paused"] else "Publication enabled",
        )
