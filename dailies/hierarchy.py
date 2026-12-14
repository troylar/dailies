"""Read and edit a forest of local issues with externally linked feature records."""

import json

from .tracker import require

PARENT = "json_extract(body, '$.parent')"
ROLLUP = f"""
    WITH RECURSIVE subtree(key) AS (
        SELECT ?
        UNION
        SELECT summaries.feature
        FROM subtree JOIN summaries ON {PARENT} = subtree.key
    )
    SELECT count(*), coalesce(sum(json_extract(body, '$.done')), 0),
           coalesce(sum(json_extract(body, '$.total')), 0)
    FROM subtree JOIN summaries ON summaries.feature = subtree.key
"""


def validate_parent(db, key, parent):
    if parent is None:
        return
    require(
        db.execute("SELECT 1 FROM summaries WHERE feature=?", (parent,)).fetchone(),
        f"Unknown parent {parent}. Create or link it with dailies plan.",
    )
    ancestors = f"""
        WITH RECURSIVE ancestors(key) AS (
            SELECT ?
            UNION
            SELECT {PARENT}
            FROM ancestors JOIN summaries ON summaries.feature = ancestors.key
        )
        SELECT 1 FROM ancestors WHERE key=? LIMIT 1
    """
    require(not db.execute(ancestors, (parent, key)).fetchone(), "That link would create a cycle.")


def read(store, key, limit=24, offset=0):
    require(
        1 <= limit <= 100 and 0 <= offset <= 10**7, "Use a hierarchy limit of 1–100 and a valid offset."
    )
    db = store.db
    result = db.execute("SELECT body FROM summaries WHERE feature=?", (key,)).fetchone()
    require(result, f"Unknown feature {key}. Run dailies list.")
    row = json.loads(result[0])
    parent = row.get("parent")
    child_count = db.execute(f"SELECT count(*) FROM summaries WHERE {PARENT}=?", (key,)).fetchone()[0]
    if child_count:
        members, done, total = db.execute(ROLLUP, (key,)).fetchone()
    else:
        members, done, total = 1, row["done"], row["total"]

    def node(body):
        info = json.loads(body)
        return {name: info[name] for name in ("key", "project", "title", "done", "total")}

    direct_parent = None
    if parent:
        body = db.execute("SELECT body FROM summaries WHERE feature=?", (parent,)).fetchone()[0]
        direct_parent = node(body)
    children = []
    for body, done_count, total_count, member_count in db.execute(
        f"""
        WITH RECURSIVE direct(feature, body) AS (
            SELECT feature, body FROM summaries WHERE {PARENT}=?
            ORDER BY feature LIMIT ? OFFSET ?
        ), subtree(root, key) AS (
            SELECT feature, feature FROM direct
            UNION
            SELECT subtree.root, summaries.feature
            FROM subtree JOIN summaries ON {PARENT}=subtree.key
        )
        SELECT direct.body, coalesce(sum(json_extract(s.body, '$.done')), 0),
               coalesce(sum(json_extract(s.body, '$.total')), 0), count(*)
        FROM subtree JOIN summaries AS s ON s.feature=subtree.key
                     JOIN direct ON direct.feature=subtree.root
        GROUP BY subtree.root ORDER BY subtree.root
        """,
        (key, limit, offset),
    ):
        children.append(dict(node(body), done=done_count, total=total_count, has_children=member_count > 1))
    return dict(
        key=key,
        parent=direct_parent,
        child_count=child_count,
        children=children,
        descendants=members - 1,
        done=done,
        total=total,
        left=total - done,
        refs=row["refs"][:24],
        offset=offset,
        limit=limit,
    )


def command(store, key, actor, user, as_json, *, parent, detach, limit, offset):
    require(
        1 <= limit <= 100 and 0 <= offset <= 10**7, "Use a hierarchy limit of 1–100 and a valid offset."
    )
    if parent or detach:
        store.write(key, "parent", actor, user=user, parent=parent)
    with store.db:
        store.db.execute("BEGIN")
        data = read(store, key, limit=limit, offset=offset)
    if as_json:
        print(json.dumps(data))
        return 0
    print(
        f"{key} · {data['done']} of {data['total']} tasks complete · {data['descendants']} descendant issues"
    )
    if data["parent"]:
        print("Parent", data["parent"]["key"], data["parent"]["title"])
    for child in data["children"]:
        print(" ", child["key"], child["title"], "(contains work)" if child["has_children"] else "")
    return 0
