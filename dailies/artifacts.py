"""Local evidence kept out of the event stream and shared reports."""

import hashlib
import json
import os
import stat
import subprocess
import sys
import uuid
from pathlib import Path

from . import file_limits, privacy, text_preview
from .rollouts import private_file
from .tracker import Error, require

LIMIT = file_limits.BOUNDS["max_file_mib"][1] * file_limits.MIB
TOPIC = "dailies.attachment.v1"


def ensure_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS attachments(
        id TEXT PRIMARY KEY,feature TEXT NOT NULL, name TEXT NOT NULL,
        digest TEXT NOT NULL, content BLOB NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS attachment_issue ON attachments(feature)")


def ensure_blobs(db):
    db.execute("""CREATE TABLE IF NOT EXISTS file_blobs(
        feature TEXT NOT NULL,digest TEXT NOT NULL,content BLOB NOT NULL,
        PRIMARY KEY(feature,digest))""")


def pooled(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='file_blobs'").fetchone()


def usage(items):
    logical = sum(i["bytes"] for i in items)
    stored = sum(i["stored_bytes"] for i in items)
    return dict(
        revisions=len(items), logical_bytes=logical, stored_bytes=stored, saved_bytes=logical - stored
    )


def audit(db, key, as_json):
    """Explicit bounded verification. Never load file bodies on normal issue refresh."""
    problems = []
    items = listing(db, key)
    for item in items:
        try:
            verified(db, key, item["id"])
        except Error:
            problems.append(item["id"])
    unused = 0
    if pooled(db):
        unused = db.execute(
            """SELECT count(*) FROM file_blobs b WHERE b.feature=? AND NOT EXISTS(
            SELECT 1 FROM attachments a WHERE a.feature=b.feature AND a.digest=b.digest AND length(a.content)=0)""",
            (key,),
        ).fetchone()[0]
    report = dict(checked=len(items), unavailable_or_changed=problems, unreferenced_payloads=unused)
    if as_json:
        print(json.dumps(report))
    else:
        print(
            len(items),
            "revision checked ·" if len(items) == 1 else "revisions checked ·",
            len(problems),
            "unavailable or changed ·",
            unused,
            "unreferenced payloads",
        )
        for uid in problems:
            print("Check backup ·", uid)
    return int(bool(problems or unused))


def ensure_versions(db):
    db.execute("""CREATE TABLE IF NOT EXISTS file_versions(
        id TEXT PRIMARY KEY, metadata TEXT NOT NULL)""")


def listing(db, key):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='attachments'").fetchone():
        return []
    versioned = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='file_versions'"
    ).fetchone()
    metadata = "v.metadata" if versioned else "NULL"
    join = "LEFT JOIN file_versions v ON v.id=a.id" if versioned else ""
    shared = "NULL"
    if pooled(db):
        join += " LEFT JOIN file_blobs b ON b.feature=a.feature AND b.digest=a.digest"
        shared = "length(b.content)"
    rows = db.execute(
        f"""SELECT a.id,a.name,a.digest,length(a.content),{metadata},{shared}
        FROM attachments a {join} WHERE a.feature=? ORDER BY a.rowid""",
        (key,),
    )
    items = {}
    counted = set()
    for uid, name, digest, inline, details, blob_size in rows:
        size = inline or blob_size or 0
        stored = size if inline or digest not in counted else 0
        if not inline:
            counted.add(digest)
        meta = json.loads(details) if details else dict(file=uid, parents=[], status="current")
        items[uid] = dict(
            id=uid, name=name, sha256=digest, bytes=size, stored_bytes=stored, unavailable=not size, **meta
        )
    return list(reversed(items.values()))


def verified(db, key, uid):
    row = db.execute(
        "SELECT digest,content FROM attachments WHERE feature=? AND id=?", (key, uid)
    ).fetchone()
    if row and not row[1] and pooled(db):
        row = db.execute(
            "SELECT digest,content FROM file_blobs WHERE feature=? AND digest=?", (key, row[0])
        ).fetchone()
    require(row and hashlib.sha256(row[1]).hexdigest() == row[0], "Attachment changed or unavailable.")
    return row[1]


def text_diff(left: str, right: str, before: bytes, after: bytes) -> str | None:
    """Run only the installed worker. Failure leaves the caller with metadata only."""
    if max(len(before), len(after)) > text_preview.LIMIT:
        return None
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", text_preview.__file__],
            cwd=sys.base_prefix,
            env={k: os.environ[k] for k in ("SystemRoot",) if k in os.environ},
            close_fds=True,
            input=len(before).to_bytes(2, "big") + before + after,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        if result.returncode or len(result.stdout) > 65536:
            return None
        output = result.stdout.decode("utf-8")
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
        return None
    if output == "=same":
        return ""
    if output == "=endings":
        return "Line endings differ."
    if not output.startswith("@@ ") or not output.replace("\n", "").replace("\t", "").isprintable():
        return None
    return f"--- {left}\n+++ {right}\n{output}"


def compare(db, key, pair, as_json, *, metadata_only):
    items = {i["id"]: i for i in listing(db, key)}
    left, right = pair
    require(
        left in items and right in items and items[left]["file"] == items[right]["file"],
        "Choose two revisions of one file.",
    )
    result = dict(before=items[left], after=items[right], diff=None)
    if not metadata_only and max(items[i]["bytes"] for i in pair) <= text_preview.LIMIT:
        result["diff"] = text_diff(left, right, verified(db, key, left), verified(db, key, right))
    if as_json:
        print(json.dumps(result))
    else:
        for item in (items[left], items[right]):
            print(item["id"], item["name"], item["bytes"], item["sha256"])
        print("Metadata only" if result["diff"] is None else result["diff"] or "Identical content")


def prepare(add):
    path = Path(add)
    name = path.name
    require(
        name.isprintable() and len(name) <= 240 and stat.S_ISREG(path.lstat().st_mode),
        "Choose a regular file with a short name.",
    )
    privacy.screen(name, "filename")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "Choose a regular file.")
        body = stream.read(LIMIT + 1)
    require(0 < len(body) <= LIMIT, "Attach a nonempty file up to 64 MiB, subject to project limits.")
    return name, body


def save(db, item, **changes):
    meta = {
        k: v
        for k, v in item.items()
        if k not in {"id", "name", "sha256", "bytes", "stored_bytes", "unavailable"}
    }
    meta.update(changes)
    db.execute("INSERT OR REPLACE INTO file_versions VALUES (?,?)", (item["id"], json.dumps(meta)))


def change(
    db,
    key,
    *,
    author,
    rules,
    at,
    origin,
    add=None,
    remove=None,
    base=None,
    restore=None,
    resolve=None,
    pin=None,
    reason=None,
    reserve_mib=None,
    **_,
):
    ensure_table(db)
    ensure_versions(db)
    ensure_blobs(db)
    items = {i["id"]: i for i in listing(db, key)}
    stamp = dict(author=author, at=at, origin=origin)
    require(not reason or len(reason) <= 300 and reason.isprintable(), "Use a short, single-line reason.")
    require(not (pin or remove) or not (base or resolve), "Choose a revision operation.")
    require(
        not (restore or resolve) or (base and reason),
        "Restoring or resolving requires --base and --reason.",
    )
    require(
        reserve_mib is None or (add or restore) and 0 <= reserve_mib <= 2**32,
        "Choose a nonnegative reserve for an add or restore only.",
    )
    if remove or pin:
        target = items.get(remove or pin)
        require(target, "Unknown attachment on this issue.")
        if pin:
            require(
                reason and not target.get("pin") and target["status"] in ("current", "previous"),
                "Pin an unpinned accepted revision with --reason.",
            )
            verified(db, key, pin)
            save(db, target, pin=dict(**stamp, reason=reason))
            return dict(action="pinned", attachment=pin)
        require(
            not target.get("pin")
            and not target["parents"]
            and not any(remove in i["parents"] for i in items.values()),
            "Retained evidence. Pinned or versioned files cannot be removed.",
        )
        from . import discussions

        require(
            not discussions.available(db)
            or not db.execute("SELECT 1 FROM messages WHERE file=?", (remove,)).fetchone(),
            "A discussion cites this revision.",
        )
        db.execute("DELETE FROM file_versions WHERE id=?", (remove,))
        db.execute("DELETE FROM attachments WHERE id=? AND feature=?", (remove, key))
        db.execute(
            """DELETE FROM file_blobs WHERE feature=? AND digest=? AND NOT EXISTS(
            SELECT 1 FROM attachments WHERE feature=? AND digest=? AND length(content)=0)""",
            (key, target["sha256"], key, target["sha256"]),
        )
        return dict(action="removed", attachment=remove)
    uid = uuid.uuid4().hex
    meta = dict(id=uid, file=uid, status="current", parents=[], reason=reason, **stamp)
    action = "added"
    if base:
        parent = items.get(base)
        require(
            parent and parent["status"] in ("current", "previous"),
            "Choose an accepted base revision on this issue.",
        )
        meta.update(file=parent["file"], parents=[base])
        if restore or resolve:
            require(parent["status"] == "current", "Current version changed. Review again.")
        if resolve:
            candidate = items.get(resolve)
            require(
                candidate and candidate["status"] == "candidate" and candidate["file"] == meta["file"],
                "Choose an open candidate on this file.",
            )
            meta["parents"].append(resolve)
            save(db, candidate, status="resolved")
        if restore:
            source = items.get(restore)
            require(
                source
                and source["file"] == meta["file"]
                and (source["status"] != "candidate" or restore == resolve),
                "Choose a revision on this file. Resolve candidates explicitly.",
            )
            add = source["name"], verified(db, key, restore)
            meta["copied_from"] = restore
        if parent["status"] == "current":
            save(db, parent, status="previous")
            action = "resolved" if resolve else "restored" if restore else "revised"
        else:
            meta["status"] = "candidate"
            action = "candidate"
    require(add, "Choose a file.")
    name, body = add
    digest = hashlib.sha256(body).hexdigest()
    # No cross-issue lookup. Recheck the exact bytes, including when restoring.
    existing = db.execute(
        "SELECT content FROM file_blobs WHERE feature=? AND digest=?", (key, digest)
    ).fetchone()
    require(not existing or existing[0] == body, "Attachment changed or unavailable.")
    # Check under the database writer lock. External writers may still consume
    # space, so the SQLite transaction remains the final atomicity boundary.
    file_limits.check(
        db,
        rules,
        items.values(),
        len(body),
        bool(existing),
        candidate=action == "candidate",
        resolve=bool(resolve),
        reserve=reserve_mib or 0,
    )
    if not existing:
        db.execute("INSERT INTO file_blobs VALUES (?,?,?)", (key, digest, body))
    db.execute("INSERT INTO attachments VALUES (?,?,?,?,?)", (uid, key, name, digest, b""))
    save(db, meta)
    return dict(action=action, attachment=uid)


def read(db, key, get, output, as_json):
    items = listing(db, key)
    require(bool(get) == bool(output), "Use --get ID with --output FILE.")
    if get:
        require(any(item["id"] == get for item in items), "Unknown attachment on this issue.")
        content = verified(db, key, get)
        require(os.path.basename(output) not in ("", ".", ".."), "Choose a new output filename.")
        # Resolve only the directory. Keep the final name literal and never replace it.
        target = Path(output)
        destination = target.parent.resolve(strict=True) / target.name
        private_file(destination, lambda staged: staged.write_bytes(content))
        items = [item for item in items if item["id"] == get]
    if as_json:
        print(json.dumps(items))
    else:
        print("Local attachments ·", len(items))
        for item in items:
            print(
                item["id"],
                "Unavailable" if item["unavailable"] else item["status"],
                item["name"],
                item["bytes"],
                "bytes",
                "· pinned" if item.get("pin") else "",
            )
            if item["parents"]:
                print("  Based on", *item["parents"], "·", item["author"], item.get("reason") or "")


def budget(store, key, path, as_json):
    rules = file_limits.effective(store.db, store.read(key), store.clock())
    items = listing(store.db, key)
    report = file_limits.summary(rules, items)
    if path:
        _, body = prepare(path)
        digest = hashlib.sha256(body).hexdigest()
        shared = (
            pooled(store.db)
            and store.db.execute(
                "SELECT content FROM file_blobs WHERE feature=? AND digest=?", (key, digest)
            ).fetchone()
        )
        require(not shared or shared[0] == body, "Attachment changed or unavailable.")
        report["estimate"] = file_limits.check(store.db, rules, items, len(body), bool(shared))
    if as_json:
        print(json.dumps(report))
        return
    print(
        rules["source"],
        "·",
        "New files paused"
        if rules["hold"] or not rules["enabled"] or report.get("project_usage", {}).get("over_bytes")
        else "Near limit"
        if report["warning"] or report.get("project_usage", {}).get("warning")
        else "Within limits",
    )
    print(
        f"{rules['max_file_mib']} MiB per file · {rules['max_issue_mib']} MiB per issue · {rules['reserve_mib']} MiB reserve"
    )
    print(
        f"{len(items)} of {rules['max_revisions']} revisions · {report['reserved_slots']} reserved for conflicts · {report['stored_bytes']:,} bytes stored"
    )
    if budget := report.get("project_usage"):
        print(
            "Project on this device ·",
            f"{budget['stored_bytes']:,} of {budget['limit_bytes']:,} bytes",
            "·",
            f"{budget['over_bytes']:,} bytes over limit"
            if budget["over_bytes"]
            else f"{budget['remaining_bytes']:,} bytes left",
            "· Budget warning" if budget["warning"] else "",
        )
    if path:
        print(f"Would add {report['estimate']['additional_bytes']:,} bytes of file data")
