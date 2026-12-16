"""One explicit page of inbound open PRs. No workspace, cache or implicit follow-ups."""

import json
import os
from datetime import datetime, timezone
from urllib.parse import quote

from . import bitbucket_dc_evidence as dc
from . import github_evidence as github
from .repository_evidence import is_repository
from .tracker import require

LIMIT = 25
# The list response can omit the detail endpoint's merged flag.
# Keep timestamps as contradictions only, never as report content.
FIELDS = (
    'if type == "array" then {items: map(' + github.PR_FIELDS + " + {merged_at,closed_at})} else null end"
)
INVALID = "Incomplete repository response. Retry this page before comparing pull requests."
UNAVAILABLE = "Cannot read open pull requests. Check repository access and retry this page."


def github_page(slug: str, page: int) -> tuple[str, list[dict], int | None]:
    require(1 <= page <= 2**31 - 1, "Use a positive GitHub page number.")
    identity = "github.com/" + slug.lower()
    require(
        slug.isascii() and github.REFERENCE.fullmatch(slug + "#1") and is_repository(identity),
        "Expected GitHub repository OWNER/REPOSITORY.",
    )
    data = github.get(
        f"repos/{slug}/pulls?state=open&sort=created&direction=desc&per_page={LIMIT}&page={page}",
        FIELDS,
    )
    require(data is not None, UNAVAILABLE)
    rows = data.get("items")
    require(isinstance(rows, list) and len(rows) <= LIMIT, INVALID)
    require(len(rows) < LIMIT or page < 2**31 - 1, INVALID)
    return identity, rows, page + 1 if len(rows) == LIMIT else None


def data_center_page(slug: str, start: int) -> tuple[str, list[dict], int | None]:
    require(0 <= start < 2**31, "Use a nonnegative Data Center start position.")
    parts = slug.split("/")
    require(len(parts) == 2 and all(map(dc.is_part, parts)), "Expected Data Center PROJECT/REPOSITORY.")
    base, site = dc.instance_url(os.environ.get("DAILIES_BITBUCKET_DC_URL", ""))
    identity = f"{site}/{slug}"
    require(is_repository(identity, data_center=True), "Invalid Data Center repository.")
    project, repo = (quote(part, safe="") for part in parts)
    data = dc.DataCenter(base, os.environ.get("DAILIES_BITBUCKET_DC_TOKEN", "")).get(
        f"/rest/api/latest/projects/{project}/repos/{repo}/pull-requests",
        direction="INCOMING",
        state="OPEN",
        limit=LIMIT,
        start=start,
    )
    require(data is not None, UNAVAILABLE)
    require(dc.valid_page(data, start, LIMIT), INVALID)
    following = None
    if not data["isLastPage"]:
        following = data.get("nextPageStart")
        require(type(following) is int and start < following < 2**31, INVALID)
    return identity, data["values"], following


def discover(
    *, github_slug: str | None, bitbucket_dc: str | None, page: int | None, start: int | None
) -> dict:
    """Read metadata only. A page boundary is not a snapshot of the whole repository."""
    if github_slug is not None:
        require(start is None, "--start is only for Bitbucket Data Center.")
        provider, cursor = "github", "page"
        position = 1 if page is None else page
        identity, rows, following = github_page(github_slug, position)
    else:
        require(page is None, "--page is only for GitHub.")
        require(bitbucket_dc, "Choose a repository.")
        provider, cursor = "bitbucket-data-center", "start"
        position = 0 if start is None else start
        identity, rows, following = data_center_page(bitbucket_dc, position)
    items = []
    seen = set()
    for row in rows:
        require(isinstance(row, dict), INVALID)
        if github_slug is not None:
            require(
                row.get("state") == "open"
                and (row.get("merged") is False or row.get("merged") is None)
                and row.get("merged_at") is None
                and row.get("closed_at") is None,
                INVALID,
            )
            number = row.get("number")
            head = github.branch(row.get("head"))
            target = github.branch(row.get("target"))
        else:
            require(
                row.get("state") == "OPEN"
                and row.get("open", True) is True
                and row.get("closed", False) is False
                and row.get("closedDate") is None,
                INVALID,
            )
            site = identity.rsplit("/", 2)[0]
            number = row.get("id")
            head = dc.branch(row.get("fromRef"), site)
            target = dc.branch(row.get("toRef"), site)
        require(type(number) is int and 0 < number < 2**31 and number not in seen, INVALID)
        require(target and target["repository"] == identity, INVALID)
        draft = row.get("draft")
        require(draft is None or type(draft) is bool, INVALID)
        seen.add(number)
        items.append(dict(number=number, draft=draft, head=head, target=target))
    return dict(
        schema="dailies.open-pulls.v1",
        provider=provider,
        repository=identity,
        observed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        cursor=cursor,
        position=position,
        next=following,
        items=items,
    )


def ref_text(ref: dict | None) -> str:
    if not ref:
        return "Source unknown"
    return f"{ref['repository']}:{ref['branch']} ({ref['commit'][:12]})"


def show(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
        return
    print(f"{result['repository']} · {result['observed_at']} · {result['cursor']} {result['position']}")
    if not result["items"]:
        print("No open pull requests on this page.")
    for item in result["items"]:
        state = {True: "Draft", False: "Open", None: "Open · draft unknown"}[item["draft"]]
        print(f"#{item['number']} · {state} · {ref_text(item['head'])} → {ref_text(item['target'])}")
    if result["next"] is not None:
        print(f"Check next page with --{result['cursor']} {result['next']}")
