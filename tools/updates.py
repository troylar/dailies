"""Render repository and offline release notes from the packaged changelog."""

from dailies.changelog import RELEASES


def updates(handbook):
    prefix = "" if handbook else "docs/"
    lines = [
        "# What’s new in Dailies",
        "",
        "Read the release notes offline with `dailies changelog`. Add `--json` for the same notes in a script. Neither command opens a database.",
        "",
        f"**Before trying the preview** · Check `dailies info` and [back up your database]({prefix}recovery.md#before-an-upgrade). The first command that opens an older store can upgrade it.",
        "",
    ]
    links = {
        "Setup": ("Connect an assistant", "assistants.md"),
        "Sessions": ("Hand off an issue", "assistants.md#switch-assistants"),
        "History": ("Read a work history", "changelog.md#what-changed-on-one-issue"),
        "Team policy": ("Try a rollback", "policies.md"),
        "Upgrade": ("Practice recovery", "recovery.md"),
        "Milestones": ("Plan a milestone", "milestones.md"),
        "Review": ("Check a review", "teams.md"),
    }
    for release in RELEASES:
        lines.extend([f"## {release['version']} · {release['status']}", "", f"**{release['title']}**", ""])
        for label, detail, command in release["changes"]:
            number = release["issues"][label]
            action, path = links[label]
            lines.extend(
                [
                    f"### {label}",
                    "",
                    detail,
                    "",
                    f"`{command}`",
                    "",
                    f"[{action}]({prefix}{path}) · [#{number}](https://github.com/troylar/dailies/issues/{number})",
                    "",
                ]
            )
    lines.extend(
        [
            "## Release verification",
            "",
            f"[How releases are tested and published]({prefix}releases.md) · [Git tags](https://github.com/troylar/dailies/tags) · [CI #12](https://github.com/troylar/dailies/issues/12) · [Versioning #13](https://github.com/troylar/dailies/issues/13) · [Publishing #14](https://github.com/troylar/dailies/issues/14)",
            "",
            "## In the terminal",
            "",
            f"[![Release notes with version, status, linked issues and example commands]({prefix}images/release.png)]({prefix}images/release.png)",
            "",
            "## What changed on one issue?",
            "",
            "Use `dailies changelog APP-42 --limit 6` for recent work in local time. The newest entry comes first. Use `dailies timeline APP-42` for every event, including heartbeats.",
            "",
            "Try the in-memory example. Riley started unit tests after the implementation stage was confirmed. Six tasks are complete. Four remain.",
            "",
            "<!-- walkthrough -->",
            "```sh",
            "dailies changelog",
            "dailies changelog GH-52 --demo --limit 6",
            "```",
            "",
            f"[![Six recent changes for GH-52 from a draft PR to running tests]({prefix}images/changes.png)]({prefix}images/changes.png)",
            "",
        ]
    )
    return "\n".join(lines)
