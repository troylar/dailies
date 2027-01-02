"""An opt-in Git hook that records commits on the right issue. No network access and no diffs."""

import getpass
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from . import branch_distance, connected, live_tools, privacy, projects, status_updates, vault
from .repository_evidence import is_commit
from .storage import Store
from .tracker import Error, require

HOOKS = ("post-commit", "post-rewrite")
SHELLS = re.compile(rb"#!\s*\S*/(?:env\s+)?(?:ba|da|z|k|a)?sh(?:\s.*)?\r?")
KEY = re.compile(r"(?<![\w-])[A-Za-z][A-Za-z0-9_]*-[0-9]+(?![\w-])")
START, END = "# >>> dailies git-hook >>>", "# <<< dailies git-hook <<<"
NEW_FILE = "# Dailies created this file."
BLOCK = re.compile(re.escape(START.encode()) + rb"\n.*?" + re.escape(END.encode()) + rb"\n", re.S)
MAX_UNMATCHED = 20
MAX_KEYS = 50
REPORT_DELAY = 600  # Seconds. A background report is never this late.

# Everything runs in a background subshell with closed streams, so a commit never waits for Dailies.
FIND = """  dailies=$(command -v dailies) || dailies={fallback}
  [ -x "$dailies" ] || exit 0
"""
SCRIPTS = {
    "post-commit": """(
{find}  commit=$(git rev-parse --verify --quiet HEAD) || exit 0
  if ! branch=$(git symbolic-ref --quiet HEAD); then
    # A rebase reports its commits once, at the end, through post-rewrite.
    for state in rebase-merge rebase-apply; do
      if [ -d "$(git rev-parse --git-path "$state")" ]; then exit 0; fi
    done
  fi
  "$dailies" git-hook --commit "$commit" --branch="$branch" </dev/null >/dev/null 2>&1 &
) 2>/dev/null
""",
    # A hook below this block still needs the list that Git sends on standard input.
    "post-rewrite": """dailies_rewritten=$(cat)
(
{find}  branch=$(git symbolic-ref --quiet HEAD)
  printf '%s\\n' "$dailies_rewritten" | "$dailies" git-hook --rewritten --branch="$branch" >/dev/null 2>&1 &
) 2>/dev/null
exec <<DAILIES_INPUT
$dailies_rewritten
DAILIES_INPUT
""",
}


def block(name: str, *, created: bool) -> bytes:
    fallback = shutil.which("dailies")
    find = FIND.replace("{fallback}", shlex.quote(Path(fallback).as_posix() if fallback else ""))
    lines = [START, "# Records commits on their issues. Remove with dailies git-hook --remove"]
    if created:
        lines.append(NEW_FILE)
    return ("\n".join(lines) + "\n" + SCRIPTS[name].replace("{find}", find) + END + "\n").encode()


def place(root: str) -> tuple[Path, str]:
    """Return the active hook folder and the repository's normalized origin."""
    remote, checkout = projects.checkout_remote(root)
    folder = branch_distance.read(checkout, "rev-parse", "--git-path", "hooks")
    require(folder, "Unable to find this repository's hook folder.")
    return Path(checkout, folder), remote


def write(path: Path, body: bytes, mode: int) -> None:
    """Replace a hook in one step. Git must never run a partial script."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".dailies-")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(body)
        os.chmod(name, mode)
        os.replace(name, path)
    except OSError:
        os.unlink(name)
        raise


def installed(path: Path) -> bool:
    return path.is_file() and bool(BLOCK.search(path.read_bytes()))


def plan(path: Path) -> tuple[bytes, int]:
    """Return the new contents and mode. Refuse a hook that cannot safely hold a shell block."""
    if not path.exists() and not path.is_symlink():
        return b"#!/bin/sh\n" + block(path.name, created=True), 0o755
    manual = f"Add the block from dailies git-hook --print {path.name} to it yourself."
    require(path.is_file() and not path.is_symlink(), f"{path} is a link or not a file. {manual}")
    body = path.read_bytes()
    require(os.access(path, os.X_OK), f"{path} is not executable, so Git ignores it. Check it first.")
    first, newline, rest = body.partition(b"\n")
    require(newline and SHELLS.fullmatch(first), f"{path} is not a shell script. {manual}")
    if old := BLOCK.search(body):
        return body.replace(
            old[0], block(path.name, created=NEW_FILE.encode() in old[0])
        ), path.stat().st_mode
    # Run first, because an existing script can exit early.
    return first + newline + block(path.name, created=False) + rest, path.stat().st_mode


def install(folder: Path) -> str:
    # Check both files before changing either one.
    changes = {folder / name: plan(folder / name) for name in HOOKS}
    changed = False
    for path, (body, mode) in changes.items():
        if not path.exists() or path.read_bytes() != body:
            write(path, body, mode & 0o777)
            changed = True
    return "installed" if changed else "already installed"


def remove(folder: Path) -> str:
    changed = False
    for name in HOOKS:
        path = folder / name
        if not installed(path):
            continue
        body = path.read_bytes()
        rest = BLOCK.sub(b"", body)
        if NEW_FILE.encode() in body and rest == b"#!/bin/sh\n":
            path.unlink()
        else:
            write(path, rest, path.stat().st_mode & 0o777)
        changed = True
    return "removed" if changed else "not installed"


def find_issue(db, project: str, message: str, refs: list[str]) -> tuple[str | None, str]:
    """Match an issue key in the subject, then the message, then the linked branch."""
    for text in (message.partition("\n")[0], message):
        names = list(dict.fromkeys(KEY.findall(text)))
        rows = db.execute(
            """SELECT feature FROM summaries
               WHERE project=? AND feature IN (SELECT value FROM json_each(?)) ORDER BY feature""",
            (project, json.dumps(names)),
        ).fetchall()
        if len(rows) == 1:
            return rows[0][0], ""
        if rows:
            return None, "The message names several issues: " + ", ".join(row[0] for row in rows)
    key, reason = live_tools.resolve_link(db, json.dumps(refs))
    if not key:
        return None, (
            "The branch is linked to several issues"
            if reason == "multiple"
            else "No issue key in the message and no linked branch"
        )
    owner = db.execute("SELECT project FROM summaries WHERE feature=?", (key,)).fetchone()[0]
    if owner != project:
        return None, f"The branch is linked to {key} in {owner}"
    return key, ""


def describe(root: str, commit: str, branch: str, remote: str, actor: str, now: float) -> tuple[dict, str]:
    """Build the update from local commit metadata. Never read the diff."""
    raw = branch_distance.read(
        root, "log", "-1", "--no-show-signature", "--encoding=UTF-8", "--format=%at%n%B", commit, "--"
    )
    require(raw, "Unknown commit.")
    stamp, _, message = raw.partition("\n")
    data = dict(commit=commit)
    subject = " ".join("".join(c if c.isprintable() else " " for c in message.partition("\n")[0]).split())
    for name, value in (("branch", branch), ("subject", subject[: status_updates.MAX_SUBJECT].strip())):
        try:
            privacy.screen(value, name)
        except Error:
            continue  # Keep the commit, but never store something that looks like a credential.
        if value:
            data[name] = value
    # A wrong clock on the author's machine must not lose the commit.
    happened = min(max(int(stamp), 0), now)
    return dict(
        version=status_updates.VERSION,
        id=status_updates.commit_identity(remote, commit),
        kind="commit",
        source="git",
        actor=actor,
        repository=remote,
        happened_at=status_updates.utc(happened),
        data=data,
    ), message


def is_recent(root: str, commit: str, now: float) -> bool:
    stamp = branch_distance.read(root, "log", "-1", "--no-show-signature", "--format=%ct", commit, "--")
    return bool(stamp) and int(stamp) >= now - REPORT_DELAY


def current_branch(root: str, branch: str | None) -> str:
    ref = branch_distance.read(root, "symbolic-ref", "--quiet", "HEAD") if branch is None else branch
    return (ref or "").removeprefix("refs/heads/")


def facts(root: str, commit: str, branch: str, remote: str) -> dict:
    """Return what a server may know about a commit: the issue keys in its message, never the message."""
    document, message = describe(root, commit, branch, remote, "git", time.time())
    subject, _, rest = message.partition("\n")
    keys = [KEY.findall(text)[:MAX_KEYS] for text in (subject, rest)]
    return dict(
        commit=commit,
        branch=document["data"].get("branch", ""),
        subject=document["data"].get("subject", ""),
        keys="\n".join(" ".join(found) for found in keys).strip(" "),
        happened_at=document["happened_at"],
    )


class Recorder:
    """Record commits from one checkout into the project its repository is linked to."""

    def __init__(self, store, root: str, remote: str, branch: str | None):
        self.store, self.root, self.remote = store, root, remote
        linked = projects.linked_project(store.db, remote)
        require(linked, f"{remote} is not linked to a project. Use dailies project repo PROJECT --add.")
        self.project = linked[1]
        self.branch = current_branch(root, branch)
        self.user = os.environ.get("DAILIES_USER") or getpass.getuser()
        self.replaced = set()

    def read(self, commit: str) -> tuple[dict, str]:
        return describe(self.root, commit, self.branch, self.remote, self.user, self.store.clock())

    def commit(self, commit: str, fallback: str | None = None) -> dict:
        document, message = self.read(commit)
        refs = live_tools.branch_urls(*self.remote.split("/", 1), self.branch) if self.branch else []
        key, reason = find_issue(self.store.db, self.project, message, refs)
        if key := key or fallback:
            result = status_updates.apply(self.store, dict(document, issue_key=key), self.user)
        else:
            result = status_updates.apply(self.store, document, self.user, hold=reason)
        # Look after writing. rewritten() writes before it looks, so one of the two always sees the other.
        for new in status_updates.held_replacements(self.store.db, self.remote, commit):
            if (commit, new) not in self.replaced:
                self.rewritten(commit, new)
        return result

    def recent(self, commit: str) -> bool:
        return is_recent(self.root, commit, self.store.clock())

    def rewritten(self, old: str, new: str) -> dict | None:
        """Carry an amended or rebased commit to its new hash without counting it twice."""
        db = self.store.db
        self.replaced.add((old, new))
        original = status_updates.commit_identity(self.remote, old)
        known = status_updates.lookup(db, status_updates.commit_identity(self.remote, new))
        if not known and not status_updates.lookup(db, original) and not self.recent(old):
            return None  # Older than the hook. Rewriting it is not new work.
        replacement = dict(
            version=status_updates.VERSION,
            id=status_updates.commit_identity(self.remote, old, new),
            kind="commit_replaced",
            source="git",
            actor=self.user,
            repository=self.remote,
            happened_at=status_updates.utc(self.store.clock()),
            data=dict(commit=old, replaced_by=new),
        )
        # Each report runs in its own process. Keep the replacement until the original commit arrives.
        status_updates.apply(self.store, replacement, self.user, hold="Waiting for the original commit")
        before = status_updates.lookup(db, original)
        if not before and not known:
            return None
        result = self.commit(new, before and before["issue"])
        if before and before["issue"]:
            status_updates.apply(self.store, dict(replacement, issue_key=before["issue"]), self.user)
        elif before:
            status_updates.discard(db, original)
        return result


def rewrites() -> list[tuple[str, str]]:
    """Read the pairs of old and new commits that Git sends after an amend or a rebase."""
    pairs = [(line.split() + ["", ""])[:2] for line in sys.stdin.read().splitlines()]
    return [(old, new) for old, new in pairs if is_commit(old) and is_commit(new) and old != new]


def full_commit(root: str, commit: str) -> str:
    full = branch_distance.read(root, "rev-parse", "--verify", "--quiet", commit + "^{commit}")
    require(is_commit(full), "Unknown commit.")
    return full


def record_on_server(path, root: str, remote: str, commit: str | None, branch: str | None) -> list[dict]:
    name = current_branch(root, branch)
    if commit:
        sent = [facts(root, full_commit(root, commit), name, remote)]
    else:
        now = time.time()
        sent = [
            dict(facts(root, new, name, remote), replaces=old, recent=is_recent(root, old, now))
            for old, new in rewrites()
        ]
    return connected.commits(path, remote, sent, root)


def record(path, root: str, remote: str, commit: str | None, branch: str | None) -> list[dict]:
    """Open the store only for writing a commit. Never create one."""
    store = Store(path, existing=True, existing_timeout=8)
    store.origin = "Git · hook"
    with closing(store.db):
        recorder = Recorder(store, root, remote, branch)
        if commit:
            return [recorder.commit(full_commit(root, commit))]
        results = [recorder.rewritten(old, new) for old, new in rewrites()]
        return [row for row in results if row]


def status(path, folder: Path, remote: str) -> dict:
    hooks = {name: installed(folder / name) for name in HOOKS}
    result = dict(
        schema="dailies.git-hook.v1",
        installed=all(hooks.values()),
        hooks=hooks,
        folder=str(folder),
        repository=remote,
        project=None,
        unmatched=[],
        unmatched_total=0,
    )
    if project := connected.repository_project(path, remote):
        result.update(project=project, server=True)
    elif exists(path):
        with closing(Store(path, read_only=True).db) as db:
            db.execute("BEGIN")
            if linked := projects.linked_project(db, remote):
                result["project"] = linked[1]
                result.update(status_updates.unmatched(db, linked[0], MAX_UNMATCHED))
    return result


def exists(path) -> bool:
    return bool(vault.selected(path)) or Path(path).expanduser().is_file()


def arguments(sub, clean) -> None:
    label = "Record commits on the right issue through a Git hook you install"
    parser = sub.add_parser("git-hook", help=label, description=label)
    change = parser.add_mutually_exclusive_group()
    change.add_argument("--install", action="store_true", help="add the hook to this repository")
    change.add_argument(
        "--status", action="store_true", help="show the hook and unmatched commits (default)"
    )
    change.add_argument("--remove", action="store_true", help="remove it and keep any other hook")
    change.add_argument(
        "--print", dest="show", choices=HOOKS, help="print the block to add to a hook yourself"
    )
    change.add_argument("--commit", type=clean, metavar="REV", help="record one commit now")
    change.add_argument(
        "--rewritten", action="store_true", help="read replaced commits from Git on standard input"
    )
    parser.add_argument("--branch", help="branch of the recorded commit (default: current branch)")
    parser.add_argument("--json", action="store_true")


def command(path, opts: dict, as_json: bool) -> int:
    if name := opts["show"]:
        print(block(name, created=False).decode(), end="")
        return 0
    # Git points these at the repository that is committing. Read the current directory instead.
    for name in [name for name in os.environ if name.upper().startswith("GIT_")]:
        del os.environ[name]
    folder, remote = place(".")
    root = str(Path.cwd())
    if opts["commit"] or opts["rewritten"]:
        if connected.repository_project(path, remote):
            rows = record_on_server(path, root, remote, opts["commit"], opts["branch"])
        else:
            require(exists(path), "No local store. Check dailies info.")
            rows = record(path, root, remote, opts["commit"], opts["branch"])
        if as_json:
            print(json.dumps(rows, ensure_ascii=False))
        for row in [] if as_json else rows:
            print(
                f"{row['result'].capitalize()} · {row['project']} · {row['issue'] or row.get('reason', '')}"
            )
        return 0
    require(opts["branch"] is None, "Use --branch with --commit.")
    if not (opts["install"] or opts["remove"]):
        return show(status(path, folder, remote), as_json)
    try:
        if opts["install"]:
            project = status(path, folder, remote)["project"]
            require(
                project,
                f"{remote} is not linked to a project. Use dailies project repo PROJECT --add first.",
            )
            result = install(folder)
        else:
            result = remove(folder)
    except OSError as exc:
        raise Error(f"Cannot change the hooks in {folder}.") from exc
    shared = branch_distance.read(root, "config", "--get", "core.hooksPath")
    if as_json:
        print(json.dumps(dict(result=result, folder=str(folder), custom_folder=bool(shared))))
        return 0
    print(f"Git hook {result} · {folder}")
    if shared:
        print("This repository uses a custom hook folder. Other repositories or people may share it.")
    return 0


def show(result: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
        return 0
    hooks = result["hooks"]
    state = "installed" if result["installed"] else "incomplete" if any(hooks.values()) else "not installed"
    print(f"Git hook {state} · {result['repository']} · {result['project'] or 'not linked to a project'}")
    if state != "installed":
        print(
            "Run dailies git-hook --install" + ("." if result["project"] else " after linking a project.")
        )
    if result["unmatched_total"]:
        print(f"Unmatched commits · {result['unmatched_total']}")
        for row in result["unmatched"]:
            print(f"  {row['commit'][:7]} · {row['subject'] or 'Subject not recorded'} · {row['reason']}")
        print("Link the branch or issue, then run dailies git-hook --commit REV.")
    return 0
