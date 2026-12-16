"""Versioned attachment budgets. Re-evaluate inside the transaction before saving."""

import shutil
from pathlib import Path

from . import policy, rollouts
from .tracker import require

MIB = 1024**2
DEFAULT = dict(
    enabled=True, max_file_mib=10, max_revisions=50, max_issue_mib=500, reserve_mib=0, warn_percent=80
)
BOUNDS = dict(
    max_file_mib=(1, 64),
    max_revisions=(1, 200),
    max_issue_mib=(1, 12800),
    max_project_mib=(1, 2**32),
    reserve_mib=(0, 2**32),
    warn_percent=(1, 100),
)


def validate(settings):
    policy.check(
        isinstance(settings, dict) and not settings.keys() - (DEFAULT.keys() | BOUNDS.keys()),
        "Unknown attachment limit.",
    )
    values = DEFAULT | settings
    policy.check(type(values["enabled"]) is bool, "attachments.enabled must be true or false.")
    for name, (low, high) in BOUNDS.items():
        if name not in values:
            continue
        policy.check(
            type(values[name]) is int and low <= values[name] <= high,
            f"Choose an integer from {low} to {high} for attachments.{name}.",
        )


def baseline(required, candidate):
    values = DEFAULT | candidate
    for name, value in required.items():
        ok = values[name] >= value if name == "reserve_mib" else name in values and values[name] <= value
        policy.check(ok, f"Attachment baseline would be weakened: {name}.")


def project_usage(db, project, cap, warn):
    """Count retained local payloads in a single snapshot, never reading file bodies."""
    tables = [
        name
        for (name,) in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('attachments','file_blobs')"
        )
    ]
    if tables:
        # Check one indexed plan event per owner. An incorrect project in the
        # derived index would otherwise hide every retained file on that issue.
        owners = " UNION ".join(f"SELECT DISTINCT feature FROM {table}" for table in tables)
        unknown = db.execute(
            f"""SELECT 1 FROM ({owners}) AS owners
                LEFT JOIN summaries USING(feature)
                WHERE summaries.project IS NULL OR summaries.project=''
                   OR summaries.project IS NOT (
                       SELECT CASE WHEN json_extract(event,'$.kind')='plan'
                                   THEN json_extract(event,'$.project') END
                       FROM events WHERE feature=owners.feature ORDER BY seq LIMIT 1
                   ) LIMIT 1"""
        ).fetchone()
        require(
            unknown is None,
            "Project attachment usage unknown. Restore the issue summary from history before saving.",
        )
    stored = 0
    for table in tables:
        # Each inline legacy copy costs bytes. Pooled revisions hold an empty
        # placeholder and share one row per issue and digest in file_blobs.
        stored += db.execute(
            f"""SELECT coalesce(sum(length(content)),0) FROM {table}
                WHERE feature IN (SELECT feature FROM summaries WHERE project=?)""",
            (project,),
        ).fetchone()[0]
    limit = cap * MIB
    return dict(
        stored_bytes=stored,
        limit_bytes=limit,
        remaining_bytes=max(0, limit - stored),
        over_bytes=max(0, stored - limit),
        warning=stored * 100 >= limit * warn,
    )


def effective(db, feature, now, *, measure=True):
    binding = rollouts.current(db, feature.project)
    settings = feature.profile
    source = "Plan" if "attachments" in settings else "Defaults"
    hold = None
    if binding:
        # Delivery exceptions on an old plan must not override today's storage limits.
        body = binding["package"]["body"]
        settings = body["rules"]
        source = f"Rollout {body['rollout']}"
        hold = binding["hold"] or ("Policy expired" if now >= body["expires"] else None)
    rules = dict(DEFAULT | settings.get("attachments", {}), source=source, hold=hold)
    if measure and "max_project_mib" in rules:
        rules["project_usage"] = project_usage(
            db, feature.project, rules["max_project_mib"], rules["warn_percent"]
        )
    return rules


def summary(rules, items):
    stored = sum(item["stored_bytes"] for item in items)
    pending = sum(item["status"] == "candidate" for item in items)
    percent = max(
        100 * (len(items) + pending) // rules["max_revisions"],
        100 * stored // (rules["max_issue_mib"] * MIB),
    )
    return dict(
        rules,
        stored_bytes=stored,
        revisions=len(items),
        reserved_slots=pending,
        percent=percent,
        warning=percent >= rules["warn_percent"],
    )


def check(db, rules, items, size, shared, *, candidate=False, resolve=False, reserve=0):
    require(rules["enabled"] and not rules["hold"], "New attachments paused by project policy.")
    require(size <= rules["max_file_mib"] * MIB, "File exceeds the attachment size limit.")
    report = summary(rules, items)
    count = len(items) + 1 + report["reserved_slots"] + int(candidate) - int(resolve)
    require(
        count <= rules["max_revisions"],
        "Revision limit reached. One slot is reserved per unresolved candidate.",
    )
    extra = 0 if shared else size
    require(report["stored_bytes"] + extra <= rules["max_issue_mib"] * MIB, "Issue storage limit reached.")
    if "max_project_mib" in rules:
        budget = rules["project_usage"]
        require(
            budget["stored_bytes"] + extra <= budget["limit_bytes"],
            "Project attachment limit exceeded on this device. Check --limits before retrying.",
        )
    file = db.execute("PRAGMA database_list").fetchone()[2]
    floor = max(reserve, rules["reserve_mib"])
    if file:
        estimate = 2 * extra + MIB
        require(
            shutil.disk_usage(Path(file).parent).free >= estimate + floor * MIB,
            "Insufficient free space for the copy, journal and chosen reserve.",
        )
    return dict(file_bytes=size, additional_bytes=extra, reserve_mib=floor)
