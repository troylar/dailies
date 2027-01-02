"""Turn where a promise stands into what a page shows: names, and for an outsider nothing else.

The person a promise was made to may not be on the team. Everything they may not have is taken out here,
in one place, after the answer is built.
"""

from collections.abc import Callable
from urllib.parse import urlsplit

from . import sqlite_people, sqlite_visibility

# Places in an answer that hold identifiers, which an outsider has no use for.
IDENTIFIERS = ("entry", "step_entry", "key_id", "run")
PARTS = ("tool", "session", "worktree", "branch", "commit")
LINKS = ("pull_request", "commit", "branch", "session")


def _origin(found: dict) -> dict | None:
    """Return where a part came from, in the few words and the one link a page has room for."""
    flat = {name: found.get(name) for name in PARTS}
    if found.get("repository"):
        flat["repo"] = urlsplit(found["repository"]).path.strip("/").removesuffix(".git")
    flat["link"] = next((found["links"][name] for name in LINKS if name in found["links"]), None)
    return {name: value for name, value in flat.items() if value} or None


def _who(who: dict) -> dict:
    person = who["for"]["email"]
    return dict(type=who["type"], name=person, **{"for": dict(name=person)})


def _shaped(value: object, outside: bool) -> object:
    if isinstance(value, list):
        return [_shaped(item, outside) for item in value]
    if not isinstance(value, dict):
        return value
    found = {}
    for name, item in value.items():
        if outside and (name in IDENTIFIERS or name == "from"):
            continue
        if name == "from":
            item = None if item is None else _origin(item)
        elif name == "who":
            item = _who(item)
        elif name == "corrected_by" and outside:
            item = [True for _ in item]  # How often, which is all a page says.
        found[name] = _shaped(item, outside) if name != "from" else item
    return found


def _named(
    found: dict,
    viewer: sqlite_visibility.Viewer,
    name: Callable[[str], str],
    named: Callable[[str], str],
) -> dict:
    found = sqlite_people.decode(found, name)
    if not viewer.outside:
        return found
    # Words that people typed can hold addresses too.
    return sqlite_people.each(
        found, lambda text: sqlite_people.ADDRESS.sub(lambda hit: named(hit[0]), text)
    )


def listed(
    found: dict,
    viewer: sqlite_visibility.Viewer,
    *,
    name: Callable[[str], str],
    named: Callable[[str], str],
) -> dict:
    """Put names in place of people in an outsider's list of promises."""
    return _named(found, viewer, name, named)


def told(
    found: dict,
    viewer: sqlite_visibility.Viewer,
    *,
    name: Callable[[str], str],
    named: Callable[[str], str],
) -> dict:
    """Put names where the answer holds people.

    `name` takes a person's ID. `named` takes an address somebody typed.
    """
    return _named(_shaped(found, viewer.outside), viewer, name, named)
