"""Compare pinned commits in a local worktree without consulting any provider."""

import json
import os
import subprocess
from datetime import datetime, timezone

from . import policy
from .repository_evidence import is_commit
from .tracker import Error, require

UNKNOWN = {
    "missing-default": "No cached default for this remote. Specify --target BRANCH.",
    "missing-target": "Target branch unavailable locally. Check the remote and branch spelling.",
    "missing-head": "This checkout has no readable HEAD commit.",
    "shallow": "Shallow checkout. Compare in a complete clone.",
    "no-base": "No common ancestor found. Check the target and local history.",
    "incomplete": "Local history is incomplete or unreadable.",
    "changed": "A branch changed during comparison. Try again.",
}


def read(root: str, *args: str) -> str | None:
    """Ignore inherited Git routing, including hook and alternate worktree settings."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0")
    try:
        result = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "--no-replace-objects",
                "-c",
                "core.fsmonitor=false",
                "-C",
                root,
                *args,
            ],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=10,
        )
        return result.stdout.decode("utf-8").rstrip("\r\n") if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
        raise Error("Unable to read the local Git checkout.") from exc


def branch_name(root: str, remote: str, target: str | None) -> str | None:
    prefix = f"refs/remotes/{remote}/"
    if target is None:
        ref = read(root, "symbolic-ref", "--quiet", prefix + "HEAD")
        if not ref or not ref.startswith(prefix):
            return None
        target = ref[len(prefix) :]
    require(
        policy.label(target)
        and not target.startswith(("-", "refs/"))
        and target != "HEAD"
        and read(root, "check-ref-format", prefix + target) == "",
        "Use a branch name on the selected remote, such as release/2.1.",
    )
    return target


def compare(worktree: str, remote: str, target: str | None) -> dict:
    """Count commits exclusive to each side. Null counts are never a clean result."""
    require(policy.label(worktree), "Choose a Git worktree.")
    require(
        policy.label(remote)
        and "/" not in remote
        and not remote.startswith("-")
        and read(worktree, "check-ref-format", f"refs/remotes/{remote}/HEAD") == "",
        "Use a single Git remote name.",
    )
    require(
        read(worktree, "rev-parse", "--is-inside-work-tree", "--show-prefix") == "true",
        "Choose the root directory of a Git worktree.",
    )
    source = read(worktree, "symbolic-ref", "--quiet", "HEAD")
    branch = source.removeprefix("refs/heads/") if source else None
    require(branch is None or policy.label(branch), "Unreadable current branch name.")
    head = read(worktree, "show-ref", "--head", "--verify", "--hash", "HEAD")
    name = branch_name(worktree, remote, target)
    if not is_commit(head) or read(worktree, "cat-file", "-t", head) != "commit":
        head = None
    result = dict(
        schema="dailies.branch-distance.v1",
        observed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        remote=remote,
        branch=branch,
        head=head,
        target=name,
        target_commit=None,
        target_source="explicit" if target else "cached-default",
        freshness="unknown",
        ahead=None,
        behind=None,
        status="unknown",
        reason=None,
    )

    def unknown(reason: str) -> dict:
        return dict(result, reason=reason)

    if not head:
        return unknown("missing-head")
    if not name:
        return unknown("missing-default")
    ref = f"refs/remotes/{remote}/{name}"
    base = read(worktree, "show-ref", "--verify", "--hash", ref)
    if (
        not is_commit(base)
        or read(worktree, "cat-file", "-t", base) != "commit"
        or read(worktree, "symbolic-ref", "--quiet", ref)
    ):
        return unknown("missing-target")
    result["target_commit"] = base
    shallow = read(worktree, "rev-parse", "--is-shallow-repository")
    if shallow != "false":
        return unknown("shallow" if shallow == "true" else "incomplete")
    if not is_commit(read(worktree, "merge-base", head, base)):
        return unknown("no-base")
    counts = (
        read(worktree, "rev-list", "--count", "--left-right", head + "..." + base, "--") or ""
    ).split()
    if len(counts) != 2 or not all(c.isdecimal() for c in counts):
        return unknown("incomplete")
    if (
        read(worktree, "show-ref", "--head", "--verify", "--hash", "HEAD") != head
        or read(worktree, "symbolic-ref", "--quiet", "HEAD") != source
        or read(worktree, "show-ref", "--verify", "--hash", ref) != base
        or read(worktree, "symbolic-ref", "--quiet", ref)
        or (not target and branch_name(worktree, remote, None) != name)
    ):
        return unknown("changed")
    ahead, behind = map(int, counts)
    return dict(result, ahead=ahead, behind=behind, status="compared")


def show(result: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(result))
    else:
        print(f"Local Git refs · {result['observed_at']} · remote freshness unknown")
        source = result["branch"] or ("Detached HEAD" if result["head"] else "HEAD")
        target = result["target"] or "HEAD"
        print(f"{source} → {result['remote']}/{target} · {result['target_source']}")
        if result["reason"]:
            print("Distance unknown · " + UNKNOWN[result["reason"]])
        else:
            print(f"{result['ahead']} ahead · {result['behind']} behind")
            print(f"{result['head']} → {result['target_commit']}")
    return int(result["status"] == "unknown")
