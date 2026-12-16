"""Local pull subscriptions for trusted readers. A name is not authentication."""

import hashlib
import json
import re
import uuid

from . import hooks, privacy, rollup, sharing
from .display import clock
from .tracker import require

PREFIX = "subscription.v1:"
SCHEMA = "dailies.subscription.v1"
COUNTS = "dailies.subscription-counts.v1"
ROLLUP = "dailies.subscription-rollup.v1"
INSPECT = ("list", "status", "counts", "rollup")
PAGE = 250


def register(sub, clean):
    parser = sub.add_parser("subscription", help="Manage local pull subscriptions for project changes")
    ops = parser.add_subparsers(dest="operation", required=True)
    for op, label in (
        ("create", "Start a new metadata subscription after the current event"),
        ("list", "Inspect up to 50 local subscriptions"),
        ("status", "Inspect scope and last acknowledgment"),
        ("counts", "Read current task counts for one approved issue without advancing the page"),
        ("rollup", "Combine task counts across approved subscriptions in one snapshot"),
        ("read", "Read the next page or repeat the pending page"),
        ("ack", "Acknowledge a page after processing it"),
        ("revoke", "Permanently close this subscription"),
    ):
        p = ops.add_parser(op, help=label, description=label)
        if op == "rollup":
            p.add_argument("names", nargs="+", type=clean, help="1–25 subscriptions with count permission")
        elif op == "list":
            p.add_argument("--after", type=clean, help="continue after this name")
        else:
            p.add_argument("name", type=clean)
        if op == "create":
            p.add_argument("--project", required=True, type=clean)
            p.add_argument("--kind", required=True, action="append", type=clean)
            p.add_argument("--feature", type=clean)
            p.add_argument(
                "--counts",
                action="store_true",
                help="also allow current task counts for this existing issue",
            )
            p.add_argument("--minutes", type=int, required=True, help="valid for 1–1440 minutes")
        if op == "ack":
            p.add_argument("receipt", type=clean)
        p.add_argument(
            "--audience",
            action="append",
            dest="audiences",
            metavar="LABEL",
            help="select one local subscription group, for example ops-team",
        )
        p.add_argument("--json", action="store_true")


def namespace(audiences) -> str:
    """Keep labelled grants outside the range understood by older clients."""
    if audiences is None:
        return PREFIX
    require(
        len(audiences) == 1 and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", audiences[0]),
        "Choose one audience of 1–64 lowercase letters, digits, underscores or hyphens. Start with a letter or digit.",
    )
    privacy.screen(audiences[0], "subscription audience")
    return f"subscription.audience.v1:{audiences[0]}:"


def restore_id(db) -> str | None:
    if sharing.available(db):
        row = db.execute(
            "SELECT id FROM sharing_pauses WHERE reason='restore' ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        if row:
            return row[0]
    return None


def state(item: dict, now: float, restore: str | None) -> str:
    if item["revoked"] is not None:
        return "revoked"
    if item["restore"] != restore:
        return "restored"
    if not item["created"] <= now < item["expires"]:
        return "expired"
    return "active"


def summary(item: dict, now: float, restore: str | None) -> dict:
    public = {
        key: item[key]
        for key in (
            "name",
            "project",
            "feature",
            "kinds",
            "created",
            "created_by",
            "expires",
            "revoked",
            "revoked_by",
            "scanned_through",
            "acknowledged",
        )
    }
    if item.get("counts") is True:
        public["counts"] = True
    return dict(public, status=state(item, now, restore), pending=item["pending"] is not None)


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


def task_counts(db, project: str, feature: str) -> dict:
    """Check the source project and revision before using the indexed projection."""
    unavailable = "Counts unavailable. Check the project, issue and summary."
    current = revision(db, project, feature)
    row = db.execute(
        """SELECT json_extract(body, '$.done', '$.total')
           FROM summaries WHERE feature=? AND project=? AND revision=?
           AND json_valid(body) AND json_extract(body, '$.key')=?
           AND json_extract(body, '$.project')=?""",
        (feature, project, current, feature, project),
    ).fetchone()
    require(row, unavailable)
    done, total = json.loads(row[0])
    require(type(done) is int and type(total) is int and 0 <= done <= total, unavailable)
    return dict(schema=COUNTS, done=done, total=total, delivery="unknown")


def approved_counts(store, names, now, restore, prefix) -> list[dict]:
    """Check each grant in the same read transaction, even for overlapping scopes."""
    require(0 < len(names) <= rollup.LIMIT, f"Choose 1–{rollup.LIMIT} subscriptions.")
    sharing.permit(store)
    grants = []
    issues = {}
    for name in names:
        row = store.db.execute("SELECT value FROM metadata WHERE key=?", (prefix + name,)).fetchone()
        require(row, "Unknown subscription. Check subscription list.")
        item = json.loads(row[0])
        require(
            item.get("counts") is True
            and item["name"] == name
            and item["feature"]
            and state(item, now, restore) == "active",
            "Current counts are unavailable for this subscription.",
        )
        grants.append(item)
        scope = item["project"], item["feature"]
        if scope not in issues:
            issues[scope] = task_counts(store.db, *scope)
    end = store.clock()
    require(
        all(state(grant, end, restore) == "active" for grant in grants), "Subscription expired during scan."
    )
    return list(issues.values())


def combined(rows: list[dict]) -> dict:
    done = sum(row["done"] for row in rows)
    total = sum(row["total"] for row in rows)
    return dict(
        schema=ROLLUP,
        issues=len(rows),
        without_tasks=sum(row["total"] == 0 for row in rows),
        done=done,
        total=total,
        left=total - done,
        delivery="unknown",
    )


def page(store, item: dict, operation: str, receipt: str | None) -> dict:
    """Pin the scan length, including filtered rows. Never cache event bodies."""
    if operation == "ack" and receipt and receipt == item["last"]:
        return {}
    pending = item["pending"]
    require(
        operation == "read" or (pending and pending["receipt"] == receipt), "Unknown or stale page receipt."
    )
    batch = store.event_batch(item["scanned_through"], pending["count"] if pending else PAGE)
    changes = [
        hooks.change(e)
        for e in batch
        if e["project"] == item["project"]
        and (item["feature"] is None or e["feature"] == item["feature"])
        and e["kind"] in item["kinds"]
    ]
    through = batch[-1]["seq"] if batch else item["scanned_through"]
    digest = hashlib.sha256(
        json.dumps([through, changes], sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    if pending:
        require(
            pending["digest"] == digest,
            "Pending page changed. Review the history before replacing the subscription.",
        )
    if operation == "ack":
        item.update(scanned_through=through, last=receipt, pending=None, acknowledged=store.clock())
        return {}
    if batch and not pending:
        pending = item["pending"] = dict(receipt=uuid.uuid4().hex, count=len(batch), digest=digest)
    return dict(changes=changes, through=through, receipt=pending["receipt"] if pending else None)


def apply(
    store,
    actor: str,
    operation: str,
    *,
    name=None,
    names=(),
    after=None,
    project=None,
    feature=None,
    kind=None,
    minutes=None,
    receipt=None,
    counts=False,
    audiences=None,
) -> dict:
    require(not store.workspace, "Subscriptions are unavailable for protected workspaces.")
    db = store.db
    prefix = namespace(audiences)
    inspecting = operation in INSPECT
    with db:
        db.execute("BEGIN" if inspecting else "BEGIN IMMEDIATE")
        now = store.clock()
        restore = restore_id(db)
        if operation == "counts":
            return approved_counts(store, [name], now, restore, prefix)[0]
        if operation == "rollup":
            return combined(approved_counts(store, names, now, restore, prefix))
        paused = bool(sharing.state(db)[0])
        if operation == "list":
            rows = db.execute(
                "SELECT value FROM metadata WHERE key>? AND key<? ORDER BY key LIMIT 51",
                (prefix + (after or ""), prefix[:-1] + ";"),
            ).fetchall()
            items = [summary(json.loads(row[0]), now, restore) for row in rows[:50]]
            result = dict(schema=SCHEMA, items=items, more=len(rows) > 50, publication_paused=paused)
            privacy.screen(result, "subscriptions")
            return result
        if operation in ("create", "revoke"):
            require(not store.binding, "Manage subscriptions outside an assistant session.")
            require(actor.isprintable() and len(actor) <= 128, "Use a short operator label.")
            privacy.screen(actor, "subscription operator")
        key = prefix + name
        row = db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        extra = {}
        if operation == "create":
            sharing.permit(store)
            require(not row, "Subscription name already used. Check subscription status.")
            require(1 <= minutes <= 1440, "Choose a lifetime of 1–1440 minutes.")
            require(
                len(kind) <= 32 and all(len(v) <= 128 for v in (name, project, feature or "", *kind)),
                "Use at most 32 kinds and labels up to 128 characters.",
            )
            if counts:
                require(feature, "Choose one existing --feature for --counts.")
                task_counts(db, project, feature)
            item = dict(
                name=name,
                project=project,
                feature=feature,
                kinds=sorted(set(kind)),
                created=now,
                created_by=actor,
                expires=now + minutes * 60,
                restore=restore,
                revoked=None,
                revoked_by=None,
                scanned_through=store.latest_sequence(),
                pending=None,
                last=None,
                acknowledged=None,
            )
            if counts:
                item["counts"] = True
        else:
            require(row, "Unknown subscription. Check subscription list.")
            item = json.loads(row[0])
            if operation == "revoke":
                require(item["revoked"] is None, "Subscription already revoked.")
                item.update(revoked=now, revoked_by=actor, pending=None)
            elif operation != "status":
                sharing.permit(store)
                require(
                    state(item, now, restore) == "active",
                    "Subscription unavailable. Check expiry, revocation and restore status.",
                )
                extra = page(store, item, operation, receipt)
                require(
                    state(item, store.clock(), restore) == "active", "Subscription expired during scan."
                )
        result = dict(schema=SCHEMA, publication_paused=paused, **summary(item, now, restore), **extra)
        if operation in ("read", "ack"):
            del result["created_by"], result["revoked_by"]
        privacy.screen(result, "subscription")
        encoded = json.dumps(item)
        if not inspecting and (not row or row[0] != encoded):
            db.execute("INSERT OR REPLACE INTO metadata VALUES(?,?)", (key, encoded))
        return result


def command(store, actor: str, as_json: bool, **opts) -> None:
    result = apply(store, actor, **opts)
    if as_json:
        print(json.dumps(result, allow_nan=False))
        return
    if result["schema"] in (ROLLUP, COUNTS):
        if result["schema"] == ROLLUP:
            print(f"Issues: {result['issues']} · Without tasks: {result['without_tasks']}")
        if not result["total"]:
            print("No tasks · Delivery unknown")
        else:
            left = f" · {result['left']} left" if "left" in result else ""
            print(f"{result['done']} of {result['total']} tasks done{left} · Delivery unknown")
        return
    if result["publication_paused"]:
        print("Publication paused · reads and acknowledgments unavailable")
    for item in result.get("items", [result]):
        print(
            item["name"],
            "·",
            item["status"],
            "·",
            item["project"],
            "·",
            item["feature"] or "all issues",
            "·",
            ", ".join(item["kinds"]),
        )
        if item.get("counts"):
            print("  Current task counts allowed")
        print(
            "  Cursor through",
            item["scanned_through"],
            "· expires",
            clock(item["expires"], "%Y-%m-%d %H:%M:%S"),
        )
    if "items" in result:
        if not result["items"]:
            print("No subscriptions on this page.")
        if result["more"]:
            print("Continue after", result["items"][-1]["name"])
    if "changes" in result:
        for e in result["changes"]:
            print(e["seq"], e["feature"], e["kind"], clock(e["at"], "%Y-%m-%d %H:%M:%S"))
        if result["receipt"]:
            print(
                "After processing, acknowledge through",
                result["through"],
                "with receipt",
                result["receipt"],
            )
        else:
            print("Caught up.")
