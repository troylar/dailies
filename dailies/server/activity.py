"""The activity log's chain. Each entry's hash covers the entry before it, so an edit shows."""

import hashlib
import json
from collections.abc import Iterator

from ..tracker import Error, require
from .store import AccessStore, Entry

DONE, REFUSED = "done", "refused"
ANCHOR = "log.anchor"  # The last entry that was dropped, as NUMBER:HASH. The chain continues from it.
START = "0:"
PAGE = 2000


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
