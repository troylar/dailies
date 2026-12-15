"""Render an offline priority board from a deliberately authored client handoff."""

import json
import re
from pathlib import Path

from . import policy, privacy
from .publishing import write_snapshot
from .tracker import require

TEMPLATE = Path(__file__).with_name("static") / "client-board.html"
FIELDS = {"id", "title", "status", "description", "update", "note"}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")


def register(sub):
    command = sub.add_parser("client-board", help="Build an offline board from a curated YAML file")
    command.add_argument("file")
    command.add_argument("-o", "--output", required=True)
    command.add_argument("--json", action="store_true")


def text(value: object, limit: int, *, optional: bool = False) -> bool:
    return (optional and value == "") or (policy.label(value) and len(value) <= limit)


def read(file: Path) -> dict:
    with file.open("rb") as stream:
        body = stream.read(65_537)
    require(len(body) <= 65_536, "Keep client board files within 64 KiB.")
    try:
        document = policy.load_yaml(body.decode("utf-8"))
    except (UnicodeDecodeError, policy.ConfigError) as exc:
        raise policy.ConfigError("Use UTF-8 YAML with explicit values and unique keys.") from exc
    require(
        isinstance(document, dict) and document.keys() == {"name", "revision", "stories"},
        "Specify name, revision and stories.",
    )
    revision = document["revision"]
    require(
        text(document["name"], 120) and type(revision) is int and 1 <= revision <= 10**9,
        "Use a board name and a revision from 1 to 1,000,000,000.",
    )
    stories = document["stories"]
    require(isinstance(stories, list) and 1 <= len(stories) <= 40, "Provide 1–40 curated stories.")
    ids = set()
    for story in stories:
        require(
            isinstance(story, dict) and story.keys() == FIELDS,
            "Each story needs id, title, status, description, update and note.",
        )
        ident = story["id"]
        require(
            isinstance(ident, str) and ID.fullmatch(ident) and ident not in ids,
            "Use distinct story IDs with letters, numbers, dashes or underscores.",
        )
        ids.add(ident)
        require(
            text(story["title"], 120)
            and text(story["status"], 40)
            and text(story["description"], 800)
            and text(story["update"], 800, optional=True)
            and text(story["note"], 800, optional=True),
            "Use short printable story fields.",
        )
    privacy.screen(document, "client board")
    return document


def export(file: str, output: str, as_json: bool) -> None:
    source = Path(file).expanduser()
    destination = Path(output).expanduser()
    require(destination.suffix.lower() == ".html", "Choose an .html output file.")
    require(destination.resolve() != source.resolve(), "Choose an output separate from the YAML file.")
    board = read(source)
    # An HTML parser recognizes closing script tags before parsing JavaScript.
    # Escape literal opening brackets even inside JSON strings.
    data = json.dumps(board, ensure_ascii=True).replace("<", r"\u003c")
    write_snapshot(
        destination, TEMPLATE.read_text(encoding="utf-8").replace("__DAILIES_CLIENT_BOARD__", data)
    )
    if as_json:
        print(
            json.dumps(
                dict(file=str(destination), revision=board["revision"], stories=len(board["stories"]))
            )
        )
    else:
        print(f"Offline client board · {destination}")
