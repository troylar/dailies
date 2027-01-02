"""The activity log's chain. Each entry's hash covers the entry before it, so an edit shows."""

import hashlib
import json
from collections.abc import Iterator

from ..tracker import Error, require
from .roles import MEANING
from .store import AccessStore, Entry

DONE, REFUSED = "done", "refused"
ANCHOR = "log.anchor"  # The last entry that was dropped, as NUMBER:HASH. The chain continues from it.
START = "0:"
# Entries whose detail is the mark of one project's history.
MARKS = ("history.mark", "history.restore", "history.import")
PAGE = 2000
WORDS = {
    "server.start": "set up the server",
    "person.act": "act as someone",
    "person.add": "add a person",
    "person.remove": "remove a person",
    "person.list": "list people",
    "person.invite": "make an invite link",
    "person.sign-out": "sign someone out everywhere",
    "account.link": "tie an account to a person",
    "server.backup": "make a backup",
    "server.restore": "restore a backup",
    "history.mark": "check a project's history",
    "history.restore": "restore a project's history",
    "history.import": "import a project's history",
    "history.repair": "rebuild what is current in a project",
    "request": "send a request",
    "session.start": "sign in",
    "session.end": "sign out",
    "passkey.add": "add a passkey",
    "passkey.use": "confirm with a passkey",
    "owner.add": "add an owner",
    "role.set": "set a role",
    "role.remove": "take someone off a project",
    "project.add": "add a project",
    "project.remove": "remove a project",
    "project.list": "list projects",
    "key.add": "make a key",
    "key.remove": "remove a key",
    "key.use": "use a key",
    "key.list": "list keys",
    "client.share": "change what clients see",
    "task.answer": "answer a question",
    "promise.change": "change a promise",
    "page.open": "open a page",
    "log.read": "read the log",
    "log.export": "export the log",
    "log.verify": "check the log",
    "log.keep": "set how long the log is kept",
    "log.prune": "drop old log entries",
} | {f"project.{action}": meaning for action, meaning in MEANING.items()}


def digest(previous: str, entry: Entry) -> str:
    fields = [
        previous,
        entry.number,
        entry.at,
        entry.actor,
        entry.key,
        entry.via,
        entry.action,
        entry.outcome,
        entry.project,
        entry.subject,
        entry.detail,
    ]
    return hashlib.sha384(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()


def anchor(store: AccessStore) -> tuple[int, str]:
    number, _, last = (store.setting(ANCHOR) or START).partition(":")
    return int(number), last


def walk(store: AccessStore) -> Iterator[Entry]:
    """Read the whole log a page at a time. The caller holds store.reading(), so it cannot shift."""
    after = 0
    while True:
        page = store.entries(after, PAGE)
        yield from page
        if len(page) < PAGE:
            return
        after = page[-1].number


def parse_mark(mark: str) -> tuple[int, str]:
    number, _, last = mark.strip().partition(":")
    require(number.isdecimal() and len(last) == 96, "Use the NUMBER:HASH that an earlier check printed.")
    return int(number), last


def verify(store: AccessStore, seen: str | None = None) -> str:
    """Recalculate every hash and return the newest entry as NUMBER:HASH.

    Someone who can rewrite the whole file can rebuild the chain. Pass a mark saved elsewhere to detect that.
    """
    number, last = anchor(store)
    wanted = parse_mark(seen) if seen else None
    require(not wanted or wanted[0] >= number, "That entry is older than the log keeps. Use a newer one.")
    matched = wanted is None or wanted == (number, last)
    for entry in walk(store):
        if entry.number != number + 1 or entry.hash != digest(last, entry):
            raise Error(f"The activity log was changed at entry {number + 1}.")
        number, last = entry.number, entry.hash
        matched = matched or wanted == (number, last)
    require(matched, "The activity log no longer matches the entry you saved.")
    return f"{number}:{last}"
