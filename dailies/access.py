"""Review and revoke explicitly selected local grants in one transaction."""

import hashlib
import json

from . import privacy, subscriptions, withdrawals, writers
from .tracker import Error, require

SCHEMA = "dailies.access-revocation.v1"
INVALID = "Inconsistent writer grant. Check the selected workspace."


def register(sub, clean):
    p = sub.add_parser(
        "revoke-access",
        help="Review selected local grants before revoking them together",
        allow_abbrev=False,
    )
    p.add_argument(
        "--audience", dest="audiences", action="append", required=True, type=clean, help="one local group"
    )
    p.add_argument(
        "--writer", action="append", default=[], type=clean, help="exact writer name, repeat to select more"
    )
    p.add_argument(
        "--subscription",
        action="append",
        default=[],
        type=clean,
        help="exact subscription name, repeat to select more",
    )
    p.add_argument(
        "--confirm",
        action="append",
        type=clean,
        help="apply the exact reviewed selection using its confirmation code",
    )
    p.add_argument("--json", action="store_true")


def checked_writer(raw, name, audience):
    writers.identifier(name.removeprefix(writers.ROUTINE))
    item = writers.decode(raw, name, audience)

    def label(value):
        return isinstance(value, str) and value.isprintable() and 1 <= len(value) <= 128

    def timestamp(value):
        return type(value) in (int, float) and 0 <= value < 2**63

    try:
        require(label(item["project"]) and label(item["feature"]) and label(item["created_by"]), INVALID)
        require(item["restore"] is None or label(item["restore"]), INVALID)
        require(
            timestamp(item["created"]) and timestamp(item["expires"]) and item["created"] < item["expires"],
            INVALID,
        )
        require(type(item["count"]) is int and 0 <= item["count"] <= writers.MAX_NOTES, INVALID)
        require((item["last"] is None if not item["count"] else timestamp(item["last"])), INVALID)
        require(
            (item["revoked"] is None and "revoked_by" not in item)
            or (timestamp(item["revoked"]) and label(item["revoked_by"])),
            INVALID,
        )
        return item
    except KeyError:
        raise Error(INVALID) from None


def selected(store, selection, audience, prefix, now, restore):
    db = store.db
    for role, name in selection:
        key = (prefix if role == "subscription" else writers.grants(audience)) + name
        row = db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        require(
            row and isinstance(row[0], str),
            "Unknown or unreadable grant. Check the audience and exact names.",
        )
        if role == "subscription":
            item = subscriptions.checked_grant(row[0], name)
            subscriptions.verify_pending(store, item)
            status = subscriptions.state(item, now, restore)
        else:
            item = checked_writer(row[0], name, audience)
            status = writers.summary(db, item, now, restore)["status"]
        public = dict(
            role=role,
            name=name,
            project=item["project"],
            feature=item["feature"],
            status=status,
            pending=role == "subscription" and item["pending"] is not None,
        )
        yield key, row[0], item, public


def apply(store, operator, *, audiences, writer, subscription, confirm):
    require(
        not store.binding and not store.workspace,
        "Use an ordinary workspace outside a bound assistant session.",
    )
    require(operator.isprintable() and 1 <= len(operator) <= 128, "Use a short operator label.")
    prefix = subscriptions.namespace(audiences)
    audience = audiences[0]
    selection = [("writer", n) for n in writer] + [("subscription", n) for n in subscription]
    require(
        0 < len(selection) <= subscriptions.GROUP_LIMIT and len(selection) == len(set(selection)),
        "Select 1–50 distinct grants by role and name.",
    )
    privacy.screen((operator, selection), "local grant selection")
    db = store.db
    with db:
        db.execute("BEGIN" if confirm is None else "BEGIN IMMEDIATE")
        now = store.clock()
        restore = subscriptions.restore_id(db)
        rows = list(selected(store, sorted(selection), audience, prefix, now, restore))
        items = [public for _, _, _, public in rows]
        privacy.screen(items, "local grant review")
        # Include the private snapshot in the comparison, never in the response.
        snapshot = [
            SCHEMA,
            withdrawals.source(db),
            db.execute("PRAGMA database_list").fetchone()[2],
            restore,
            operator,
            audience,
            items,
            [(key, raw) for key, raw, _, _ in rows],
        ]
        code = hashlib.sha256(json.dumps(snapshot, separators=(",", ":")).encode()).hexdigest()
        changes = [(key, item) for key, _, item, _ in rows if item["revoked"] is None]
        result = dict(
            schema=SCHEMA,
            audience=audience,
            operator=operator,
            items=items,
            status="review" if changes else "already-revoked",
            changes=len(changes),
            confirmation=code if changes else None,
        )
        if confirm is not None:
            require(
                changes and confirm == [code],
                "Selection changed or confirmation invalid. Review again without --confirm.",
            )
            for key, item in changes:
                item.update(revoked=now, revoked_by=operator)
                if key.startswith(prefix):
                    item["pending"] = None
                cursor = db.execute("UPDATE metadata SET value=? WHERE key=?", (json.dumps(item), key))
                require(cursor.rowcount == 1, "Grant not updated. No changes committed.")
            result.update(status="revoked", confirmation=None, at=now)
        return result


def command(store, operator, as_json, **options):
    result = apply(store, operator, **options)
    if as_json:
        print(json.dumps(result))
        return
    print("Audience", result["audience"], "· Operator", result["operator"])
    print("Before revocation")
    for row in result["items"]:
        print(
            row["role"],
            json.dumps(row["name"], ensure_ascii=False),
            "·",
            row["project"],
            "·",
            row["feature"] or "all issues",
            "·",
            row["status"],
            "· clears pending read" if row["pending"] else "",
        )
    if result["confirmation"]:
        print(
            "Review only ·",
            result["changes"],
            "to revoke. Repeat the selection with --confirm",
            result["confirmation"],
        )
    else:
        print(
            "Revoked", result["changes"], "· Previously revoked", len(result["items"]) - result["changes"]
        )
