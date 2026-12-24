"""Check every new commit against the Dailies issue tracker. Requires GitHub CLI."""

import argparse
import json
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

REPO = "troylar/dailies"
MAIN = "refs/remotes/origin/main"
ZERO = "0" * 40
# A bare number in ordinary prose could be a row, test case or sample count.
ISSUE = rf"(?:{re.escape(REPO)})?#[1-9][0-9]*\b"
REFERENCES = re.compile(
    r"\b(?:refs?|references?|fix(?:es|ed)?|close[sd]?|resolve[sd]?|related to)\b:?[ \t]+"
    rf"{ISSUE}(?:(?:,[ \t]*(?:and[ \t]+)?|[ \t]+and[ \t]+){ISSUE})*",
    re.I,
)
QUALIFIED = re.compile(rf"(?<![\w./#-]){re.escape(REPO)}#([1-9][0-9]*)\b", re.I)
# Existing main, merged branch tips and PR 3 predate the reference requirement. The last two are merge
# commits that reached main without a reference. A release tag checks the whole history, so they count here.
BACKFILL = {
    "51559bd24b4c0620edabd990560fede3d617b947": "11",
    "4beed4034d5a4a310b7e7687f8a1c36c5e0681d6": "11",
    "77bb85620303c1d110fa45fd1bc883b41e976261": "11",
    "2fc99e210be110a4c64d7e6b4230fedc95e67f4a": "11",
    "c1e46979c3e27372aa2b2a4153ab7c4f4dc15ed7": "11",
    "b13405af0322d4aa5137d98ce0354c73f650fd8f": "10",
    "2af54655110137446597f6b3c5672bdb700bcc8c": "10",
    "436756bcd0249b60a423156831ba6085e9a3bab3": "518",
    "3d0bf57a03343383ff962d4a709d632bf5bf8d6f": "584",
}


@lru_cache(maxsize=None)
def is_issue(number):
    try:
        result = subprocess.check_output(
            ["gh", "api", f"repos/{REPO}/issues/{number}"], text=True, timeout=30, stderr=subprocess.PIPE
        )
    except subprocess.CalledProcessError as exc:
        if "HTTP 404" in (exc.stderr or ""):
            return False
        raise
    item = json.loads(result)
    return (
        "pull_request" not in item and item.get("html_url") == f"https://github.com/{REPO}/issues/{number}"
    )


def check(sha, message, lookup=is_issue):
    numbers = [
        number for group in REFERENCES.findall(message) for number in re.findall(r"#([0-9]+)", group)
    ]
    numbers.extend(QUALIFIED.findall(message))
    if sha in BACKFILL:
        numbers.append(BACKFILL[sha])
    if not any(lookup(n) for n in dict.fromkeys(numbers)):
        raise ValueError(f"{sha}: include a real Dailies issue, e.g. Refs #7. A PR alone does not count.")


def is_ancestor(older, newer):
    # Exit 128 (a missing object) also means the commit cannot bound the range.
    result = subprocess.run(["git", "merge-base", "--is-ancestor", older, newer], capture_output=True)
    return result.returncode == 0


def has_ref(ref):
    return (
        subprocess.run(["git", "rev-parse", "--verify", "--quiet", ref], capture_output=True).returncode
        == 0
    )


def commits(base, head, main_push=False, pull_request=False):
    for rev in (base, head) if base else (head,):
        if not re.fullmatch("[a-f0-9]{40}", rev):
            raise ValueError("Expected full git SHAs")
    excludes = []
    if base:
        usable = base != ZERO and is_ancestor(base, head)
        if usable or (pull_request and base != ZERO):
            # A PR target bounds the range even after the two histories diverge.
            excludes.append(base)
        if main_push:
            # A push to main checks exactly its own new commits.
            if not usable:
                raise ValueError(f"The previous main tip {base} is not an ancestor of {head}.")
        elif has_ref(MAIN):
            # Topic pushes, PRs and merge queues skip what main already holds.
            excludes.append(MAIN)
            if not usable and not pull_request and base != ZERO:
                print(
                    f"Base {base} is not an ancestor of the head; checking commits not on origin/main.",
                    file=sys.stderr,
                )
        elif not excludes:
            raise ValueError(f"{MAIN} is missing; run `git fetch origin main` to bound the range.")
    shas = subprocess.check_output(["git", "rev-list", head, *(f"^{rev}" for rev in excludes)], text=True)
    return messages(shas.splitlines())


def messages(shas):
    for sha in shas:
        yield sha, subprocess.check_output(["git", "show", "-s", "--format=%B", sha], text=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--message", type=Path, help="check a proposed commit message file")
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument(
        "--main-push",
        action="store_true",
        help="the range is a push to main: check it even if main holds it",
    )
    parser.add_argument(
        "--pull-request",
        action="store_true",
        help="the base is a PR target: exclude it even if the histories have diverged",
    )
    args = parser.parse_args()
    if args.message:
        found = [("commit", args.message.read_text(encoding="utf-8"))]
    elif args.head:
        try:
            found = commits(args.base, args.head, args.main_push, args.pull_request)
        except (ValueError, subprocess.SubprocessError, OSError) as exc:
            raise SystemExit(f"Could not select commits to check. {exc}") from exc
    else:
        parser.error("Use --message or --head with an optional --base")
    for sha, message in found:
        try:
            check(sha, message)
        except (ValueError, subprocess.SubprocessError, OSError) as exc:
            raise SystemExit(f"{sha}: could not confirm a Dailies issue. {exc}") from exc
        print(f"{sha} linked")


if __name__ == "__main__":
    main()
