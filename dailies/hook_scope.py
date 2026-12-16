"""Local delivery evidence only. A hook exit cannot prove removal by a recipient."""

import json

from . import privacy, withdrawals
from .tracker import require

CHANGE_SCHEMA = "dailies.change.v1"
LIMITS = "Named hooks only. Removal unverified. Older attempts, exports and other copies may be missing."


def decode_selector(selector: object) -> tuple[list[str], bool]:
    """Legacy cursors contain only the kinds list. New ones bind the projection too."""
    metadata_only = isinstance(selector, dict)
    kinds = selector.get("kinds") if metadata_only else selector
    require(
        isinstance(kinds, list)
        and all(isinstance(k, str) for k in kinds)
        and (not metadata_only or selector == {"schema": CHANGE_SCHEMA, "kinds": kinds}),
        "Unsupported hook selection. Check the installed version.",
    )
    return kinds, metadata_only


def ensure_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS hook_notes(
        seq INTEGER NOT NULL, name TEXT NOT NULL, attempted REAL NOT NULL,
        marker INTEGER NOT NULL, PRIMARY KEY(seq,name))""")


def ensure_acceptances(db):
    """Body-free receipts keyed by withdrawal event and named subscription."""
    db.execute("""CREATE TABLE IF NOT EXISTS hook_acceptances(
        seq INTEGER NOT NULL, name TEXT NOT NULL, PRIMARY KEY(seq,name))""")


def prepare(store, name, entries):
    """Commit possible exposures before invoking a consumer, even if it times out."""
    notes = [e for e in entries if e["kind"] == "note"]
    if not notes:
        return
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        ensure_table(db)
        when = store.clock()
        for event in notes:
            seq = event["seq"]
            row = db.execute("SELECT event FROM events WHERE seq=?", (seq,)).fetchone()
            require(
                row and json.loads(row[0]) == event["data"],
                "Note changed. Retry the hook with a fresh page.",
            )
            db.execute(
                "INSERT OR IGNORE INTO hook_notes VALUES(?,?,?,?)",
                (seq, name, when, int(bool(event["data"].get("withdrawn")))),
            )


def report(store, key, uid):
    db = store.db
    with db:
        db.execute("BEGIN")
        match = next((item for item in withdrawals.notes(db, key) if item[1] == uid), None)
        require(match and match[2].get("withdrawn"), "Choose a withdrawn note on this issue.")
        seq = match[0]
        project = db.execute(
            "SELECT json_extract(event,'$.project') FROM events WHERE feature=? ORDER BY seq LIMIT 1",
            (key,),
        ).fetchone()[0]
        require(project, "Issue plan unavailable. Review the workspace history before delivery.")
        change = db.execute(
            """SELECT seq FROM events WHERE feature=? AND seq>?
          AND json_extract(event,'$.kind')='record' AND json_extract(event,'$.topic')=?
          AND json_extract(event,'$.payload.note')=? ORDER BY seq LIMIT 1""",
            (key, seq, withdrawals.TOPIC, uid),
        ).fetchone()
        require(change, "Withdrawal event missing. Review the workspace history.")
        known = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hook_notes'").fetchone():
            known = {
                name: (attempt, marker)
                for name, attempt, marker in db.execute(
                    "SELECT name,attempted,marker FROM hook_notes WHERE seq=?", (seq,)
                )
            }
        accepted = set()
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hook_acceptances'"
        ).fetchone():
            accepted = {
                name for (name,) in db.execute("SELECT name FROM hook_acceptances WHERE seq=?", change)
            }
        items = []
        for name, selection, cursor in db.execute(
            "SELECT name,selection,seq FROM hook_cursors ORDER BY name"
        ):
            scope, issue, selector = json.loads(selection)
            kinds, metadata_only = decode_selector(selector)
            # A change notification cannot convey a note body or its withdrawal.
            # Retain prior exposure evidence even when the selector has changed.
            if metadata_only and name not in known:
                continue
            outside = (scope and scope != project) or (issue and issue != key)
            if name not in known and (outside or (kinds and "note" not in kinds)):
                continue
            attempt, marker = known.get(name, (None, False))
            if marker or (attempt is None and cursor < seq):
                continue
            privacy.screen(name, "hook name")
            if metadata_only or outside or (kinds and "record" not in kinds):
                status = "filtered"
            elif cursor < change[0]:
                status = "pending"
            else:
                status = "hook accepted" if name in accepted else "unconfirmed"
            items.append(dict(hook=name, attempted=attempt, status=status, removal_verified=False))
        return dict(note=uid, recipients=items, limits=LIMITS)


def show(store, key, uid, as_json):
    result = report(store, key, uid)
    if as_json:
        print(json.dumps(result))
        return
    print("Withdrawal ·", uid)
    for item in result["recipients"]:
        exposure = "earlier delivery possible" if item["attempted"] is None else "note attempted"
        print(f"{item['hook']}  ·  {exposure}  ·  {item['status']}")
    print(LIMITS)
