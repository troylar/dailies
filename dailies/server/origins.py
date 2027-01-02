"""Where an update came from, as its sender says it, and the links that can be built from that.

Nothing here changes who sent it or what they may do. It is the sender's word, and reads say so.
"""

import re
from urllib.parse import quote, urlsplit

from .. import privacy
from ..tracker import require
from . import sqlite_people

# The parts that are the same for many updates are saved once. The rest stay with the update.
SHARED = ("tool", "session", "repository", "worktree", "branch", "mode", "via")
OWN = ("commit", "links")
LINKS = ("session", "pull_request")
ADDRESS = 300
# Hosts whose address format is known here.
HOSTS = ("github.com",)
COMMIT = re.compile(r"[0-9a-f]{4,64}")


def _line(value: object, name: str, most: int = 100) -> str:
    good = isinstance(value, str) and 0 < len(value) <= most and value.isprintable()
    require(good, f"Send from.{name} as one line of up to {most} characters.")
    return value


def _address(value: object, name: str) -> str:
    _line(value, name, ADDRESS)
    try:
        parts = urlsplit(value)
        named = parts.username is not None or parts.password is not None or "@" in parts.netloc
        secure = parts.scheme == "https" and bool(parts.hostname)
    except ValueError:
        named, secure = False, False
    require(not named, f"Send from.{name} without a user name or password.")
    require(secure, f"Send from.{name} as an https address.")
    return value


def checked(given: object) -> dict | None:
    """Return what was sent if it is sound, without its empty parts."""
    if given is None:
        return None
    require(isinstance(given, dict), "Send from as an object.")
    require(given.keys() <= {*SHARED, *OWN}, "Unknown field in from.")
    require(not sqlite_people.marked(given), "Send text without control characters.")
    found = {name: value for name, value in given.items() if value not in (None, "", {})}
    for name in ("tool", "session"):
        if name in found:
            _line(found[name], name)
    if "repository" in found:
        parts = urlsplit(_address(found["repository"], "repository"))
        require(not parts.query and not parts.fragment, "Send from.repository as the repository's address.")
    if "worktree" in found:
        folder = _line(found["worktree"], "worktree")
        plain = folder not in (".", "..") and not {"/", "\\"} & set(folder)
        require(plain, "Send the worktree's folder name, not a path.")
    if "branch" in found:
        branch = _line(found["branch"], "branch", 200)
        require(not branch.startswith("/") and "\\" not in branch, "Send a branch name in from.branch.")
    if "commit" in found:
        require(COMMIT.fullmatch(str(found["commit"])), "Send from.commit as a commit ID.")
    require(
        found.get("mode", "alone") in ("with-person", "alone"), "Send from.mode as with-person or alone."
    )
    require(
        found.get("via", "hook") in ("hook", "skill", "command"), "Send from.via as hook, skill or command."
    )
    if "links" in found:
        links = found["links"]
        require(isinstance(links, dict) and links.keys() <= set(LINKS), "Unknown link in from.links.")
        for name, value in links.items():
            _address(value, f"links.{name}")
    privacy.screen(found, "from")
    return found or None


def _built(repository: str, branch: str | None, commit: str | None) -> dict:
    parts = urlsplit(repository)
    path = parts.path.strip("/").removesuffix(".git")
    if parts.netloc not in HOSTS or path.count("/") != 1:
        return {}
    home = f"https://{parts.netloc}/{quote(path)}"
    found = {}
    if branch:
        found["branch"] = f"{home}/tree/{quote(branch)}"
    if commit:
        found["commit"] = f"{home}/commit/{commit}"
    if branch:
        found["compare"] = f"{home}/compare/{quote(branch)}"
    return found


def shown(shared: dict, own: dict) -> dict:
    """Return `from` as a reader gets it, with every field and the links worked out now."""
    found = {name: shared.get(name) for name in SHARED}
    found["commit"] = own.get("commit")
    found["mode"] = found["mode"] or "not said"
    built = _built(found["repository"] or "", found["branch"], found["commit"])
    links = dict(built, **own.get("links", {}))
    if built:
        # Nobody asked the host whether these pages exist.
        links["not_checked"] = [name for name in built if name not in own.get("links", {})]
    found["links"] = links
    found["said_by"] = "sender"
    return found
