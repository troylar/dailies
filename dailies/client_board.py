"""Render an offline priority board from a deliberately authored client handoff."""

import hashlib
import json
import re
from pathlib import Path

from . import policy, privacy, rollouts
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
    reviewer = sub.add_parser(
        "client-priority", help="Review or accept a downloaded client priority request"
    )
    reviewer.add_argument("file", help="current curated board YAML")
    reviewer.add_argument("request", help="downloaded priority request JSON")
    reviewer.add_argument("--accept", metavar="REVIEW_DIGEST")
    reviewer.add_argument("-o", "--output", help="new YAML file for the next revision")
    reviewer.add_argument("--json", action="store_true")
    feedback_reader = sub.add_parser(
        "client-feedback", help="Review offline client notes for a curated board"
    )
    feedback_reader.add_argument("file", help="curated board YAML")
    feedback_reader.add_argument("feedback", help="downloaded client feedback JSON")
    feedback_reader.add_argument("--json", action="store_true")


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
    data = json.dumps(dict(board, digest=digest(board)), ensure_ascii=True).replace("<", r"\u003c")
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


def digest(value: dict) -> str:
    return hashlib.sha256(rollouts.encoded(value)).hexdigest()


def read_json(path: Path, limit: int, label: str) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, f"Keep {label} within {limit // 1024} KiB.")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=policy.unique_object)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise policy.ConfigError(f"Use valid UTF-8 {label} JSON with unique keys.") from exc


def check_board(document: dict, board: dict) -> None:
    require(
        document["board"] == board["name"]
        and type(document["baseRevision"]) is int
        and document["baseRevision"] == board["revision"]
        and document["boardDigest"] == digest(board),
        "The file refers to a different board revision. Review it against the exported board.",
    )


def read_request(path: Path, board: dict) -> dict:
    request = read_json(path, 8192, "priority requests")
    require(
        isinstance(request, dict)
        and request.keys() == {"version", "board", "baseRevision", "boardDigest", "orderedStories"}
        and type(request["version"]) is int
        and request["version"] == 2,
        "Download a version 2 request from the current client board.",
    )
    check_board(request, board)
    expected = {story["id"] for story in board["stories"]}
    proposed = request["orderedStories"]
    require(
        isinstance(proposed, list)
        and len(proposed) == len(expected)
        and all(isinstance(ident, str) for ident in proposed)
        and set(proposed) == expected,
        "The request must contain each current story ID exactly once.",
    )
    return request


def review(file: str, request: str, accept: str | None, output: str | None, as_json: bool) -> None:
    require(bool(accept) == bool(output), "Use --accept REVIEW_DIGEST and --output together.")
    board = read(Path(file).expanduser())
    proposal = read_request(Path(request).expanduser(), board)
    review_digest = digest(proposal)
    stories = {story["id"]: story for story in board["stories"]}
    initial = {ident: position for position, ident in enumerate(stories, 1)}
    ordered = proposal["orderedStories"]
    moves = [
        dict(id=ident, title=stories[ident]["title"], previous=initial[ident], requested=position)
        for position, ident in enumerate(ordered, 1)
        if initial[ident] != position
    ]
    report = dict(board=board["name"], base_revision=board["revision"], digest=review_digest, moves=moves)
    if output:
        require(accept == review_digest, "Review digest changed. Read the request again before accepting.")
        require(moves and board["revision"] < 10**9, "Acceptance needs a changed order and a new revision.")
        destination = Path(output).expanduser()
        require(destination.suffix.lower() in (".yaml", ".yml"), "Choose a new YAML output file.")
        updated = dict(board, revision=board["revision"] + 1, stories=[stories[ident] for ident in ordered])
        # JSON is valid YAML. A new file keeps the reviewed revision available.
        body = json.dumps(updated, ensure_ascii=False, indent=2) + "\n"
        require(
            len(body.encode("utf-8")) <= 65_536, "Shorten the curated board before accepting this request."
        )
        rollouts.private_file(destination, lambda temp: temp.write_text(body, encoding="utf-8"))
        report.update(accepted_revision=updated["revision"], file=str(destination))
    if as_json:
        print(json.dumps(report))
    else:
        print(f"{board['name']} · revision {board['revision']}")
        for move in moves:
            print(f"  {move['id']} · {move['title']} · {move['previous']} → {move['requested']}")
        if output:
            print(f"Accepted priority revision {report['accepted_revision']} · {output}")
        else:
            print(f"Review digest · {review_digest}")


def feedback(file: str, feedback: str, as_json: bool) -> None:
    board = read(Path(file).expanduser())
    document = read_json(Path(feedback).expanduser(), 128 * 1024, "client feedback")
    require(
        isinstance(document, dict)
        and document.keys() == {"version", "board", "baseRevision", "boardDigest", "notes"}
        and type(document["version"]) is int
        and document["version"] == 1,
        "Download feedback from a client board.",
    )
    check_board(document, board)
    notes = document["notes"]
    require(isinstance(notes, list) and 1 <= len(notes) <= 20, "Provide 1–20 client notes.")
    titles = {story["id"]: story["title"] for story in board["stories"]}
    items = []
    for note in notes:
        require(
            isinstance(note, dict)
            and note.keys() == {"story", "text"}
            and isinstance(note["story"], str)
            and note["story"] in titles,
            "Each note must name one story on the exported board.",
        )
        value = note["text"]
        require(
            isinstance(value, str)
            and 1 <= len(value) <= 1200
            and value.strip()
            and value.replace("\n", "").isprintable(),
            "Use 1–1,200 printable characters per note. Line breaks are allowed.",
        )
        items.append(dict(story=note["story"], title=titles[note["story"]], text=value))
    privacy.screen(items, "client feedback")
    if as_json:
        print(json.dumps(dict(board=board["name"], revision=board["revision"], notes=items)))
    else:
        print(f"{board['name']} · revision {board['revision']} · client feedback")
        for item in items:
            print(f"  {item['story']} · {item['title']}")
            for line in item["text"].split("\n"):
                print(f"    {line}")
