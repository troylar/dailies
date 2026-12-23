"""Local notifications derived from open requests and discussion participation."""

import json
import re
from datetime import datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import discussions, photos, privacy
from .seen import digest
from .tracker import Error, require

DEFAULT = dict(name="", role="", zone="UTC", quiet="", revision=0)
HOURS = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]"
PAGE = 20


def register(profile, inbox):
    for field in ("name", "role", "zone", "quiet"):
        profile.add_argument(
            "--" + field,
            help={
                "name": "local display name",
                "role": "descriptive role only",
                "zone": "IANA time zone",
                "quiet": "HH:MM-HH:MM in the chosen zone",
            }[field],
        )
    profile.add_argument(
        "--revision", type=int, help="current profile revision, required to change settings"
    )
    profile.add_argument("--reset", action="store_true", help="clear personal settings and the saved photo")
    profile.add_argument(
        "--preview",
        action="store_true",
        help="preview --photo or --gravatar without saving (JSON includes the thumbnail)",
    )
    images = profile.add_mutually_exclusive_group()
    images.add_argument(
        "--photo", metavar="FILE", help="import a local JPEG or PNG in a protected workspace"
    )
    images.add_argument("--gravatar", action="store_true", help="confirm one interactive Gravatar lookup")
    images.add_argument("--remove-photo", action="store_true", help="return to initials")
    group = inbox.add_mutually_exclusive_group()
    for action in ("read", "unread", "snooze"):
        group.add_argument("--" + action, metavar="ID", help=action + " one inbox item")
    inbox.add_argument("--minutes", type=int, help="snooze for 1 to 10080 minutes, default 60")
    inbox.add_argument("--page", type=int, default=1)
    inbox.add_argument("--filter", choices=("all", "unread", "snoozed", "needs-you"), default="all")


def writing(action, opts):
    if opts.get("preview"):
        return False
    keys = (
        ("name", "role", "zone", "quiet", "revision")
        if action == "profile"
        else ("read", "unread", "snooze", "minutes")
    )
    return (
        opts.get("reset")
        or opts.get("photo") is not None
        or opts.get("remove_photo")
        or opts.get("gravatar")
        or any(opts[key] is not None for key in keys)
    )


def ensure(db):
    db.execute("CREATE TABLE IF NOT EXISTS inbox_profiles(viewer TEXT PRIMARY KEY, body TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS inbox_receipts(
        viewer TEXT NOT NULL,item TEXT NOT NULL,seen INTEGER NOT NULL,until REAL NOT NULL,
        PRIMARY KEY(viewer,item))""")


def available(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='inbox_profiles'").fetchone()


def schedule(zone, quiet, now):
    require(
        isinstance(zone, str) and 0 < len(zone) <= 100 and zone.isprintable(), "Choose an IANA time zone."
    )
    try:
        local = datetime.fromtimestamp(now, ZoneInfo(zone))
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise Error("Time zone unavailable. Check the name and installed time zone data.") from exc
    if quiet == "":
        return False
    require(
        isinstance(quiet, str) and re.fullmatch(HOURS + "-" + HOURS, quiet),
        "Use HH:MM-HH:MM for quiet hours.",
    )
    start, end = quiet.split("-")
    require(start != end, "Quiet hours need different start and end times.")
    clock = local.strftime("%H:%M")
    return start <= clock < end if start < end else clock >= start or clock < end


def settings(db, viewer):
    if available(db):
        row = db.execute("SELECT body FROM inbox_profiles WHERE viewer=?", (viewer,)).fetchone()
        if row:
            return json.loads(row[0])
    return DEFAULT.copy()


def profile(db, viewer, now):
    prefs = settings(db, viewer)
    words = (prefs["name"] or viewer).split()
    initials = "".join(w[0] for w in (words[:1] + words[1:][-1:])).upper()[:2]
    return dict(
        prefs, viewer=viewer, initials=initials, quiet_now=schedule(prefs["zone"], prefs["quiet"], now)
    )


def save(db, viewer, now, fields):
    current = settings(db, viewer)
    revision = fields.get("revision")
    require(
        type(revision) is int and revision == current["revision"],
        "Read the current profile revision first.",
    )
    values = {k: fields[k] for k in ("name", "role", "zone", "quiet") if fields.get(k) is not None}
    reset = fields.get("reset", False)
    require(type(reset) is bool and reset != bool(values), "Choose profile fields or reset.")
    privacy.screen(values, "profile")
    if reset and current.get("has_photo"):
        db.execute("DELETE FROM profile_images WHERE viewer=?", (viewer,))
    prefs = DEFAULT.copy() if reset else current | values
    for key in ("name", "role"):
        value = prefs[key]
        require(
            isinstance(value, str) and len(value) <= 80 and value.isprintable(),
            "Use at most 80 printable characters.",
        )
        prefs[key] = value.strip()
    schedule(prefs["zone"], prefs["quiet"], now)
    prefs["revision"] = revision + 1
    db.execute("INSERT OR REPLACE INTO inbox_profiles VALUES(?,?)", (viewer, json.dumps(prefs)))


def sources(db):
    # A direct request has its own identity, independent of issue recency or display name.
    sql = """SELECT 'needs-you' category,s.feature issue,
        item_id('wait',s.feature,json_extract(r.value,'$.task'),json_extract(r.value,'$.start'),json_extract(r.value,'$.reason'),json_extract(r.value,'$.on')) id,
        json_extract(r.value,'$.start') at,json_extract(r.value,'$.task') task,NULL message,
        coalesce(nullif(json_extract(r.value,'$.user'),''),json_extract(r.value,'$.actor')) author,json_extract(r.value,'$.reason') subject
        FROM summaries s,json_each(s.body,'$.requests') r WHERE mine(json_extract(r.value,'$.on'))"""
    # Tell a person who asked. It retires when the task moves on. An assistant reads it on the issue.
    sql += """
        UNION ALL SELECT 'following',s.feature,
        item_id('answer',s.feature,json_extract(r.value,'$.task'),json_extract(r.value,'$.at')),
        json_extract(r.value,'$.at'),json_extract(r.value,'$.task'),NULL,json_extract(r.value,'$.by'),
        'Answered: '||json_extract(r.value,'$.text')
        FROM summaries s,json_each(s.body,'$.answers') r
        WHERE mine(coalesce(nullif(json_extract(r.value,'$.asked_for'),''),json_extract(r.value,'$.asked_by')))
        AND NOT mine(json_extract(r.value,'$.by'))"""
    # Select the last receipt *before* filtering by participant. A reassignment
    # or terminal step must retire the old alert, including on pre-index stores.
    sql += """
        UNION ALL SELECT 'needs-you',e.feature,item_id('shift',e.feature,json_extract(e.event,'$.payload.receipt')),
          json_extract(e.event,'$.at'),NULL,NULL,
          CASE WHEN action IN ('clarify','return') THEN recipient ELSE sender END,
          shift_prompt(action,mode)
        FROM (
          SELECT e.feature, e.event,
            json_extract(e.event,'$.payload.operation') action,
            json_extract(e.event,'$.payload.mode') mode,
            json_extract(e.event,'$.payload.sender') sender,
            json_extract(e.event,'$.payload.recipient') recipient
          FROM events e JOIN (
            SELECT max(seq) latest FROM events
            WHERE instr(event,'"shift"')>0 AND json_extract(event,'$.shift')=1
            GROUP BY feature
          ) last_shift ON e.seq=last_shift.latest
        ) e
        WHERE shift_actor(action,sender,recipient)=:viewer
        """
    if discussions.available(db):
        # One current digest per thread. A new peer reply gets a new receipt identity.
        sql += """
        UNION ALL SELECT 'following',t.feature,item_id('reply',m.id),m.created,t.task,m.id,m.author,t.title
        FROM (
            SELECT root FROM messages WHERE author=:viewer
            UNION SELECT root FROM subscriptions WHERE viewer=:viewer AND mode='follow'
        ) participating
        JOIN messages t ON t.id=participating.root
        LEFT JOIN subscriptions p ON p.root=t.id AND p.viewer=:viewer
        JOIN messages m ON m.rowid=(
            SELECT x.rowid FROM messages x WHERE x.root=t.id AND x.parent IS NOT NULL
            AND x.author<>:viewer ORDER BY x.rowid DESC LIMIT 1)
        WHERE t.parent IS NULL AND coalesce(p.mode,'reset')<>'mute'
        """
    return sql


def query(db, viewer, now, mode="all", page=1, target=None):
    require(type(page) is int and 1 <= page <= 1000000, "Choose a positive inbox page.")
    filters = {
        "all": "1",
        "unread": "seen=0 AND until<=:now",
        "snoozed": "until>:now",
        "needs-you": "category='needs-you'",
    }
    require(isinstance(mode, str) and mode in filters, "Unknown inbox filter.")
    from .shifts import elapsed, next_actor, prompt

    db.create_function("shift_actor", 3, next_actor)

    db.create_function("shift_prompt", 2, prompt)
    db.create_function("mine", 1, lambda name: name.casefold() == viewer.casefold())
    db.create_function("item_id", -1, digest)
    state = "SELECT a.*,0 seen,0 until FROM alerts a"
    if available(db):
        state = """SELECT a.*,coalesce(r.seen,0) seen,coalesce(r.until,0) until
        FROM alerts a LEFT JOIN inbox_receipts r ON a.id=r.item AND r.viewer=:viewer"""
    base = f"WITH alerts AS ({sources(db)}), items AS ({state}) "
    args = dict(viewer=viewer, now=now, offset=(page - 1) * PAGE, limit=PAGE + 1, target=target)
    if target is not None:
        return db.execute(base + "SELECT 1 FROM items WHERE id=:target", args).fetchone()
    prefs = profile(db, viewer, now)
    unread = db.execute(base + "SELECT count(*) FROM items WHERE seen=0 AND until<=:now", args).fetchone()[
        0
    ]
    rows = db.execute(
        base
        + f"""SELECT * FROM items WHERE {filters[mode]}
        ORDER BY category DESC,at DESC,id LIMIT :limit OFFSET :offset""",
        args,
    ).fetchall()
    zone = ZoneInfo(prefs["zone"])

    def local_time(at):
        # Abbreviations such as PST can mean Manila or the Pacific coast.
        stamp = datetime.fromtimestamp(at, zone).strftime("%b %d, %H:%M UTC%z")
        return stamp[:-2] + ":" + stamp[-2:]

    items = []
    for category, key, uid, at, task, message, author, subject, seen, until in rows[:PAGE]:
        shift = message is None and task is None
        target_fields = {"shift": 1} if shift else {"task": task}
        link = (
            discussions.link(message)
            if message
            else "#" + urlencode(dict(view="work", issue=key, **target_fields))
        )
        items.append(
            dict(
                id=uid,
                category=category,
                key=key,
                at=at,
                local_at=local_time(at),
                local_until=local_time(until) if until > now else None,
                task=task,
                message=message,
                author=author,
                subject=subject,
                read=bool(seen),
                until=until if until > now else None,
                link=link,
                **({"shift": True, "action_seconds": elapsed(at, now)} if shift else {}),
            )
        )
    return dict(
        profile=prefs,
        items=items,
        unread=unread,
        alerts=0 if prefs["quiet_now"] else unread,
        page=page,
        more=len(rows) > PAGE,
    )


def update(db, viewer, now, payload):
    require(isinstance(payload, dict), "Expected personal preferences.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        ensure(db)
        op = payload.get("op")
        if op == "profile":
            save(db, viewer, now, payload)
            return
        uid = payload.get("id")
        require(
            op in ("read", "unread", "snooze")
            and isinstance(uid, str)
            and len(uid) == 64
            and query(db, viewer, now, target=uid),
            "This notification is no longer current.",
        )
        minutes = payload.get("minutes")
        if op == "snooze":
            minutes = 60 if minutes is None else minutes
            require(type(minutes) is int and 1 <= minutes <= 10080, "Snooze for 1 to 10080 minutes.")
        else:
            require(minutes is None, "Minutes apply only to snooze.")
        db.execute(
            "INSERT OR REPLACE INTO inbox_receipts VALUES(?,?,?,?)",
            (viewer, uid, int(op == "read"), now + minutes * 60 if minutes else 0),
        )


def command(store, action, opts, as_json):
    from .shifts import age

    viewer = opts["user"]
    db, now = store.db, store.clock()
    if opts.get("preview"):
        require(opts["photo"] is not None or opts["gravatar"], "Choose --photo or --gravatar to preview.")
        png = photos.candidate(store, viewer, opts)
        if as_json:
            print(json.dumps(photos.preview(png)))
        else:
            print(photos.terminal_preview(png))
        return
    if writing(action, opts):
        if action == "profile":
            if opts["photo"] is not None or opts["gravatar"] or opts["remove_photo"]:
                png = photos.candidate(store, viewer, opts)
                photos.replace(store, viewer, opts["revision"], png)
            else:
                update(db, viewer, now, dict(opts, op="profile"))
        else:
            ops = [op for op in ("read", "unread", "snooze") if opts[op]]
            require(ops, "Choose a notification to snooze.")
            update(db, viewer, now, dict(op=ops[0], id=opts[ops[0]], minutes=opts["minutes"]))
    db.execute("BEGIN")
    result = (
        profile(db, viewer, now)
        if action == "profile"
        else query(db, viewer, now, opts["filter"], opts["page"])
    )
    if action == "profile":
        result["photo_mode"] = photos.mode(store.workspace)
    if as_json:
        print(json.dumps(result))
        return
    if action == "profile":
        print(
            result["initials"], result["name"] or viewer, result["role"], "· revision", result["revision"]
        )
        if result.get("has_photo"):
            print("Photo saved ·", result["photo_mode"])
        print(result["zone"], "· quiet hours", result["quiet"] or "off")
        return
    print(
        "Inbox ·",
        result["unread"],
        "unread · page",
        result["page"],
        "· Quiet hours" if result["profile"]["quiet_now"] else "",
    )
    for item in result["items"]:
        print(
            "Needs you" if item["category"] == "needs-you" else "Following",
            item["key"],
            "·",
            item["author"],
            item["local_at"],
            "·",
            item["subject"],
            *(
                [f"· Action open {age(item['action_seconds'])} · dailies shift {item['key']}"]
                if item.get("shift")
                else []
            ),
        )
        print(
            "Snoozed until " + item["local_until"]
            if item["until"]
            else "Read"
            if item["read"]
            else "Unread",
            item["id"],
            item["link"],
        )
