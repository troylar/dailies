"""What a client may see. Only the fields named in this file can leave it, so new data stays hidden.

A manager chooses milestones and issues and writes a plain title and summary for each. That wording is
the only text a client gets. Progress comes from the live record as a percentage and a state.
"""

import re
import unicodedata
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

from .. import privacy
from ..tracker import Error, require

MILESTONE, ISSUE = "milestone", "issue"
ITEMS = 100
TITLE, SUMMARY = 120, 800
WANTED = {"kind", "id", "title", "summary", "date"}
WORD = re.compile(r"[A-Za-z]:\\[^\s()]*|[a-z]+://[^\s()]*|[^\s,;:!?()\[\]{}<>\"'`“”‘’]+")
KEY = re.compile(r"(?<![A-Za-z0-9])[A-Z][A-Z0-9_]*-[0-9]+(?![A-Za-z0-9])|#[0-9]+")
COMMIT = re.compile(r"(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{7,64}")
BRANCH = re.compile(
    r"(?:feat|feature|fix|bugfix|hotfix|chore|docs|refactor|test|release|origin|claude|codex|issue)/\S+",
    re.I,
)
PLACE = re.compile(
    r"(?:~|\.{1,2})?/\S+|[A-Za-z]:\\.*|(?:https?|ssh|git|file)://.*|(?:www|github|gitlab|bitbucket)\..*|git@.*",
    re.I,
)
IDENTITY = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


def plain(value: object, limit: int, name: str, *, optional: bool = False) -> str:
    require(isinstance(value, str), f"Send {name} as text.")
    text = " ".join(str(value).split())
    require(text or optional, f"Write {name}.")
    require(len(text) <= limit and text.isprintable(), f"Use up to {limit} plain characters for {name}.")
    return text


def technical(text: str, known: Callable[[set[str]], set[str]]) -> str | None:
    """Return the first word that a client should not see. known finds this project's own names."""
    text = unicodedata.normalize("NFKC", text)  # Full-width letters read the same.
    if found := IDENTITY.search(text) or KEY.search(text):
        return found.group()
    words = [word.strip(".") for word in WORD.findall(text)]
    for word in words:
        if any(rule.fullmatch(word) for rule in (COMMIT, BRANCH, PLACE)):
            return word
    # Some names, such as an issue called Login, are everyday words. Only technical ones give anything away.
    odd = {word for word in words if re.search(r"[-_/.0-9]", word)}
    return min(known(odd), default=None)


def checked(document: dict, known: Callable[[set[str]], set[str]]) -> dict:
    """Check a manager's choices and wording. Nothing is saved or shown before this passes."""
    require(document.keys() == {"title", "summary", "items"}, "Send title, summary and items.")
    items = document["items"]
    require(isinstance(items, list) and 1 <= len(items) <= ITEMS, f"Choose 1 to {ITEMS} items.")
    result: dict[str, Any] = dict(
        title=plain(document["title"], TITLE, "a title for the client view"),
        summary=plain(document["summary"], SUMMARY, "the summary", optional=True),
        items=[],
    )
    seen = set()
    for item in items:
        good = isinstance(item, dict) and item.keys() == WANTED and item["kind"] in (MILESTONE, ISSUE)
        require(good and isinstance(item["id"], str), "Each item needs kind, id, title, summary and date.")
        require((item["kind"], item["id"]) not in seen, f"{item['id']} is chosen twice.")
        seen.add((item["kind"], item["id"]))
        result["items"].append(
            dict(
                kind=item["kind"],
                id=item["id"],
                title=plain(item["title"], TITLE, f"a plain title for {item['id']}"),
                summary=plain(item["summary"], SUMMARY, f"the summary of {item['id']}", optional=True),
                date=checked_date(item["date"], item["id"]),
            )
        )
    for part in (result, *result["items"]):
        for name in ("title", "summary"):
            word = technical(part[name], known)
            require(word is None, f'"{word}" is a technical detail. Use plain words for the client.')
    privacy.screen(result, "client view")
    return result


def checked_date(value: object, id: str) -> str | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError as exc:
        raise Error(f"Use a date such as 2027-03-31 for {id}.") from exc


def milestone_progress(goal: dict) -> dict:
    """Take only what a client may learn from one milestone of the approved plan."""
    open_delivery = any(task["issue_delivery"] == "pending" for task in goal["tasks"])
    begun = bool(goal["done"] or goal["active"])
    return progress(goal["done"], goal["total"], goal["percent"], begun, open_delivery)


def issue_progress(row: dict) -> dict:
    done, total, delivery = row["done"], row["total"], row["delivery"]
    percent = 100 * done // total if total else None
    begun = bool(done or row["working"])
    return progress(done, total, percent, begun, bool(delivery["total"]) and not delivery["finished"])


def progress(done: int, total: int, percent: int | None, begun: bool, open_delivery: bool) -> dict:
    """Finished tasks are not yet finished work while a review or release is still open."""
    state = "started" if begun else "waiting"
    # No percentage means that tasks left the plan and nobody has approved that yet.
    if total and done == total and percent is not None:
        state = "checking" if open_delivery else "finished"
    return dict(percent=percent, state=state)


def page(document: dict, live: Mapping[tuple[str, str], dict], at: float) -> dict:
    """Build exactly what a client receives. Items that no longer exist are left out."""
    rows = []
    for item in document["items"]:
        now = live.get((item["kind"], item["id"]))
        if now is None:
            continue
        rows.append(
            dict(
                title=item["title"],
                summary=item["summary"],
                date=item["date"],
                percent=now["percent"],
                state=now["state"],
            )
        )
    return dict(title=document["title"], summary=document["summary"], at=int(at), items=rows)
