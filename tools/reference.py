"""Generate the command reference directly from Dailies' argument parser."""

import argparse
import sys
from pathlib import Path

from dailies.cli import parser

GROUPS = {
    "Find work": "demo watch list attention show users milestones",
    "Plan and update": "plan link add start note wait pause resume done result drop reopen",
    "Time a workflow": "flow begin pulse end time activity",
    "Trace the day": "today timeline session sessions",
    "Review and deliver": "config defaults stages stage delivery pr prs review gate",
    "Report and integrate": "publish events hook record",
}


def reference():
    cli = parser()
    commands = next(a for a in cli._actions if isinstance(a, argparse._SubParsersAction))
    descriptions = {a.dest: a.help for a in commands._choices_actions}
    lines = [
        "# Command reference",
        "",
        f"Use these {len(commands.choices)} commands with `dailies` or `python -m dailies`.",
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
            if name == "milestones":
                lines.extend(["See [project milestones](milestones.md) for a working YAML example.", ""])
                actions = next(a for a in cmd._actions if isinstance(a, argparse._SubParsersAction))
                for child in actions.choices.values():
                    lines.extend(
                        [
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


if __name__ == "__main__":
    target = Path("docs/commands.md")
    content = reference()
    if "--check" in sys.argv:
        if target.read_text(encoding="utf-8") != content:
            raise SystemExit("Update docs/commands.md with python -m tools.reference")
    else:
        target.write_text(content, encoding="utf-8")
