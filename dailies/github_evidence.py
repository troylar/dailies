"""Explicit, read-only GitHub observations through the user's GitHub CLI."""

import json
import os
import re
import subprocess
from datetime import datetime, timezone

from . import policy
from .repository_evidence import MAX_CHECKS, is_commit, is_repository, validate
from .tracker import Error, require

REFERENCE = re.compile(r"([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)#([1-9][0-9]{0,9})")
PR_FIELDS = "{number, state, draft, merged, head: {repo: .head.repo.full_name, branch: .head.ref, commit: .head.sha}, target: {repo: .base.repo.full_name, branch: .base.ref, commit: .base.sha}}"
COMPARE_FIELDS = "{base: .base_commit.sha, ahead: .ahead_by, behind: .behind_by}"
CHECK_FIELDS = "{total_count, checks: [.check_runs[] | {name, head: .head_sha, status, conclusion}]}"
FAILURES = ("failure", "timed_out", "action_required", "startup_failure", "cancelled", "stale")
PENDING = ("queued", "in_progress", "waiting", "requested", "pending")


def get(endpoint, fields):
    """Filter to structured fields and keep CLI diagnostics out of the receipt."""
    args = [
        "gh",
        "api",
        "--hostname",
        "github.com",
        "--method",
        "GET",
        "-H",
        "Accept: application/vnd.github+json",
        "--jq",
        fields,
        endpoint,
    ]
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"}
    try:
        process = subprocess.run(
            args, env=env, stdin=subprocess.DEVNULL, capture_output=True, check=False, timeout=10
        )
    except FileNotFoundError as exc:
        raise Error("Install and authenticate the GitHub CLI to refresh a GitHub observation.") from exc
    except subprocess.TimeoutExpired:
        return None
    if process.returncode:
        return None
    try:
        result = json.loads(process.stdout)
    except (ValueError, UnicodeError):
        return None
    return result if isinstance(result, dict) else None


def branch(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("repo"), str):
        return None
    repository = "github.com/" + raw["repo"].lower()
    name, commit = raw.get("branch"), raw.get("commit")
    if not (is_repository(repository) and policy.label(name) and len(name) <= 240 and is_commit(commit)):
        return None
    return {"repository": repository, "branch": name, "commit": commit}


def check_state(status, conclusion):
    if status in PENDING:
        return "pending"
    if status != "completed":
        return None
    if conclusion == "success":
        return "passed"
    if conclusion in FAILURES:
        return "failed"
    if conclusion in ("neutral", "skipped"):
        return "skipped"
    return None


def check_runs(result, head):
    if not result:
        return []
    rows = result.get("checks")
    if (
        not isinstance(rows, list)
        or type(result.get("total_count")) is not int
        or result["total_count"] != len(rows)
        or len(rows) > MAX_CHECKS
    ):
        return []
    by_name = {}
    duplicate = set()
    for row in rows:
        if not isinstance(row, dict):
            return []
        if row.get("head") != head:
            continue
        name = row.get("name")
        state = check_state(row.get("status"), row.get("conclusion"))
        if not (policy.label(name) and len(name) <= 160 and state):
            return []
        if name in by_name:
            duplicate.add(name)
        by_name[name] = {"name": name, "head": head, "state": state}
    return [entry for name, entry in by_name.items() if name not in duplicate]


def refresh(ref, now, request=None):
    """Fetch the PR's recorded commits, then query only those immutable revisions."""
    match = REFERENCE.fullmatch(ref)
    require(match is not None, "Expected GitHub pull request as OWNER/REPOSITORY#NUMBER.")
    slug, number = match[1].lower(), int(match[2])
    repository = "github.com/" + slug
    require(is_repository(repository) and 0 < number < 2**31, "Invalid GitHub pull request identity.")
    call = request or get
    document = {
        "version": 1,
        "provider": "github",
        "repository": repository,
        "number": number,
        "observed_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "availability": "partial",
    }
    prefix = "repos/" + slug
    result = call(f"{prefix}/pulls/{number}", PR_FIELDS)
    if not result or result.get("number") != number:
        return validate(document, now)
    head, target = branch(result.get("head")), branch(result.get("target"))
    if not head or not target or target["repository"] != repository:
        return validate(document, now)
    document.update(availability="available", head=head, target=target)
    if result.get("state") == "open":
        document["pr_state"] = "draft" if result.get("draft") is True else "open"
    elif result.get("state") == "closed" and type(result.get("merged")) is bool:
        document["pr_state"] = "merged" if result["merged"] else "closed"
    sha, base = head["commit"], target["commit"]
    comparison = call(f"{prefix}/compare/{base}...{sha}?per_page=1", COMPARE_FIELDS)
    if (
        comparison
        and comparison.get("base") == base
        and all(
            type(comparison.get(name)) is int and 0 <= comparison[name] < 2**31
            for name in ("ahead", "behind")
        )
    ):
        document["comparison"] = {
            "head": sha,
            "target": base,
            "ahead": comparison["ahead"],
            "behind": comparison["behind"],
        }
    checks = call(f"{prefix}/commits/{sha}/check-runs?filter=latest&per_page={MAX_CHECKS}", CHECK_FIELDS)
    document["checks"] = check_runs(checks, sha)
    return validate(document, now)
