"""Render an offline priority board from a deliberately authored client handoff."""

import base64
import binascii
import getpass
import hashlib
import html
import io
import json
import os
import re
from contextlib import closing
from pathlib import Path

from . import artifacts, discussions, file_limits, policy, privacy, rollouts
from .publishing import write_snapshot
from .tracker import require

TEMPLATE = Path(__file__).with_name("static") / "client-board.html"
FIELDS = {"id", "title", "status", "description", "update", "note"}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")


def register(sub):
    command = sub.add_parser("client-board", help="Build an offline board from a curated YAML file")
    command.add_argument("file")
    command.add_argument("-o", "--output", required=True)
    mode = command.add_mutually_exclusive_group()
    mode.add_argument(
        "--receipt",
        nargs=2,
        metavar=("PREVIOUS", "REQUEST"),
        help="show verified priority changes from a previous board and request",
    )
    mode.add_argument(
        "--rehearse", action="store_true", help="enable simulated decisions on a practice board"
    )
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
    feedback_reader.add_argument(
        "--report", help="write a new offline HTML review with cleaned screenshots"
    )
    feedback_reader.add_argument(
        "--link", metavar="ISSUE", help="preview linking one note to a local issue"
    )
    feedback_reader.add_argument("--note", type=int, metavar="N", help="1-based note position")
    feedback_reader.add_argument("--accept", metavar="REVIEW_DIGEST", help="apply the reviewed link")
    feedback_reader.add_argument("--json", action="store_true")


def text(value: object, limit: int, *, optional: bool = False) -> bool:
    return (optional and value == "") or (policy.label(value) and len(value) <= limit)


def validate_messages(messages: object, published: set[str]) -> None:
    """A reply must follow its parent on this story. IDs identify one message per board."""
    require(isinstance(messages, list) and len(messages) <= 20, "Use up to 20 shared messages per story.")
    earlier = set()
    for row in messages:
        require(
            isinstance(row, dict)
            and row.keys() - {"replyTo"} == {"id", "author", "text"}
            and isinstance(row["id"], str)
            and ID.fullmatch(row["id"])
            and row["id"] not in published
            and row["author"] in ("client", "team")
            and text(row["text"], 800),
            "Choose a unique message ID, client or team author and up to 800 printable characters.",
        )
        if "replyTo" in row:
            require(
                isinstance(row["replyTo"], str) and row["replyTo"] in earlier,
                "Reply to an earlier message on the same story.",
            )
        earlier.add(row["id"])
        published.add(row["id"])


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
    published = set()
    for story in stories:
        require(
            isinstance(story, dict) and story.keys() - {"messages"} == FIELDS,
            "Each story needs id, title, status, description, update and note.",
        )
        validate_messages(story.get("messages", []), published)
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


def export(
    file: str, output: str, as_json: bool, *, receipt: list[str] | None = None, rehearse: bool = False
) -> None:
    source = Path(file).expanduser()
    destination = Path(output).expanduser()
    require(destination.suffix.lower() == ".html", "Choose an .html output file.")
    require(destination.resolve() != source.resolve(), "Choose an output separate from the YAML file.")
    board = read(source)
    report = dict(file=str(destination), revision=board["revision"], stories=len(board["stories"]))
    if rehearse:
        report["rehearse"] = True
    if receipt:
        previous, request = (Path(name).expanduser() for name in receipt)
        require(
            destination.resolve() not in (previous.resolve(), request.resolve()),
            "Keep receipt inputs separate from the output.",
        )
        before = read(previous)
        proposal = read_request(request, before)
        expected, moves = priority_change(before, proposal["orderedStories"])
        require(
            moves and board == expected, "Use the exact next board created by accepting this changed order."
        )
        report["receipt"] = dict(previous=before["revision"], moves=moves)
    # An HTML parser recognizes closing script tags before parsing JavaScript.
    # Escape literal opening brackets even inside JSON strings.
    data = json.dumps(
        dict(board, digest=digest(board), receipt=report.get("receipt"), rehearse=rehearse),
        ensure_ascii=True,
    ).replace("<", r"\u003c")
    write_snapshot(
        destination, TEMPLATE.read_text(encoding="utf-8").replace("__DAILIES_CLIENT_BOARD__", data)
    )
    if as_json:
        print(json.dumps(report))
    else:
        print(f"Offline client board · {destination}")
        if receipt:
            print(f"Priority receipt · revision {before['revision']} → {board['revision']}")
        if rehearse:
            print("Practice only · simulated decisions enabled")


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


def priority_change(board: dict, ordered: list[str]) -> tuple[dict, list]:
    stories = {story["id"]: story for story in board["stories"]}
    initial = {ident: position for position, ident in enumerate(stories, 1)}
    moves = [
        dict(id=ident, title=stories[ident]["title"], previous=initial[ident], requested=position)
        for position, ident in enumerate(ordered, 1)
        if initial[ident] != position
    ]
    updated = dict(board, revision=board["revision"] + 1, stories=[stories[ident] for ident in ordered])
    return updated, moves


def review(file: str, request: str, accept: str | None, output: str | None, as_json: bool) -> None:
    require(bool(accept) == bool(output), "Use --accept REVIEW_DIGEST and --output together.")
    board = read(Path(file).expanduser())
    proposal = read_request(Path(request).expanduser(), board)
    review_digest = digest(proposal)
    updated, moves = priority_change(board, proposal["orderedStories"])
    report = dict(board=board["name"], base_revision=board["revision"], digest=review_digest, moves=moves)
    if output:
        require(accept == review_digest, "Review digest changed. Read the request again before accepting.")
        require(moves and board["revision"] < 10**9, "Acceptance needs a changed order and a new revision.")
        destination = Path(output).expanduser()
        require(destination.suffix.lower() in (".yaml", ".yml"), "Choose a new YAML output file.")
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


def screenshot(encoded: object) -> bytes:
    message = "Use one preview PNG or JPEG per note, up to 1 MiB and 1,024 pixels per side."
    require(isinstance(encoded, str) and 0 < len(encoded) <= 1_398_104, message)
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        require(False, message)
    require(0 < len(raw) <= 1024 * 1024, message)
    try:
        from PIL import Image
    except ImportError as exc:
        raise policy.ConfigError(
            "Install the optional Dailies photos extra to review screenshots."
        ) from exc
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG")) as image:
            require(
                0 < image.width <= 1024
                and 0 < image.height <= 1024
                and not getattr(image, "is_animated", False),
                message,
            )
            # Copy pixels into a new image so metadata and original bytes are omitted.
            clean = Image.new("RGB", image.size)
            clean.paste(image.convert("RGB"))
            rendered = io.BytesIO()
            clean.save(rendered, format="PNG")
            return rendered.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise policy.ConfigError(message) from exc


def reply_label(item: dict) -> str:
    """Review context comes only from the matching, curated board."""
    if "replyTo" not in item:
        return ""
    context = item["context"]
    return f"Reply to {context['author']} · {item['replyTo']} · {context['text']}"


def review_html(board: dict, items: list, images: dict) -> str:
    escape = html.escape
    rows = []
    for index, item in enumerate(items):
        picture = ""
        if index in images:
            data = base64.b64encode(images[index]).decode("ascii")
            picture = f'<img alt="Client screenshot for {escape(item["story"])}" src="data:image/png;base64,{data}">'
        label = reply_label(item)
        context = f"<p><b>{escape(label)}</b></p>" if label else ""
        rows.append(
            f"<article><h2>{escape(item['story'])} · {escape(item['title'])}</h2>"
            f"{context}<p>{escape(item['text'])}</p>{picture}</article>"
        )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
        'content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" '
        'content="default-src &apos;none&apos;; img-src data:; style-src &apos;unsafe-inline&apos;">'
        "<title>Client feedback · Dailies</title>"
        "<style>:root{color-scheme:light dark}body{max-width:760px;margin:auto;padding:5vw;"
        "font:16px/1.55 system-ui}h1{font:clamp(2rem,5vw,4rem) Georgia,serif}"
        "article{border-top:1px solid gray;padding-bottom:1rem}p{white-space:pre-wrap;"
        "overflow-wrap:anywhere}img{max-width:100%;height:auto;border:1px solid gray}</style>"
        f"<main><h1>{escape(board['name'])}</h1><p>Client feedback · Revision {board['revision']}</p>"
        + "".join(rows)
        + "</main></html>"
    )


def feedback(
    file: str,
    feedback: str,
    report: str | None,
    as_json: bool,
    link: str | None = None,
    note: int | None = None,
    accept: str | None = None,
    origin: str | None = None,
) -> None:
    require(
        (bool(link) == (note is not None) and (not accept or link)) and (not link or not report),
        "Use --link ISSUE with --note N. Use --accept only after previewing and --report separately.",
    )
    board = read(Path(file).expanduser())
    document = read_json(Path(feedback).expanduser(), 17 * 256 * 1024, "client feedback")
    require(
        isinstance(document, dict)
        and document.keys() == {"version", "board", "baseRevision", "boardDigest", "notes"}
        and type(document["version"]) is int
        and document["version"] in (1, 2, 3),
        "Download feedback from a client board.",
    )
    check_board(document, board)
    notes = document["notes"]
    require(isinstance(notes, list) and 1 <= len(notes) <= 20, "Provide 1–20 client notes.")
    titles = {story["id"]: story["title"] for story in board["stories"]}
    messages = {
        (story["id"], row["id"]): row for story in board["stories"] for row in story.get("messages", [])
    }
    allowed = {"story", "text"}
    if document["version"] >= 2:
        allowed.add("screenshot")
    if document["version"] == 3:
        allowed.add("replyTo")
    items = []
    images = {}
    for index, entry in enumerate(notes):
        require(
            isinstance(entry, dict)
            and {"story", "text"} <= entry.keys() <= allowed
            and isinstance(entry["story"], str)
            and entry["story"] in titles,
            "Each note must name one story on the exported board.",
        )
        value = entry["text"]
        require(
            isinstance(value, str)
            and len(value) <= 1200
            and (
                (value.strip() and value.replace("\n", "").isprintable())
                or (not value and "screenshot" in entry)
            ),
            "Include a screenshot or up to 1,200 printable note characters. Line breaks are allowed.",
        )
        item = dict(story=entry["story"], title=titles[entry["story"]], text=value)
        if "replyTo" in entry:
            target = entry["replyTo"]
            require(
                isinstance(target, str) and (item["story"], target) in messages,
                "Reply to a published message on the selected story.",
            )
            parent = messages[item["story"], target]
            item.update(replyTo=target, context=dict(author=parent["author"], text=parent["text"]))
        if "screenshot" in entry:
            require(len(images) < 3, "Provide at most three screenshots per feedback file.")
            images[index] = screenshot(entry["screenshot"])
            item["screenshot"] = dict(format="png", bytes=len(images[index]))
        items.append(item)
    privacy.screen(items, "client feedback")
    if link:
        require(1 <= note <= len(items), "Choose a note by its position in the feedback file.")
        image = images.get(note - 1)
        selected = items[note - 1]
        preview_digest = digest(
            dict(
                board=document["boardDigest"],
                revision=board["revision"],
                issue=link,
                position=note,
                note=selected,
                screenshot=hashlib.sha256(image).hexdigest() if image else None,
            )
        )
        result = dict(issue=link, revision=board["revision"], note=note, digest=preview_digest, **selected)
        if accept:
            require(accept == preview_digest, "Review digest changed. Preview the issue and note again.")
            result.update(import_note(link, board["revision"], selected, image, preview_digest, origin))
        print(json.dumps(result) if as_json else describe_link(result))
        return
    if report:
        destination = Path(report).expanduser()
        require(destination.suffix.lower() == ".html", "Choose a new .html review file.")
        rollouts.private_file(
            destination, lambda temp: temp.write_text(review_html(board, items, images), encoding="utf-8")
        )
    if as_json:
        result = dict(board=board["name"], revision=board["revision"], notes=items)
        if report:
            result["report"] = report
        print(json.dumps(result))
    else:
        print(f"{board['name']} · revision {board['revision']} · client feedback")
        for item in items:
            print(f"  {item['story']} · {item['title']}")
            if label := reply_label(item):
                print(f"    {label}")
            for line in item["text"].split("\n"):
                print(f"    {line}")
            if "screenshot" in item:
                print("    Screenshot available in the HTML review")
        if report:
            print(f"Offline review · {report}")


def describe_link(result: dict) -> str:
    if "message" in result:
        state = "Already linked" if result.get("duplicate") else "Linked"
        return f"{state} · {result['issue']} · {result['link']}"
    label = reply_label(result)
    context = f"{label}\n" if label else ""
    image = " · Includes screenshot" if result.get("screenshot") else ""
    return (
        f"Link preview · {result['story']} → {result['issue']}{image}\n"
        f"{context}{result['text']}\nReview digest · {result['digest']}"
    )


def import_note(key, revision, item, image, receipt, origin):
    from .storage import Store

    path = os.environ.get("DAILIES_DB") or "~/.local/share/dailies/dailies.db"
    user = os.environ.get("DAILIES_USER") or getpass.getuser()
    store = Store(path, existing=True)
    with closing(store.db):
        store.origin = origin or "Client feedback"
        if os.getenv("DAILIES_SESSION") and os.getenv("DAILIES_FEATURE"):
            store.binding = (os.environ["DAILIES_FEATURE"], os.environ["DAILIES_SESSION"])
        changes = store.write(
            key,
            "client-feedback",
            user,
            user=user,
            feedback_revision=revision,
            item=item,
            image=image,
            receipt=receipt,
        )
        result = changes[-1]["payload"]
        return {**result, "link": discussions.link(result["message"])}


def record_feedback(store, feature, at, actor, *, user, feedback_revision, item, image, receipt):
    """Create one thread and its optional attachment under the same SQLite writer lock."""
    key = feature.key
    require(key, "Unknown issue.")
    discussions.ensure(store.db)
    previous = store.db.execute(
        "SELECT id,file FROM messages WHERE feature=? AND request=? ORDER BY id LIMIT 1", (key, receipt)
    ).fetchone()
    if previous:
        return [
            dict(payload=dict(action="new", message=previous[0], attachment=previous[1], duplicate=True))
        ]
    changes = []
    attachment = None
    if image:
        stored = artifacts.change(
            store.db,
            key,
            author=user,
            at=at,
            origin=store.origin,
            rules=file_limits.effective(store.db, feature, at, measure=True),
            add=(f"client-{item['story']}-{receipt[:12]}.png", image),
        )
        attachment = stored["attachment"]
        changes = feature.change("record", at, actor, user, topic=artifacts.TOPIC, payload=stored)
        changes[0].update(detail="Client feedback screenshot", check_in=True)
    title = f"Client feedback · {item['story']} · board revision {feedback_revision}"
    if "replyTo" in item:
        title += f" · reply to {item['replyTo']}"
    body = item["text"].strip() or "Client screenshot"
    message = discussions.change(
        store.db,
        feature,
        at,
        store.origin,
        op="new",
        user=user,
        target=title,
        text=body,
        file=attachment,
        request_id=receipt,
    )
    message["attachment"] = attachment
    event = feature.change("record", at, actor, user, topic=discussions.TOPIC, payload=message)
    event[0].update(detail="Client feedback linked", check_in=True)
    changes.extend(event)
    return changes
