"""One explicit Bitbucket Cloud PR, with bounded reads pinned to its commits."""

import json
import os
import re
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from . import policy
from .bitbucket_dc_evidence import MAX_RESPONSE, NoRedirect
from .repository_evidence import MAX_CHECKS, is_repository, validate
from .tracker import require

API = "https://api.bitbucket.org/2.0/repositories/"
SLUG = re.compile(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+")
HASH = re.compile(r"[0-9a-f]{40}")
BUILD = {"SUCCESSFUL": "passed", "FAILED": "failed", "INPROGRESS": "pending", "STOPPED": "stopped"}
STATES = {"MERGED": "merged", "DECLINED": "declined", "SUPERSEDED": "superseded"}


class Cloud:
    def __init__(self):
        token = os.getenv("DAILIES_BITBUCKET_CLOUD_TOKEN")
        require(not token or re.fullmatch(r"[!-~]+", token), "Expected one Bitbucket Cloud access token.")
        self.headers = {"Accept": "application/json"}
        if token:
            self.headers["Authorization"] = "Bearer " + token
        self.opener = build_opener(NoRedirect())

    def get(self, path, **params):
        query = "?" + urlencode(params) if params else ""
        request = Request(API + path + query, headers=self.headers, method="GET")
        try:
            with self.opener.open(request, timeout=7) as response:
                raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                return {}
            data = json.loads(raw)
        except (HTTPException, OSError, ValueError, RecursionError):
            return {}
        return data if isinstance(data, dict) else {}


def field(raw, key):
    return raw.get(key) if isinstance(raw, dict) else None


def valid_slug(slug):
    return isinstance(slug, str) and SLUG.fullmatch(slug) and is_repository("bitbucket.org/" + slug)


def branch(raw, get, expected=None):
    slug = field(field(raw, "repository"), "full_name")
    name = field(field(raw, "branch"), "name")
    sha = field(field(raw, "commit"), "hash")
    if not (
        valid_slug(slug)
        and (expected is None or slug.lower() == expected)
        and policy.label(name)
        and len(name) <= 240
        and isinstance(sha, str)
        and re.fullmatch(r"[0-9a-f]{7,40}", sha)
    ):
        return None
    slug = slug.lower()
    if len(sha) < 40:
        full = field(get(f"{slug}/commit/{sha}", fields="hash"), "hash")
        if not (isinstance(full, str) and HASH.fullmatch(full) and full.startswith(sha)):
            return None
        sha = full
    return {"repository": "bitbucket.org/" + slug, "branch": name, "commit": sha}


def complete(raw, limit):
    """No server-supplied pagination URLs. Only accept a complete first page."""
    rows = field(raw, "values")
    if not isinstance(rows, list):
        return None
    size = raw.get("size", len(rows))
    page = raw.get("page", 1)
    if (
        len(rows) > limit
        or "next" in raw
        or "previous" in raw
        or type(size) is not int
        or size != len(rows)
        or type(page) is not int
        or page != 1
    ):
        return None
    return rows


def commits(get, slug, include, exclude):
    rows = complete(
        get(
            f"{slug}/commits",
            include=include,
            exclude=exclude,
            pagelen=100,
            fields="values.hash,next,previous,size,page",
        ),
        100,
    )
    if rows is None:
        return None
    seen = set()
    for row in rows:
        sha = field(row, "hash")
        if not (isinstance(sha, str) and HASH.fullmatch(sha)) or sha == exclude or sha in seen:
            return None
        seen.add(sha)
    return seen if not seen or include in seen else None


def comparison(get, slug, head, base):
    if head == base:
        return dict(head=head, target=base, ahead=0, behind=0)
    ahead = commits(get, slug, head, base)
    behind = commits(get, slug, base, head)
    if ahead is None or behind is None or not (ahead or behind) or ahead & behind:
        return None
    return dict(head=head, target=base, ahead=len(ahead), behind=len(behind))


def checks(get, slug, head):
    rows = complete(
        get(
            f"{slug}/commit/{head}/statuses",
            pagelen=MAX_CHECKS,
            fields="values.key,values.state,values.commit.hash,next,previous,size,page",
        ),
        MAX_CHECKS,
    )
    result = {}
    for row in rows or []:
        name = field(row, "key")
        state = field(row, "state")
        if not (
            policy.label(name)
            and len(name) <= 160
            and name not in result
            and isinstance(state, str)
            and state in BUILD
            and ("commit" not in row or field(row["commit"], "hash") == head)
        ):
            return []
        result[name] = dict(name=name, state=BUILD[state], head=head)
    return list(result.values())


def refresh(ref, now):
    slug, _, number = ref.partition("#")
    require(
        valid_slug(slug) and re.fullmatch(r"[1-9][0-9]{0,9}", number) and int(number) < 2**31,
        "Expected Bitbucket Cloud pull request as WORKSPACE/REPOSITORY#NUMBER.",
    )
    slug = slug.lower()
    doc = dict(
        version=1,
        provider="bitbucket-cloud",
        repository="bitbucket.org/" + slug,
        number=int(number),
        observed_at=datetime.fromtimestamp(now, timezone.utc).isoformat(),
        availability="partial",
    )
    get = Cloud().get
    pr = get(
        f"{slug}/pullrequests/{number}",
        fields="id,state,draft,source.repository.full_name,source.branch.name,source.commit.hash,destination.repository.full_name,destination.branch.name,destination.commit.hash",
    )
    if type(pr.get("id")) is not int or pr["id"] != int(number):
        return validate(doc, now)
    target = branch(pr.get("destination"), get, slug)
    source = target and branch(pr.get("source"), get)
    if not source:
        return validate(doc, now)
    doc.update(availability="available", head=source, target=target)
    state = pr.get("state")
    if state == "OPEN" and type(pr.get("draft")) is bool:
        doc["pr_state"] = "draft" if pr["draft"] else "open"
    elif isinstance(state, str) and state in STATES:
        doc["pr_state"] = STATES[state]
    head, base = source["commit"], target["commit"]
    source_slug = source["repository"].removeprefix("bitbucket.org/")
    doc["checks"] = checks(get, source_slug, head)
    if source_slug == slug:
        counts = comparison(get, slug, head, base)
        if counts:
            doc["comparison"] = counts
    return validate(doc, now)
