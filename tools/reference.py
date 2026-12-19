"""Generate the command reference directly from Dailies' argument parser."""

import argparse
import json
import re
import sys
from pathlib import Path

from dailies import __version__
from dailies.changelog import RELEASES
from dailies.cli import GROUPS, parser
from tools.checkpoint import bundle, pending_notice
from tools.updates import updates


def feature_guide(text: str) -> str:
    """Keep the build marker current without regenerating hand-written examples."""
    release = RELEASES[0]
    marker = f"**Guide build · {release['version']} ({release['status'].lower()})**"
    updated, count = re.subn(r"(?m)^\*\*Guide build · [^*\n]+\*\*", marker, text)
    if count != 1:
        raise ValueError("Expected one guide build marker in docs/features.md")
    return updated


def reference():
    cli = parser()
    commands = next(a for a in cli._actions if isinstance(a, argparse._SubParsersAction))
    descriptions = {a.dest: a.help for a in commands._choices_actions}
    lines = [
        "# Command reference",
        "",
        f"Use these {len(commands.choices)} commands with `dailies` or `python -m dailies`.",
        "",
        f"This reference covers Dailies {RELEASES[0]['version']} ({RELEASES[0]['status'].lower()}). See "
        "[assistant sessions](assistants.md), [release notes](changelog.md), [managed policies](rollouts.md), [backup and restore](recovery.md). "
        "Check `dailies --version` before using those commands.",
        "",
        "Run `dailies COMMAND --help` for parameter details. Brackets indicate optional arguments. "
        "Replace FEATURE with a local key and TASK with the numeric task ID.",
        "",
        "For `time` and `hook`, append `--` followed by the executable and its arguments. "
        "See [timing a test](start.md#time-a-test-and-record-its-result) and [hooks](hooks.md).",
        "",
    ]
    seen = []
    for group, names in GROUPS.items():
        lines.extend([f"## {group}", ""])
        for name in names.split():
            seen.append(name)
            cmd = commands.choices[name]
            usage = " ".join(cmd.format_usage().split()[1:])
            lines.extend(
                [f"### {name}", "", descriptions[name].rstrip(".") + ".", "", "```text", usage, "```", ""]
            )
            if name == "repo-distance":
                lines.extend(["[Compare a local branch](repository-status.md#compare-a-local-branch)", ""])
            if name == "repo":
                lines.extend(
                    [
                        "[Refresh one Bitbucket Cloud pull request](repository-status.md#refresh-one-bitbucket-cloud-pull-request)",
                        "",
                    ]
                )
            if name == "repo-open":
                lines.extend(
                    ["[Find open pull requests](repository-status.md#find-open-pull-requests)", ""]
                )
            if name == "add":
                lines.extend(
                    [
                        "Use `--group` to nest tasks in a feature. `--milestone` remains an alias for `--group`. "
                        "Use `milestones` to plan project outcomes.",
                        "",
                    ]
                )
            if name == "team-grant":
                lines.extend(["[Set up one stream](team-dashboard.md#set-up-one-stream)", ""])
            if name == "team-suspend":
                lines.extend(
                    ["[Suspend an offline publisher](team-dashboard.md#suspend-an-offline-publisher)", ""]
                )
            if name == "team-compare":
                lines.extend(
                    ["[Compare offline positions](team-dashboard.md#compare-offline-positions)", ""]
                )
            if name == "team-outbox":
                lines.extend(["[Check queued files](team-dashboard.md#check-queued-files)", ""])
            if name == "team-dependency":
                lines.extend(["[Rank dependency impact](team-dashboard.md#rank-dependency-impact)", ""])
                lines.extend(["[Check a saved dashboard](team-dashboard.md#check-a-saved-dashboard)", ""])
                lines.extend(
                    ["[Compare multiple publishers](team-dashboard.md#compare-multiple-publishers)", ""]
                )
                lines.extend(
                    ["[Group shared dependencies](team-dashboard.md#group-shared-dependencies)", ""]
                )
                lines.extend(["[Reuse a confirmed match](team-dashboard.md#reuse-a-confirmed-match)", ""])
            if name == "team-progress":
                lines.extend(["[Inspect received issues](team-dashboard.md#inspect-received-issues)", ""])
                lines.extend(
                    ["[Compare a team dependency](team-dashboard.md#compare-a-team-dependency)", ""]
                )
            if name == "revoke-access":
                lines.extend(["[Review selected grants](hooks.md#revoke-reads-and-writes-together)", ""])
            if name == "writer":
                lines.extend(["[Post a progress note](hooks.md#post-a-progress-note)", ""])
            if name == "subscription":
                lines.extend(["[Poll a local subscription](hooks.md#poll-a-local-subscription)", ""])
            if name == "policy":
                lines.extend(["[Practice a rollback](policies.md) · [Run a team rollout](rollouts.md)", ""])
            if name == "backup":
                lines.extend(
                    [
                        "Read the selected database without upgrading it. Choose a new destination. "
                        "[Before an upgrade](recovery.md#before-an-upgrade).",
                        "",
                    ]
                )
            if name == "restore":
                lines.extend(
                    [
                        "The argument is the backup. Set `DAILIES_DB` to a new destination before "
                        "running this command. [Restore a database](recovery.md#recover-a-real-database).",
                        "",
                    ]
                )
            if name == "gate":
                lines.extend(
                    [
                        "A configured gate returns 0 on a local pass and 1 when blocked. "
                        "For automation inspect both JSON and stderr. [Interpret the result](agents.md#report-a-managed-review).",
                        "",
                    ]
                )
            if name == "milestones":
                lines.extend(["See [project milestones](milestones.md) for a working YAML example.", ""])
            if name in ("milestones", "policy", "team-grant", "team-dependency"):
                actions = next(a for a in cmd._actions if isinstance(a, argparse._SubParsersAction))
                for child in actions.choices.values():
                    lines.extend(
                        [
                            f"#### {child.prog}",
                            "",
                            child.description + ".",
                            "",
                            "```text",
                            " ".join(child.format_usage().split()[1:]),
                            "```",
                            "",
                        ]
                    )
    if sorted(seen) != sorted(commands.choices):
        raise ValueError("Update the groups to include every CLI command exactly once")
    return "\n".join(lines)


def main(argv=None, root="."):
    check = "--check" in (sys.argv[1:] if argv is None else argv)
    stale = []
    base = Path(root)

    def sync(name, expected):
        path = base / name
        data = expected if isinstance(expected, bytes) else expected.encode("utf-8")
        if not check:
            path.write_bytes(data)
        elif path.read_bytes() != data:
            stale.append(name)

    for name in ["CHANGELOG.md", "docs/changelog.md"]:
        sync(name, updates(name.startswith("docs/")))
    sync("dailies/static/releases.json", json.dumps(RELEASES, ensure_ascii=False, indent=2) + "\n")
    sync("dailies/SKILL.md", (base / "SKILL.md").read_bytes())
    sync("dailies/opencode.ts", bundle(__version__, (base / "opencode.ts").read_text(encoding="utf-8")))
    guide = (base / "docs/features.md").read_text(encoding="utf-8")
    sync("docs/features.md", feature_guide(guide))
    sync("docs/commands.md", reference())
    if stale:
        if not pending_notice(base):
            raise SystemExit(f"Update {', '.join(stale)} with python -m tools.reference")
        print(f"Stale until the next checkpoint: {', '.join(stale)}", file=sys.stderr)


if __name__ == "__main__":
    main()
