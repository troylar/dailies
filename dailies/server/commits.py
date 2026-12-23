"""Record commits that a Git hook on somebody's own computer reported.

The matching rules are the ones local Dailies uses. The hook sends the issue keys that a message
names and never the message itself, its diff or a path.
"""

from .. import git_hook, projects, status_updates
from ..repository_evidence import is_commit
from ..tracker import require
from . import sqlite_receipts

MAX_KEYS = 4096
FIELDS = {"repository", "branch", "commit", "subject", "keys", "happened_at", "replaces", "recent"}


class Reported(git_hook.Recorder):
    """The hook's own rules, with facts that were sent instead of read from a checkout."""

    def __init__(self, store, entry, sent: dict, days: int):
        self.store, self.remote, self.project = store, sent["repository"], entry.project
        self.branch, self.user, self.actor = sent["branch"], entry.user, entry.actor
        self.sent, self.days, self.replaced = sent, days, set()

    def read(self, commit: str) -> tuple[dict, str]:
        known = (
            self.sent
            if commit == self.sent["commit"]
            else sqlite_receipts.kept_commit(self.store.db, commit)
        )
        require(known, "The rewritten commit was not reported.")
        data = dict(commit=commit)
        data |= {name: known[name] for name in ("branch", "subject") if known[name]}
        document = dict(
            version=status_updates.VERSION,
            id=status_updates.commit_identity(self.remote, commit),
            kind="commit",
            source="git",
            actor=self.actor,
            repository=self.remote,
            happened_at=known["happened_at"],
            data=data,
        )
        return document, known["keys"]

    def recent(self, commit: str) -> bool:
        return self.sent["recent"]


def checked(arguments: dict) -> dict:
    require(arguments.keys() <= FIELDS, "Unknown field for a commit.")
    sent = dict(branch="", subject="", keys="", replaces="", recent=False) | arguments
    require(
        all(isinstance(sent.get(name), bool if name == "recent" else str) for name in FIELDS),
        "Send repository, commit and happened_at as text.",
    )
    require(is_commit(sent["commit"]), "Use the full commit hash.")
    require(not sent["replaces"] or is_commit(sent["replaces"]), "Use the full commit hash.")
    require(projects.normalize(sent["repository"]) == sent["repository"], "Use a normalized repository.")
    require(
        len(sent["keys"]) <= MAX_KEYS and all(map(git_hook.KEY.fullmatch, sent["keys"].split())),
        "Send only issue keys in keys.",
    )
    return sent


def record(store, entry, arguments: dict, days: int) -> dict:
    sent = checked(arguments)
    projects.link(store, entry.project, entry.user, sent["repository"], None)
    recorder = Reported(store, entry, sent, days)
    if not sent["replaces"]:
        return recorder.commit(sent["commit"])
    sqlite_receipts.keep_commit(store.db, sent["commit"], sent, store.clock(), days)
    result = recorder.rewritten(sent["replaces"], sent["commit"])
    return result or dict(result="not tracked", project=entry.project, issue=None)
