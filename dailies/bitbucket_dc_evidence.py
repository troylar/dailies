"""Explicit Bitbucket Data Center observations against a configured HTTPS instance."""

import json
import os
import re
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.error import URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import policy
from .repository_evidence import MAX_CHECKS, is_commit, is_repository, validate
from .tracker import Error, require

PART = re.compile(r"[A-Za-z0-9_.~-]+")
HOST = re.compile(r"[A-Za-z0-9.-]+")
PR_VERSION = re.compile(r"[1-9][0-9]{0,9}")
COMPARE_LIMIT = 100
COMPARE_PAGES = 3
MAX_RESPONSE = 1024 * 1024
PR_STATES = {"OPEN": "open", "MERGED": "merged", "DECLINED": "declined", "SUPERSEDED": "superseded"}
BUILD_STATES = {
    "SUCCESSFUL": "passed",
    "FAILED": "failed",
    "INPROGRESS": "pending",
    "CANCELLED": "stopped",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def is_part(value):
    return isinstance(value, str) and value not in (".", "..") and PART.fullmatch(value)


def instance_url(value):
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise Error("Expected a valid HTTPS URL in DAILIES_BITBUCKET_DC_URL.") from exc
    host = parsed.hostname
    path = parsed.path.rstrip("/")
    require(
        parsed.scheme == "https"
        and host
        and HOST.fullmatch(host)
        and parsed.username is None
        and parsed.password is None
        and not parsed.query
        and not parsed.fragment
        and (port is None or 0 < port <= 65535)
        and all(is_part(part) for part in path.split("/")[1:]),
        "Set DAILIES_BITBUCKET_DC_URL to an HTTPS instance URL without credentials, query or fragment.",
    )
    site = host + (f":{port}" if port and port != 443 else "") + path
    return "https://" + site, site


class DataCenter:
    def __init__(self, base, token):
        self.base = base
        self.opener = build_opener(NoRedirect())
        require(
            not token or bool(re.fullmatch(r"[!-~]+", token)), "Expected a single Data Center access token."
        )
        self.headers = {"Accept": "application/json"}
        if token:
            self.headers["Authorization"] = "Bearer " + token

    def get(self, endpoint, **params):
        require(endpoint.startswith("/rest/"), "Invalid Data Center API path.")
        query = "?" + urlencode(params) if params else ""
        request = Request(self.base + endpoint + query, headers=self.headers, method="GET")
        try:
            with self.opener.open(request, timeout=7) as response:
                raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                return None
            data = json.loads(raw)
        except (HTTPException, URLError, OSError, ValueError, RecursionError):
            return None
        return data if isinstance(data, dict) else None


def branch(raw, site):
    if not isinstance(raw, dict):
        return None
    repository = raw.get("repository")
    project = repository.get("project") if isinstance(repository, dict) else None
    owner = project.get("key") if isinstance(project, dict) else None
    slug = repository.get("slug") if isinstance(repository, dict) else None
    ref, commit = raw.get("id"), raw.get("latestCommit")
    if not (
        is_part(owner)
        and is_part(slug)
        and isinstance(ref, str)
        and ref.startswith("refs/heads/")
        and is_commit(commit)
    ):
        return None
    name = ref[len("refs/heads/") :]
    identity = f"{site}/{owner}/{slug}"
    if not (policy.label(name) and len(name) <= 240 and is_repository(identity, data_center=True)):
        return None
    return {"repository": identity, "branch": name, "commit": commit}


def valid_page(data, start, limit):
    return (
        data is not None
        and isinstance(data.get("values"), list)
        and type(data.get("isLastPage")) is bool
        and type(data.get("start")) is int
        and data["start"] == start
        and type(data.get("size")) is int
        and data["size"] == len(data["values"]) <= limit
    )


def unique_commits(call, prefix, from_commit, to_commit):
    seen = set()
    start = 0
    for _ in range(COMPARE_PAGES):
        page = call(
            prefix + "/compare/commits",
            **{"from": from_commit, "to": to_commit, "start": start, "limit": COMPARE_LIMIT},
        )
        if not valid_page(page, start, COMPARE_LIMIT):
            return None
        for row in page["values"]:
            commit = row.get("id") if isinstance(row, dict) else None
            if not is_commit(commit) or commit in seen:
                return None
            seen.add(commit)
        if page["isLastPage"]:
            return len(seen)
        following = page.get("nextPageStart")
        if type(following) is not int or not start < following < 2**31:
            return None
        start = following
    return None


def build_statuses(data, branch_info):
    if not valid_page(data, 0, MAX_CHECKS) or not data["isLastPage"]:
        return []
    _, project, repo = branch_info["repository"].rsplit("/", 2)
    current = {}
    duplicates = set()
    for build in data["values"]:
        if not isinstance(build, dict):
            return []
        if build.get("projectKey", project) != project or build.get("repositorySlug", repo) != repo:
            continue
        name, state = build.get("key"), build.get("state")
        if not (
            policy.label(name) and len(name) <= 160 and isinstance(state, str) and state in BUILD_STATES
        ):
            return []
        if name in current:
            duplicates.add(name)
        current[name] = {"name": name, "head": branch_info["commit"], "state": BUILD_STATES[state]}
    return [entry for name, entry in current.items() if name not in duplicates]


def refresh(ref, now, request=None, environment=None):
    environment = os.environ if environment is None else environment
    base_url, site = instance_url(environment.get("DAILIES_BITBUCKET_DC_URL", ""))
    path, separator, pr = ref.rpartition("#")
    parts = path.split("/")
    require(
        separator and len(parts) == 2 and all(map(is_part, parts)) and PR_VERSION.fullmatch(pr),
        "Expected Data Center pull request as PROJECT/REPOSITORY#NUMBER.",
    )
    owner, repo = parts
    number = int(pr)
    identity = f"{site}/{owner}/{repo}"
    require(
        is_repository(identity, data_center=True) and number < 2**31,
        "Invalid Data Center pull request identity.",
    )
    call = request or DataCenter(base_url, environment.get("DAILIES_BITBUCKET_DC_TOKEN", "")).get
    document = {
        "version": 1,
        "provider": "bitbucket-data-center",
        "repository": identity,
        "number": number,
        "observed_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "availability": "partial",
    }
    prefix = f"/rest/api/latest/projects/{quote(owner, safe='')}/repos/{quote(repo, safe='')}"
    report = call(f"{prefix}/pull-requests/{number}")
    if not report or report.get("id") != number:
        return validate(document, now)
    head, target = branch(report.get("fromRef"), site), branch(report.get("toRef"), site)
    if not head or not target or target["repository"] != identity:
        return validate(document, now)
    document.update(availability="available", head=head, target=target)
    state = report.get("state")
    if isinstance(state, str) and state in PR_STATES:
        document["pr_state"] = PR_STATES[state]
    sha, base = head["commit"], target["commit"]
    builds = call(f"/rest/build-status/latest/commits/{sha}", start=0, limit=MAX_CHECKS)
    document["checks"] = build_statuses(builds, head)
    if sha == base:
        ahead = behind = 0
    elif head["repository"] == target["repository"]:
        ahead = unique_commits(call, prefix, sha, base)
        behind = unique_commits(call, prefix, base, sha) if ahead is not None else None
    else:
        ahead = behind = None
    if ahead is not None and behind is not None:
        document["comparison"] = {"head": sha, "target": base, "ahead": ahead, "behind": behind}
    return validate(document, now)
