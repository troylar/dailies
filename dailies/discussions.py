"""Local discussion bodies and subscriptions stay outside the event feed."""

import json
import re
import uuid

from . import artifacts
from .display import clock
from .tracker import require

TOPIC = "dailies.thread.v1"
PAGE = 20
UNAVAILABLE = "Discussion unavailable."
PREFERENCES = ("follow", "mute", "reset")
ACTIONS = ("resolve", "reopen", *PREFERENCES)


def register(p, clean):
    mode = p.add_mutually_exclusive_group()
    for action in ("show", "reply", "correct", *ACTIONS):
        mode.add_argument("--" + action, metavar="ID", type=clean)
    mode.add_argument("--new", metavar="TITLE", type=clean)
    p.add_argument("--revision", type=int, help="expected message revision for a correction")
    p.add_argument("--reason", type=clean, help="why the message needs correction")
    p.add_argument("--text", help="local question or reply, including line breaks")
    p.add_argument("--request-id", type=clean, help="reuse a unique ID only when retrying the same message")
    anchor = p.add_mutually_exclusive_group()
    anchor.add_argument("--task", type=int)
    anchor.add_argument("--file", type=clean, help="exact local attachment revision ID")
    p.add_argument("--page", type=int)


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS messages(
        id TEXT PRIMARY KEY,feature TEXT NOT NULL,root TEXT NOT NULL,parent TEXT,
        author TEXT NOT NULL,origin TEXT,created REAL NOT NULL,title TEXT,body TEXT NOT NULL,
        task INTEGER,file TEXT,closed INTEGER NOT NULL DEFAULT 0,request TEXT,
        UNIQUE(feature,author,request))""")
    db.execute("""CREATE TABLE IF NOT EXISTS message_changes(
        message TEXT NOT NULL,revision INTEGER NOT NULL,body TEXT NOT NULL,reason TEXT NOT NULL,
        author TEXT NOT NULL,origin TEXT,created REAL NOT NULL,PRIMARY KEY(message,revision))""")
    db.execute("CREATE INDEX IF NOT EXISTS message_authors ON messages(author,root)")
    db.execute("CREATE INDEX IF NOT EXISTS message_roots ON messages(feature,parent)")
    db.execute("CREATE INDEX IF NOT EXISTS message_replies ON messages(root)")
    db.execute("CREATE INDEX IF NOT EXISTS message_files ON messages(file) WHERE file IS NOT NULL")
    db.execute("""CREATE TABLE IF NOT EXISTS subscriptions(
        root TEXT NOT NULL,viewer TEXT NOT NULL,mode TEXT NOT NULL,PRIMARY KEY(root,viewer))""")


def available(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages'").fetchone()


def link(uid):
    return "#view=work&message=" + uid


def get(db, key, uid):
    row = db.execute(
        """SELECT feature,root,parent,author,origin,created,title,body,task,file,closed
        FROM messages WHERE id=?""",
        (uid,),
    ).fetchone()
    require(row and (not key or key == row[0]), UNAVAILABLE)
    latest = db.execute(
        "SELECT revision,body,reason,author,origin,created FROM message_changes WHERE message=? ORDER BY revision DESC LIMIT 1",
        (uid,),
    ).fetchone()
    return dict(
        revision=latest[0] if latest else 1,
        correction=dict(reason=latest[2], author=latest[3], origin=latest[4], at=latest[5])
        if latest
        else None,
        id=uid,
        key=row[0],
        root=row[1],
        parent=row[2],
        author=row[3],
        origin=row[4],
        at=row[5],
        title=row[6],
        text=latest[1] if latest else row[7],
        task=row[8],
        file=row[9],
        closed=bool(row[10]),
        link=link(uid),
    )


def change(
    db,
    feature,
    at,
    origin,
    *,
    op,
    user,
    target=None,
    text=None,
    task=None,
    file=None,
    request_id=None,
    revision=None,
    reason=None,
):
    require(
        feature.key
        and isinstance(target, str)
        and target.strip()
        and target.isprintable()
        and len(target) <= 150,
        "Choose an issue and a short thread title or ID.",
    )
    ensure(db)
    key = feature.key
    require(
        op == "correct" or (revision is None and reason is None),
        "Only corrections take a revision or reason.",
    )
    if op in ACTIONS:
        require(all(v is None for v in (text, task, file, request_id)), "Unexpected message fields.")
        root = get(db, key, target)["root"]
        if op in PREFERENCES:
            db.execute("INSERT OR REPLACE INTO subscriptions VALUES(?,?,?)", (root, user, op))
            return dict(action=op, message=root, private=True)
        desired = int(op == "resolve")
        updated = db.execute(
            "UPDATE messages SET closed=? WHERE id=? AND closed<>?", (desired, root, desired)
        )
        require(updated.rowcount, "Thread state already changed.")
        return dict(action=op, message=root)
    if isinstance(text, str):
        text = text.replace("\r\n", "\n").strip(" \n")
    require(
        op in ("new", "reply", "correct")
        and isinstance(text, str)
        and text.strip()
        and text.replace("\n", "").isprintable()
        and len(text) <= 2000,
        "Enter a message up to 2,000 printable characters. Line breaks are allowed.",
    )
    require(
        (task is None and file is None) or (op == "new" and (task is None or file is None)),
        "Anchor only a new thread.",
    )
    if op == "correct":
        require(
            request_id is None
            and isinstance(reason, str)
            and reason.isprintable()
            and reason.strip()
            and len(reason) <= 300,
            "Give a reason up to 300 characters.",
        )
        current = get(db, key, target)
        require(
            type(revision) is int and current["revision"] == revision,
            "Message changed. Check the revision.",
        )
        require(text.strip() != current["text"].strip(), "Message unchanged.")
        db.execute(
            "INSERT INTO message_changes VALUES(?,?,?,?,?,?,?)",
            (target, revision + 1, text, reason, user, origin, at),
        )
        return dict(action=op, message=target, revision=revision + 1)
    uid = uuid.uuid4().hex
    title, parent = (target, None) if op == "new" else (None, target)
    if request_id is not None:
        require(
            isinstance(request_id, str) and re.fullmatch("[A-Za-z0-9_-]{1,80}", request_id),
            "Invalid request ID.",
        )
        prior = db.execute(
            "SELECT id,title,parent,body,task,file FROM messages WHERE feature=? AND author=? AND request=?",
            (key, user, request_id),
        ).fetchone()
        if prior:
            require(
                prior[1:] == (title, parent, text, task, file),
                "Request ID already used for a different message.",
            )
            return dict(action=op, message=prior[0], duplicate=True)
    if task is not None:
        require(type(task) is int and task in feature.tasks, "Choose an existing task.")
    if file is not None:
        require(
            any(i["id"] == file for i in artifacts.listing(db, key)), "Choose an available local revision."
        )
    root = uid
    if parent:
        ancestor = get(db, key, parent)
        root = ancestor["root"]
        require(not get(db, key, root)["closed"], "Reopen the thread before replying.")
        depth = 1
        while ancestor["parent"]:
            ancestor = get(db, key, ancestor["parent"])
            depth += 1
            require(depth <= 8, "Reply to an earlier message to keep the thread readable.")
    db.execute(
        """INSERT INTO messages(id,feature,root,parent,author,origin,created,title,body,task,file,request)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (uid, key, root, parent, user, origin, at, title, text, task, file, request_id),
    )
    return dict(action=op, message=uid)


def read(db, key, viewer, uid=None, page=None):
    require((key or uid) and (page is None or 1 <= page <= 1000000), "Choose an issue and a positive page.")
    result = dict(key=key, items=[], page=page or 1, more=False)
    if not available(db):
        require(not uid, UNAVAILABLE)
        return result
    if uid:
        focus = get(db, key, uid)
        root = focus["root"]
        key = focus["key"]
        trail = [focus]
        while trail[-1]["parent"]:
            require(len(trail) <= 8, UNAVAILABLE)
            trail.append(get(db, key, trail[-1]["parent"]))
        result.update(key=key, focus=uid, ancestors=trail[::-1], thread=trail[-1])
        if page is None:
            preceding = db.execute(
                "SELECT count(*) FROM messages WHERE root=? AND rowid<(SELECT rowid FROM messages WHERE id=?)",
                (root, uid),
            ).fetchone()[0]
            result["page"] = 1 + preceding // PAGE
        rows = db.execute(
            "SELECT id FROM messages WHERE root=? ORDER BY rowid LIMIT ? OFFSET ?",
            (root, PAGE + 1, (result["page"] - 1) * PAGE),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT id FROM messages WHERE feature=? AND parent IS NULL ORDER BY rowid DESC LIMIT ? OFFSET ?",
            (key, PAGE + 1, (result["page"] - 1) * PAGE),
        ).fetchall()
    result["more"] = len(rows) > PAGE
    for (message,) in rows[:PAGE]:
        item = get(db, key, message)
        result["items"].append(item)
    for thread in [result["thread"]] if uid else result["items"]:
        row = db.execute(
            "SELECT mode FROM subscriptions WHERE root=? AND viewer=?", (thread["id"], viewer)
        ).fetchone()
        thread["subscription"] = row[0] if row else "reset"
        thread["replies"] = db.execute(
            "SELECT count(*)-1 FROM messages WHERE root=?", (thread["id"],)
        ).fetchone()[0]
    return result


def command(store, key, actor, as_json, **opts):
    op = next((name for name in ("new", "reply", "correct", *ACTIONS) if opts[name]), None)
    if op:
        require(opts["page"] is None, "Use pages for reading only.")
        result = store.write(
            key,
            "thread",
            actor,
            op=op,
            target=opts[op],
            **{k: opts[k] for k in ("user", "text", "task", "file", "request_id", "revision", "reason")},
        )[0]["payload"]
        result["link"] = link(result["message"])
        print(
            json.dumps(result)
            if as_json
            else "Local discussion · "
            + result["action"]
            + " · "
            + result["message"]
            + " · "
            + result["link"]
        )
        return
    require(
        all(opts[k] is None for k in ("text", "task", "file", "request_id", "revision", "reason")),
        "Choose --new or --reply.",
    )
    store.db.execute("BEGIN")
    require(store.read(key).key, "Unknown issue.")
    result = read(store.db, key, opts["user"], opts["show"], opts["page"])
    if as_json:
        print(json.dumps(result))
        return
    print("Local discussions ·", key, "· page", result["page"])
    if "thread" in result:
        thread = result["thread"]
        print(thread["title"], "·", "Resolved" if thread["closed"] else "Open", "·", thread["subscription"])
    for item in result["items"]:
        print(item["id"], item["author"], clock(item["at"], "%Y-%m-%d %H:%M:%S"), item["origin"])
        if item["title"] and "thread" not in result:
            print(
                item["title"],
                "·",
                item["replies"],
                "reply ·" if item["replies"] == 1 else "replies ·",
                "Resolved" if item["closed"] else "Open",
            )
        print(item["text"], item["link"], "· v" + str(item["revision"]))
        if change := item["correction"]:
            print(
                "Corrected by",
                change["author"],
                clock(change["at"], "%Y-%m-%d %H:%M:%S"),
                "·",
                change["reason"],
            )
