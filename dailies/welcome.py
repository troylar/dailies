"""Shared terminal typography for the first run and change history."""

import shutil
import sys
import textwrap

from .dashboard import cell, ink, row, surface, width

# Three rows of half-block lettering like the dashboard's rising progress mark.
WORDMARK = (
    "█▀▀▄  ▄▀▀▄  ▀█▀  █    ▀█▀  █▀▀  ▄▀▀",
    "█  █  █▄▄█   █   █     █   █▀▀  ▀▀▄",
    "█▄▄▀  █  █  ▄█▄  █▄▄  ▄█▄  █▄▄  ▄▄▀",
)


def heading(title, caption, size):
    if size < 65:
        return [row(ink("DAILIES", "mint", True), ink(title, "ink", True), size), ink(caption, "muted")]
    return [
        row(ink(line, tone, True), ink(text, "ink" if i == 1 else "muted", i == 1), size)
        for i, (line, tone, text) in enumerate(
            zip(WORDMARK, ("mint", "mint", "sky"), ("", title, caption), strict=True)
        )
    ]


def frame(lines, size):
    return [surface("  " + cell(line, size) + "  ", size + 4) for line in ["", *lines, ""]]


def columns():
    return min(90, max(26, shutil.get_terminal_size().columns - 5))


def print_lines(lines):
    print("\n".join(lines))


def wrapped(text, size):
    return textwrap.wrap(text, width=size, break_on_hyphens=False)


def picker(rows, selected, project, size):
    lines = heading("Connect your assistants", "1 / 2   Choose", size)
    lines += [
        "",
        row(ink(project, "ink", True), ink(f"{len(selected)} selected", "mint"), size),
        ink("─" * size, "rule"),
    ]
    for i, item in enumerate(rows, 1):
        chosen = item["id"] in selected
        mark = ink("[x]", "mint", True) if chosen else ink("[ ]", "muted")
        label = (
            ink(str(i), "sky", True)
            + "  "
            + mark
            + " "
            + ink(item["name"], "ink" if chosen else "text", chosen)
        )
        state = "CLI found" if item["executable"] else "CLI missing"
        if item["status"] != "missing":
            state = item["status"] + " · " + state
        lines.append(
            row(label, ink(state, "mint" if item["executable"] else "peach"), size)
            if width(label) + width(state) < size
            else label
        )
    lines += [
        "",
        *wrapped("Choose by number. You can also install skills for an editor without its CLI.", size),
        "",
        ink("1–5 toggle   a all   q quit", "muted"),
        ink("Enter  review files", "mint", True),
    ]
    return frame(lines, size)


def review(rows, root, size):
    paths = {item["skill"]: item["status"] for item in rows}
    lines = heading("Review project files", "2 / 2   Confirm", size)
    lines += ["", *wrapped(str(root), size), ink("─" * size, "rule")]
    for path, state in paths.items():
        label = {"ready": "keep", "missing": "create"}.get(state, state)
        lines += [
            ink(s, "sky" if label == "create" else "peach") for s in wrapped(f"{label:<9} {path}", size)
        ]
    if any(state not in ("ready", "missing") for state in paths.values()):
        return frame(
            [*lines, "", *wrapped("Resolve conflicts before continuing. No changes made.", size)], size
        )
    lines += [
        "",
        *wrapped(
            "Only the listed skills will be added. Existing files and your database stay untouched.", size
        ),
        "",
        ink("y add    b back    q quit", "mint", True),
    ]
    return frame(lines, size)


def choose(rows, root):
    selected = {r["id"] for r in rows if r["executable"] or r["status"] == "ready"}
    try:
        while True:
            size = columns()
            print_lines(picker(rows, selected, root.name, size))
            action = input("  Choose  › ").strip().lower()
            if action == "q":
                return []
            if action == "a":
                selected = {r["id"] for r in rows}
            elif action and all(n in "12345" for n in action):
                selected.symmetric_difference_update(rows[int(n) - 1]["id"] for n in action)
            elif not action and selected:
                items = [r for r in rows if r["id"] in selected]
                print_lines(review(items, root, size))
                if any(r["status"] not in ("ready", "missing") for r in items):
                    return None
                answer = input("  Install  › ").strip().lower()
                if answer == "y":
                    return [r["id"] for r in items]
                if answer != "b":
                    return []
            else:
                print("  Enter a number from 1 to 5 or a for all.")
    except (EOFError, KeyboardInterrupt):
        print("\n  Setup cancelled.")
        return []


def ready(rows):
    size = columns()
    lines = heading("Ready to track work", "Setup complete", size)
    lines += [
        "",
        *wrapped(
            "Try dailies demo in memory. For real work, check dailies info before opening an older database.",
            size,
        ),
        "",
        ink("01  Choose a new issue", "sky", True),
    ]
    commands = ['dailies plan APP-42 "Invite a user" --project Portal']
    available = next((item for item in rows if item["executable"]), None)
    if available:
        commands.append("dailies run APP-42 " + available["id"])
    else:
        commands.append('dailies add APP-42 "Draft invitation"')
    for cmd in commands:
        lines += [ink(part, "mint", True) for part in wrapped(cmd, size)]
    lines += [
        "",
        ink("02  In a second terminal", "sky", True),
        ink("dailies watch APP-42", "mint", True),
        "",
        *wrapped(
            "Ask your assistant to use the Dailies skill to add a task to APP-42. Watch it appear here.",
            size,
        ),
    ]
    print_lines(frame(lines, size))


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()
