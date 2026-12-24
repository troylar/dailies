"""Live local tool activity from assistants started outside the Dailies launcher."""

import json
import re
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import quote, unquote, urlencode, urlsplit

from . import github_evidence, privacy, vault
from .tracker import IDLE, Error

COMMON_BRANCHES = frozenset({"main", "master", "trunk", "develop", "development"})
MAX_ROWS = 100
RETRY_WINDOW = 4096
# Use the same predicate in the partial index and in the reader.
PAUSE_EVENT = "json_extract(event, '$.kind') IN ('suspend','resume')"
TABLE = """
CREATE TABLE IF NOT EXISTS live_tools (
    key TEXT PRIMARY KEY, revision INTEGER NOT NULL, scope TEXT NOT NULL,
    provider TEXT NOT NULL, name TEXT NOT NULL, started REAL NOT NULL,
    finished REAL, outcome TEXT NOT NULL, branch_refs TEXT NOT NULL, issue TEXT
)
"""
PULLS = """
CREATE TABLE IF NOT EXISTS live_tool_pulls (
    attempt TEXT PRIMARY KEY, url TEXT NOT NULL, state TEXT NOT NULL
)
"""
PENDING = """
CREATE TABLE IF NOT EXISTS live_tool_pending (
    group_key TEXT PRIMARY KEY, remaining INTEGER NOT NULL, attempt TEXT
)
"""
REVISION = "COALESCE((SELECT max(revision) FROM live_tools), 0) + 1"
MATCH = """
SELECT DISTINCT feature FROM events
WHERE json_extract(event, '$.attachment.category') = 'branch'
AND json_extract(event, '$.attachment.url') IN (SELECT value FROM json_each(?))
"""


def git(directory, *args):
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", directory, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
        timeout=0.35,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def remote_parts(url: str) -> tuple[str, str, str] | None:
    """Split an SSH or HTTP(S) remote into scheme, host and repository. Drops credentials."""
    scp = re.fullmatch(r"[^@/]+@([^:/]+):(.+)", url)
    try:
        target = urlsplit(f"ssh://{scp[1]}/{scp[2]}" if scp else url)
        port = target.port
    except ValueError:
        return None
    repo = target.path.strip("/").removesuffix(".git")
    if (
        target.scheme not in ("ssh", "https", "http")
        or not target.hostname
        or not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+", repo)
        or any(part in (".", "..") for part in repo.split("/"))
    ):
        return None
    domain = target.hostname
    if target.scheme != "ssh" and port:
        domain += f":{port}"
    return target.scheme, domain, repo


def branch_urls(domain: str, repo: str, branch: str) -> list[str]:
    """List the web addresses a branch can have on its host."""
    prefixes = ["tree"]
    if domain == "bitbucket.org":
        prefixes = ["branch"]
    elif domain != "github.com":
        prefixes += ["-/tree", "browse?at=refs%2Fheads%2F"]
    return [
        f"{scheme}://{domain}/{repo}/{prefix}{'' if prefix.endswith('%2F') else '/'}"
        f"{quote(branch, safe='/' if not prefix.endswith('%2F') else '')}"
        for scheme in ("https", "http")
        for prefix in prefixes
    ]


def branch_refs(directory: str, *, for_link: bool = False) -> list[str]:
    """Only use checkout metadata. Never interpret the tool's shell command."""
    if not isinstance(directory, str) or not Path(directory).is_absolute():
        return []
    try:
        # Short refs can grow a "heads/" prefix when a tag shares the branch name.
        ref = git(directory, "symbolic-ref", "--quiet", "HEAD")
        if not ref.startswith("refs/heads/"):
            return []
        branch = ref.removeprefix("refs/heads/")
        if for_link:
            default = git(directory, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
            if (
                not default.startswith("refs/remotes/origin/")
                or default == f"refs/remotes/origin/{branch}"
                or branch.casefold() in COMMON_BRANCHES
            ):
                return []
        remote = remote_parts(git(directory, "config", "--local", "--get", "remote.origin.url"))
        if not branch or not remote:
            return []
        return branch_urls(*remote[1:], branch)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def match(db, refs, pr_url=None):
    return resolve_link(db, refs, pr_url)[0]


def resolve_link(db, refs, pr_url=None):
    """Return one issue or a reason code, without exposing candidate identities."""
    if refs == "[]" and not pr_url:
        return None, "noEvidence"
    linked = {row[0] for row in db.execute(MATCH + " LIMIT 2", (refs,))}
    if pr_url:
        slug, _, number = pr_url.removeprefix("https://github.com/").partition("/pull/")
        shorthand = slug + "#" + number
        linked.update(
            row[0]
            for row in db.execute(
                """SELECT DISTINCT feature FROM events WHERE
                   (json_extract(event, '$.attachment.category') = 'pr'
                    AND lower(json_extract(event, '$.attachment.url')) = lower(?))
                   OR (json_extract(event, '$.kind') = 'pr'
                    AND lower(json_extract(event, '$.ref')) IN (lower(?), lower(?)))
                   LIMIT 2""",
                (pr_url, pr_url, shorthand),
            )
        )
    if len(linked) == 1:
        return next(iter(linked)), None
    return None, "multiple" if linked else "noMatch"


def ensure_receipts(db):
    db.execute("CREATE TABLE IF NOT EXISTS live_tool_receipts (token TEXT PRIMARY KEY)")


def anonymous_attempt(db, item, now):
    """Pair sequential calls. A batch of overlapping calls has unknown durations."""
    group = item["key"]
    # Timestamped retransmissions must not increment or drain a pending group.
    # Only keep opaque fingerprints, bounded independently of event history.
    if item["token"]:
        ensure_receipts(db)
        if not db.execute("INSERT OR IGNORE INTO live_tool_receipts VALUES (?)", (item["token"],)).rowcount:
            return None
        db.execute("DELETE FROM live_tool_receipts WHERE rowid <= last_insert_rowid() - ?", (RETRY_WINDOW,))
    pending = db.execute(
        "SELECT remaining, attempt FROM live_tool_pending WHERE group_key=?", (group,)
    ).fetchone()
    if item["outcome"] == "running":
        if pending is None:
            attempt = uuid.uuid4().hex
            db.execute("INSERT INTO live_tool_pending VALUES (?, 1, ?)", (group, attempt))
            return attempt
        count, attempt = pending
        if attempt is not None:
            db.execute(
                f"""UPDATE live_tools SET revision = {REVISION}, finished = ?, outcome = 'uncertain'
                    WHERE key = ?""",
                (now, attempt),
            )
        db.execute(
            "UPDATE live_tool_pending SET remaining=?, attempt=NULL WHERE group_key=?",
            (count + 1, group),
        )
        return None
    if pending is None:
        return None
    count, attempt = pending
    if count == 1:
        db.execute("DELETE FROM live_tool_pending WHERE group_key=?", (group,))
        return attempt
    db.execute("UPDATE live_tool_pending SET remaining=remaining-1 WHERE group_key=?", (group,))
    return None


def ensure_tables(db):
    db.execute(TABLE)
    db.execute(PENDING)
    db.execute(PULLS)
    db.execute(
        """CREATE INDEX IF NOT EXISTS live_tool_unfinished
           ON live_tools(started, revision) WHERE finished IS NULL"""
    )
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS live_tool_revision ON live_tools(revision)")
    db.execute(
        """CREATE INDEX IF NOT EXISTS live_tool_branch_links
           ON events(json_extract(event, '$.attachment.url'))
           WHERE json_extract(event, '$.attachment.category') = 'branch'"""
    )
    db.execute(f"CREATE INDEX IF NOT EXISTS live_tool_pauses ON events(feature,seq) WHERE {PAUSE_EVENT}")


def record(db, item, directory, scope, provider, now):
    starting = item["outcome"] == "running"
    branches = branch_refs(directory) if starting else []
    privacy.screen((branches, item, scope, provider), "assistant activity")
    refs = json.dumps(branches)
    with db:
        db.execute("BEGIN IMMEDIATE")
        ensure_tables(db)
        key = anonymous_attempt(db, item, now) if item["anonymous"] else item["key"]
        if key is None:
            return
        if starting:
            db.execute(
                f"""INSERT OR IGNORE INTO live_tools VALUES
                    (?, {REVISION}, ?, ?, ?, ?, NULL, 'running', ?, ?)""",
                (key, scope, provider, item["name"], now, refs, match(db, refs)),
            )
        else:
            updated = db.execute(
                f"""UPDATE live_tools SET revision = {REVISION}, finished = ?, outcome = ?
                    WHERE key = ? AND finished IS NULL RETURNING name, branch_refs""",
                (now, item["outcome"], key),
            ).fetchone()
            if updated and item["outcome"] == "finished" and updated[0] == "Pull request":
                if github_branch(updated[1]):
                    return key
    return None


def github_branch(refs):
    for ref in json.loads(refs):
        parts = re.fullmatch(r"https://github[.]com/([\w.-]+/[\w.-]+)/tree/(.+)", ref)
        if parts:
            return parts[1], unquote(parts[2])
    return None


def schedule_pr(path, attempt):
    """Verify the remote status in a separate process so tools can continue."""
    subprocess.Popen(
        [sys.executable, "-I", "-m", "dailies.live_tools", str(path), attempt],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def pull_on_branch(repo, branch):
    owner = repo.split("/")[0]
    query = urlencode({"head": f"{owner}:{branch}", "state": "all", "per_page": 2})
    fields = (
        "{matches: [.[] | {number, state, draft, merged_at, "
        "head_repo: .head.repo.full_name, head_branch: .head.ref, base_repo: .base.repo.full_name}]}"
    )
    response = github_evidence.get(f"repos/{repo}/pulls?{query}", fields)
    matches = [
        pr
        for pr in (response or {}).get("matches", [])
        if pr["head_repo"].casefold() == repo.casefold()
        and pr["base_repo"].casefold() == repo.casefold()
        and pr["head_branch"] == branch
    ]
    if len(matches) != 1:
        return None
    pr = matches[0]
    if type(pr["number"]) is not int or pr["number"] < 1:
        return None
    if pr["state"] == "open":
        state = "draft" if pr["draft"] else "open"
    elif pr["state"] == "closed":
        state = "merged" if pr["merged_at"] else "closed"
    else:
        return None
    return f"https://github.com/{repo}/pull/{pr['number']}", state


def verify_pr(db, attempt):
    row = db.execute("SELECT branch_refs FROM live_tools WHERE key=?", (attempt,)).fetchone()
    branch = github_branch(row[0]) if row else None
    if not branch:
        return
    privacy.screen(branch, "assistant branch")
    pull = pull_on_branch(*branch)
    if pull:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR REPLACE INTO live_tool_pulls VALUES (?, ?, ?)", (attempt, *pull))
            db.execute(f"UPDATE live_tools SET revision = {REVISION} WHERE key=?", (attempt,))


def worker(path, attempt):
    from contextlib import closing

    from .storage import Store

    try:
        with closing(Store(path, existing=True).db) as db:
            verify_pr(db, attempt)
    except (Error, OSError, sqlite3.Error, vault.driver().Error, KeyError, AttributeError, TypeError):
        # Offline, unauthenticated or incomplete responses leave the tool observation intact.
        return


def _common_branch(refs: str) -> bool:
    """Recognize common names in the first generated URL without guessing ownership."""
    urls = json.loads(refs)
    if not urls or not isinstance(urls[0], str):
        return False
    # The first URL is {host}/{repo}/tree/{branch} or Bitbucket Cloud's /branch/. The repository
    # has two or more components, so take the earliest route marker and compare the whole
    # branch path. A nested branch such as feature/main is never classified from its last segment.
    match = re.fullmatch(r"https?://[^/]+/(?:[A-Za-z0-9_.-]+/){2,}?(?:tree|branch)/(.+)", urls[0])
    return bool(match and unquote(match[1]).casefold() in COMMON_BRANCHES)


def link_counts() -> dict[str, int]:
    return dict(noEvidence=0, noMatch=0, multiple=0, commonBranch=0)


def hook_status(rows, hours, unlinked):
    """Summarize the bounded Agents feed without exposing session or issue identifiers."""
    from .providers import PROVIDERS

    providers = []
    for assistant in PROVIDERS.values():
        seen = [row for row in rows if row["provider"] == assistant.name]
        providers.append(
            dict(
                name=assistant.name,
                calls=len(seen),
                ended=sum(row["finished"] is not None for row in seen),
                linked=sum(bool(row["issue"]) for row in seen),
            )
        )
    counts = unlinked.copy()
    common = counts.pop("commonBranch")
    breakdown = dict(commonBranch=common, other=counts["noMatch"])
    counts["noMatch"] += common
    return dict(
        hours=hours, limit=MAX_ROWS, providers=providers, unlinked=counts, noMatchBreakdown=breakdown
    )


def show_status(report, as_json):
    if as_json:
        print(json.dumps(report))
        return
    print(f"Tool calls · all projects · last {report['hours']} h · up to {report['limit']} calls")
    for row in report["providers"]:
        print(
            f"{row['name']:<16} {row['calls']:>3} observed   {row['ended']:>3} ended   {row['linked']:>3} linked"
        )
    counts = {**report["unlinked"], **report["noMatchBreakdown"]}
    for key, label, action in (
        ("noEvidence", "No branch or PR", "Check the tool's working directory."),
        (
            "commonBranch",
            "Common branch name",
            "If shared, use dailies run ISSUE ASSISTANT for the next session.",
        ),
        ("other", "No matching issue", "Verify the issue and its branch or PR before linking."),
        ("multiple", "Multiple issues", "Check conflicting links. Use a session on shared branches."),
    ):
        count = counts[key]
        if count:
            print(f"{label} · {count}  {action}")
    print("Ended includes failures. No calls in this sample does not establish whether a hook is trusted.")
    print(
        "Check files with dailies integrate --check or add --user for home settings. Review Codex in /hooks."
    )
    print(
        "For unlinked calls, confirm a dedicated branch before using dailies link ISSUE --current-branch."
    )


def revision(db):
    try:
        return db.execute("SELECT max(revision) FROM live_tools").fetchone()[0]
    except (sqlite3.OperationalError, vault.driver().OperationalError) as error:
        if str(error) != "no such table: live_tools":
            raise
        return None


def interrupted(db, issue, started, end):
    """A pause already in effect or reached during a call makes attribution uncertain."""
    row = db.execute(
        f"""SELECT json_extract(event,'$.kind') FROM events
            WHERE feature=? AND {PAUSE_EVENT} AND json_extract(event,'$.at') <= ?
            ORDER BY seq DESC LIMIT 1""",
        (issue, started),
    ).fetchone()
    if row == ("suspend",):
        return True
    return (
        db.execute(
            f"""SELECT 1 FROM events WHERE feature=? AND {PAUSE_EVENT}
            AND json_extract(event,'$.kind')='suspend'
            AND json_extract(event,'$.at') > ? AND json_extract(event,'$.at') <= ? LIMIT 1""",
            (issue, started, end),
        ).fetchone()
        is not None
    )


def recent(db, now, since, project, search, key=None, *, unlinked=None, finished_since=None, size=MAX_ROWS):
    # Finished calls can use a shorter window than open ones. A negative size reads the whole
    # window, for callers that need every call in it instead of a feed.
    # Limit the feed before resolving previously unlinked activity. Linked rows
    # retain the issue known at start, including when the assistant changes checkout.
    results = []
    matches = {}
    for row in db.execute(
        # Merge two bounded sets before looking up links. A burst of finished
        # calls must not evict a longer operation from a different session.
        """WITH active AS (
               SELECT revision FROM live_tools
               WHERE finished IS NULL AND started BETWEEN :cutoff AND :now
               ORDER BY started DESC, revision DESC LIMIT :size
           ), history AS (
               SELECT revision FROM live_tools WHERE COALESCE(finished, started) >= :finished_since
               ORDER BY revision DESC LIMIT :size
           ), recent_history AS (
               SELECT revision FROM history WHERE revision NOT IN (SELECT revision FROM active)
               ORDER BY revision DESC LIMIT (:size - (SELECT count(*) FROM active))
           ), candidates AS (
               SELECT revision FROM active UNION ALL SELECT revision FROM recent_history
           )
           SELECT scope, provider, name, started, finished, outcome, branch_refs, issue, url, state
           FROM candidates JOIN live_tools USING (revision)
           LEFT JOIN live_tool_pulls ON attempt = key
           ORDER BY revision DESC""",
        dict(
            cutoff=max(since, now - IDLE),
            now=now,
            finished_since=since if finished_since is None else finished_since,
            size=size,
        ),
    ):
        scope, provider, name, started, finished, outcome, refs, issue, pr_url, pr_state = row
        if not issue:
            evidence = (refs, pr_url)
            if evidence not in matches:
                linked, reason = resolve_link(db, *evidence)
                if unlinked is not None and reason == "noMatch" and _common_branch(refs):
                    reason = "commonBranch"
                matches[evidence] = linked, reason
            issue, reason = matches[evidence]
            if unlinked is not None and reason:
                unlinked[reason] += 1
        if key is not None and issue != key:
            continue
        if project:
            belongs = db.execute(
                "SELECT 1 FROM summaries WHERE feature=? AND project=?", (issue, project)
            ).fetchone()
            if not belongs:
                continue
        label = issue or "no issue linked · unlinked activity"
        if search and search not in f"{label} {name} {provider}".casefold():
            continue
        end = now if finished is None else finished
        if end < started or (issue and interrupted(db, issue, started, end)):
            outcome = "uncertain"
        elif finished is None and now - started > IDLE:
            outcome = "stale"
        results.append(
            dict(
                seconds=None if outcome in ("uncertain", "stale") else end - started,
                scope=scope[:8],
                provider=provider,
                name=name,
                issue=issue,
                started=started,
                finished=finished,
                pull=dict(url=pr_url, state=pr_state) if pr_url else None,
                outcome=outcome,
            )
        )
    return results


if __name__ == "__main__":  # pragma: no cover - exercised through the packaged callback
    worker(*sys.argv[1:])
