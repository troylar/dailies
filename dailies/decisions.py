"""Issue decisions keep withdrawable text separate from the append-only audit trail."""

import json
import uuid
from datetime import datetime
from urllib.parse import urlencode

from .tracker import require

TOPIC = "dailies.decision.v1"
PAGE = 30


def available(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='decisions'").fetchone()


def ensure_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS decisions(
        id TEXT PRIMARY KEY,feature TEXT NOT NULL,created REAL NOT NULL,actor TEXT NOT NULL,
        origin TEXT,body TEXT,previous TEXT UNIQUE)""")
    db.execute("CREATE INDEX IF NOT EXISTS decision_issue ON decisions(feature,created)")


def change(db, key, at, actor, origin, *, add=None, supersede=None, redact=None, **_):
    """Caller holds the same write transaction as the matching metadata event."""
    require(bool(add) != bool(redact) and (not supersede or add), "Choose one decision operation.")
    ensure_table(db)
    if redact:
        result = db.execute(
            "UPDATE decisions SET body=NULL WHERE feature=? AND id=? AND body IS NOT NULL", (key, redact)
        )
        require(result.rowcount == 1, "Decision missing or already withdrawn.")
        return dict(action="redacted", decision=redact)
    require(add.isprintable() and add.strip() and len(add) <= 2000, "Use 1–2000 printable characters.")
    if supersede:
        require(
            db.execute(
                """SELECT 1 FROM decisions WHERE feature=? AND id=? AND body IS NOT NULL
                    AND NOT EXISTS (SELECT 1 FROM decisions WHERE previous=?)""",
                (key, supersede, supersede),
            ).fetchone(),
            "Choose a current decision on this issue.",
        )
    uid = uuid.uuid4().hex
    db.execute(
        "INSERT INTO decisions VALUES (?,?,?,?,?,?,?)",
        (uid, key, at, actor, origin, add.strip(), supersede),
    )
    return dict(action="superseded" if supersede else "added", decision=uid, previous=supersede)


def link(key, uid=None):
    params = dict(view="work", issue=key)
    if uid:
        params["decision"] = uid
    return "#" + urlencode(params)


def search(db, term="", *, project="", key="", uid="", page=0):
    """Page only matching local records. No persistent snippets or free-text index."""
    require(0 <= page < 10**6 and len(term) <= 256, "Invalid search page or query.")
    require(term.strip() or key or uid, "Enter a search term or select an issue.")
    query = term.strip().casefold()
    db.create_function("fold", 1, str.casefold)
    args = dict(q=query, project=project, key=key, uid=uid, offset=page * PAGE, limit=PAGE + 1)
    parts = []
    if not key and not uid:
        parts.append("""SELECT s.feature AS feature,s.project,NULL AS id,json_extract(s.body,'$.title') AS content,
            coalesce(json_extract(s.body,'$.change_at'),json_extract(s.body,'$.updated')) AS stamp,
            NULL AS actor,NULL AS origin,NULL AS previous,NULL AS replacement,
            CASE WHEN fold(s.feature)=:q THEN 0 ELSE 2 END AS priority
            FROM summaries s WHERE (:project='' OR s.project=:project) AND (
            instr(fold(s.feature),:q) OR instr(fold(json_extract(s.body,'$.title')),:q)
            OR instr(fold(s.project),:q)
            OR EXISTS(SELECT 1 FROM json_each(s.body,'$.refs') WHERE instr(fold(value),:q))
            OR EXISTS(SELECT 1 FROM json_each(s.body,'$.prs')
                WHERE instr(fold(json_extract(value,'$.ref')),:q)
                OR instr(fold(coalesce(json_extract(value,'$.title'),'')),:q))
            OR EXISTS(SELECT 1 FROM json_each(s.body,'$.users') WHERE instr(fold(value),:q)))""")
    if available(db):
        parts.append("""SELECT d.feature AS feature,s.project,d.id AS id,d.body AS content,d.created AS stamp,
            d.actor,d.origin,d.previous,n.id AS replacement,
            CASE WHEN d.id=:q THEN 0 WHEN n.id IS NULL THEN 1 ELSE 3 END AS priority
            FROM decisions d JOIN summaries s ON s.feature=d.feature
            LEFT JOIN decisions n ON n.previous=d.id
            WHERE (:project='' OR s.project=:project) AND (:key='' OR d.feature=:key)
            AND (:uid='' OR d.id=:uid)
            AND (:q='' OR d.id=:q OR (d.body IS NOT NULL AND instr(fold(d.body),:q)))""")
    rows = []
    if parts:
        cursor = db.execute(
            " UNION ALL ".join(parts)
            + " ORDER BY priority,stamp DESC,feature,id LIMIT :limit OFFSET :offset",
            args,
        )
        for feature, scope, decision, body, stamp, actor, origin, previous, replacement, _ in cursor:
            rows.append(
                dict(
                    key=feature,
                    project=scope,
                    id=decision,
                    text=body,
                    at=stamp,
                    actor=actor,
                    origin=origin,
                    previous=previous,
                    replacement=replacement,
                    link=link(feature, decision),
                )
            )
    return dict(items=rows[:PAGE], page=page, more=len(rows) > PAGE)


def display(report, as_json):
    if as_json:
        print(json.dumps(report, ensure_ascii=False))
        return
    for row in report["items"]:
        stamp = datetime.fromtimestamp(row["at"]).strftime("%Y-%m-%d %H:%M")
        print(
            f"{row['project']} / {row['key']} · {stamp} · {row['actor'] or 'Issue'} · {row['origin'] or 'Local'}"
        )
        print("  " + (row["text"] or "Withdrawn"))
        print("  " + row["link"])
        if row["previous"]:
            print("  Replaces " + row["previous"])
        if row["replacement"]:
            print("  Replaced by " + row["replacement"])
    if not report["items"]:
        print("No matching local records.")
    if report["more"]:
        print(f"Next page · --page {report['page'] + 2}")
