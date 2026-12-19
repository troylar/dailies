"""Local pull subscriptions for trusted readers. A name is not authentication."""

import hashlib
import json
import re
import uuid

from . import hooks, privacy, rollup, sharing
from .display import clock
from .tracker import Error, require

PREFIX = "subscription.v1:"
SCHEMA = "dailies.subscription.v1"
COUNTS = "dailies.subscription-counts.v1"
ROLLUP = "dailies.subscription-rollup.v1"
BREAKDOWN = "dailies.subscription-breakdown.v1"
AUDIENCE_PREFIX = "subscription.audience.v1:"
DIRECTORY = "dailies.subscription-audiences.v1"
REVOCATIONS = "dailies.subscription-revocations.v1"
GROUP_LIMIT = 50
INSPECT = ("audiences", "list", "status", "counts", "rollup", "breakdown")
PAGE = 250


def register(sub, clean):
    parser = sub.add_parser("subscription", help="Manage local pull subscriptions for project changes")
    ops = parser.add_subparsers(dest="operation", required=True)
    directory = ops.add_parser("audiences", help="Find labelled groups, including past grants")
    directory.add_argument("--after", help="continue after the last audience label")
    directory.add_argument("--json", action="store_true")
    for op, label in (
        ("create", "Start a new metadata subscription after the current event"),
        ("list", "Inspect up to 50 local subscriptions"),
        ("status", "Inspect scope and last acknowledgment"),
        ("counts", "Read current task counts for one approved issue without advancing the page"),
        ("rollup", "Combine task counts across approved subscriptions in one snapshot"),
        ("breakdown", "Show task counts per issue by input position, counting each issue once"),
        ("read", "Read the next page or repeat the pending page"),
        ("ack", "Acknowledge a page after processing it"),
        ("revoke-many", "Permanently stop selected subscriptions in one labelled group"),
        ("revoke", "Permanently close this subscription"),
    ):
        p = ops.add_parser(op, help=label, description=label)
        if op in ("rollup", "breakdown"):
            p.add_argument("names", nargs="+", type=clean, help="1–25 subscriptions with count permission")
        elif op == "revoke-many":
            p.add_argument("names", nargs="+", type=clean, help="1–50 distinct subscription names")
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
            required=op == "revoke-many",
            metavar="LABEL",
            help="select one local subscription group, for example ops-team",
        )
        p.add_argument("--json", action="store_true")


def namespace(audiences, *, labelled_prefix=AUDIENCE_PREFIX) -> str:
    """Keep labelled grants outside the range understood by older clients."""
    if audiences is None:
        return PREFIX
    require(
        len(audiences) == 1 and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", audiences[0]),
        "Choose one audience of 1–64 lowercase letters, digits, underscores or hyphens. Start with a letter or digit.",
    )
    privacy.screen(audiences[0], "audience")
    return f"{labelled_prefix}{audiences[0]}:"


def past_prefix(prefix: str) -> str:
    """All metadata prefixes here end in a colon. A semicolon sorts immediately after it."""
    return prefix[:-1] + ";"


def directory(db, after, *, prefix=AUDIENCE_PREFIX, schema=DIRECTORY) -> dict:
    """Seek once per group, independent of the number of grants inside it."""
    start = prefix if after is None else past_prefix(namespace([after], labelled_prefix=prefix))
    labels = []
    for _ in range(GROUP_LIMIT + 1):
        row = db.execute(
            "SELECT key FROM metadata WHERE key>=? AND key<? ORDER BY key LIMIT 1",
            (start, past_prefix(prefix)),
        ).fetchone()
        if not row:
            break
        label, separator, _ = row[0][len(prefix) :].partition(":")
        require(separator, "Incomplete audience key.")
        start = past_prefix(namespace([label], labelled_prefix=prefix))
        labels.append(label)
    return dict(
        schema=schema,
        items=labels[:GROUP_LIMIT],
        next_after=labels[GROUP_LIMIT - 1] if len(labels) > GROUP_LIMIT else None,
    )


def checked_grant(raw, name: str) -> dict:
    """Validate the stored v1 grant before discarding any pending receipt."""
    invalid = "Inconsistent subscription record. Verify the selected grants."

    def label(value):
        return isinstance(value, str) and value.isprintable() and 1 <= len(value) <= 128

    def timestamp(value):
        return type(value) in (int, float) and 0 <= value < 2**63

    try:
        item = json.loads(raw)
        require(isinstance(item, dict) and item["name"] == name and label(name), invalid)
        require(label(item["project"]) and label(item["created_by"]), invalid)
        require(item["feature"] is None or label(item["feature"]), invalid)
        require("counts" not in item or (item["counts"] is True and item["feature"] is not None), invalid)
        kinds = item["kinds"]
        require(isinstance(kinds, list) and 1 <= len(kinds) <= 32 and all(map(label, kinds)), invalid)
        require(
            timestamp(item["created"]) and timestamp(item["expires"]) and item["created"] < item["expires"],
            invalid,
        )
        require(item["restore"] is None or label(item["restore"]), invalid)
        require(type(item["scanned_through"]) is int and item["scanned_through"] >= 0, invalid)
        for time_key, value_key in (("revoked", "revoked_by"), ("acknowledged", "last")):
            at, value = item[time_key], item[value_key]
            require((at is None and value is None) or (timestamp(at) and label(value)), invalid)
        pending = item["pending"]
        if pending is not None:
            require(
                item["revoked"] is None
                and type(pending["count"]) is int
                and 1 <= pending["count"] <= PAGE
                and re.fullmatch("[0-9a-f]{32}", pending["receipt"])
                and re.fullmatch("[0-9a-f]{64}", pending["digest"]),
                invalid,
            )
        return item
    except (ValueError, TypeError, KeyError, RecursionError):
        raise Error(invalid) from None


def revoke_many(db, prefix, names, actor, now) -> dict:
    """Use the caller's write transaction so a failed selection leaves every grant intact."""
    require(prefix != PREFIX, "Select one labelled audience.")
    require(
        0 < len(names) <= GROUP_LIMIT and len(set(names)) == len(names),
        "Select 1–50 distinct subscriptions.",
    )
    revoked, previous = [], []
    for name in names:
        key = prefix + name
        row = db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        require(row, "Unknown subscription. Check the selected audience.")
        item = checked_grant(row[0], name)
        if item["revoked"] is not None:
            previous.append(name)
            continue
        item.update(revoked=now, revoked_by=actor, pending=None)
        db.execute("UPDATE metadata SET value=? WHERE key=?", (json.dumps(item), key))
        revoked.append(name)
    result = dict(
        schema=REVOCATIONS,
        audience=prefix[len(AUDIENCE_PREFIX) : -1],
        revoked=revoked,
        already_revoked=previous,
    )
    privacy.screen(result, "subscription revocations")
    return result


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


def task_counts(db, project: str, feature: str) -> tuple[int, int]:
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
    return done, total


def approved_counts(store, names, now, restore, prefix) -> list[dict]:
    """Check each grant in the same read transaction, even for overlapping scopes."""
    require(0 < len(names) <= rollup.LIMIT, f"Choose 1–{rollup.LIMIT} subscriptions.")
    sharing.permit(store)
    grants = []
    issues = {}
    for position, name in enumerate(names, 1):
        row = store.db.execute("SELECT value FROM metadata WHERE key=?", (prefix + name,)).fetchone()
        require(row, "Unknown subscription. Check subscription list.")
        item = checked_grant(row[0], name)
        require(
            item.get("counts") is True and item["feature"] and state(item, now, restore) == "active",
            "Current counts are unavailable for this subscription.",
        )
        grants.append(item)
        scope = item["project"], item["feature"]
        if scope not in issues:
            done, total = task_counts(store.db, *scope)
            issues[scope] = dict(positions=[], done=done, total=total, left=total - done)
        issues[scope]["positions"].append(position)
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


def scan(store, item: dict) -> tuple[list, list, int, str]:
    """Rescan the bounded page for a grant without changing it."""
    pending = item["pending"]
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
    return batch, changes, through, digest


def verify_pending(store, item: dict) -> None:
    """Refuse when the saved pending page no longer matches its history. Never advances the cursor."""
    pending = item["pending"]
    if pending:
        require(
            scan(store, item)[3] == pending["digest"],
            "Pending page changed. Review the history before replacing the subscription.",
        )


def page(store, item: dict, operation: str, receipt: str | None) -> dict:
    """Pin the scan length, including filtered rows. Never cache event bodies."""
    if operation == "ack" and receipt and receipt == item["last"]:
        return {}
    pending = item["pending"]
    require(
        operation == "read" or (pending and pending["receipt"] == receipt), "Unknown or stale page receipt."
    )
    batch, changes, through, digest = scan(store, item)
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
        if operation == "audiences":
            return directory(db, after)
        if operation == "counts":
            row = approved_counts(store, [name], now, restore, prefix)[0]
            return dict(schema=COUNTS, done=row["done"], total=row["total"], delivery="unknown")
        if operation in ("rollup", "breakdown"):
            rows = approved_counts(store, names, now, restore, prefix)
            result = combined(rows)
            if operation == "breakdown":
                result.update(schema=BREAKDOWN, items=rows)
            return result
        paused = bool(sharing.state(db)[0])
        if operation == "list":
            rows = db.execute(
                "SELECT value FROM metadata WHERE key>? AND key<? ORDER BY key LIMIT 51",
                (prefix + (after or ""), past_prefix(prefix)),
            ).fetchall()
            items = [summary(json.loads(row[0]), now, restore) for row in rows[:50]]
            result = dict(schema=SCHEMA, items=items, more=len(rows) > 50, publication_paused=paused)
            privacy.screen(result, "subscriptions")
            return result
        if operation in ("create", "revoke", "revoke-many"):
            require(not store.binding, "Manage subscriptions outside an assistant session.")
            require(actor.isprintable() and len(actor) <= 128, "Use a short operator label.")
            privacy.screen(actor, "subscription operator")
        if operation == "revoke-many":
            return revoke_many(db, prefix, names, actor, now)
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
    if result["schema"] == DIRECTORY:
        print(
            "Labelled audiences · includes past grants"
            if result["items"]
            else "No labelled audiences found."
        )
        for label in result["items"]:
            print(" ", label)
        if result["next_after"]:
            print("Continue with --after", result["next_after"])
        print("For unlabelled grants, run dailies subscription list.")
        return
    if result["schema"] == REVOCATIONS:
        print("Audience", result["audience"])
        for field, title in (("revoked", "Revoked"), ("already_revoked", "Already revoked")):
            for name in result[field]:
                print(" ", title, "·", name)
        return
    if result["schema"] in (ROLLUP, COUNTS, BREAKDOWN):
        if result["schema"] in (ROLLUP, BREAKDOWN):
            print(f"Issues: {result['issues']} · Without tasks: {result['without_tasks']}")
        if not result["total"]:
            print("No tasks · Delivery unknown")
        else:
            left = f" · {result['left']} left" if "left" in result else ""
            print(f"{result['done']} of {result['total']} tasks done{left} · Delivery unknown")
        for row in result.get("items", []):
            positions = ", ".join(map(str, row["positions"]))
            progress = (
                f"{row['done']} of {row['total']} done · {row['left']} left" if row["total"] else "No tasks"
            )
            label = "Inputs" if len(row["positions"]) > 1 else "Input"
            print(f"  {label} {positions} · {progress}")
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
