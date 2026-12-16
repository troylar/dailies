"""Explicit protected profile image imports. No remote references or original files persist."""

import base64
import getpass
import hashlib
import io
import os
import re
import stat
import sys
from http.client import HTTPSConnection
from pathlib import Path

from .tracker import Error, require

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 16_000_000
EDGE = 256
INVALID = "Choose a single JPEG or PNG up to 5 MiB and 16 megapixels."
CONSENT = "Gravatar will receive your email's SHA-256 hash and network address. This can identify you."


def mode(protected):
    value = os.getenv("DAILIES_PHOTOS", "local")
    return value if protected and value in ("local", "gravatar") else "initials"


def thumbnail(body):
    require(0 < len(body) <= MAX_BYTES, INVALID)
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise Error("Install the optional Dailies photos extra to import an image.") from None
    try:
        with Image.open(io.BytesIO(body), formats=("JPEG", "PNG")) as image:
            require(
                image.width * image.height <= MAX_PIXELS and not getattr(image, "is_animated", False),
                INVALID,
            )
            oriented = ImageOps.exif_transpose(image)
            cropped = ImageOps.fit(oriented.convert("RGBA"), (EDGE, EDGE), method=Image.Resampling.LANCZOS)
            clean = Image.new("RGB", (EDGE, EDGE), "#173442")
            clean.paste(cropped, mask=cropped.getchannel("A"))
            output = io.BytesIO()
            clean.save(output, format="PNG")
            return output.getvalue()
    except Exception:
        raise Error(INVALID) from None


def local(path):
    file = Path(path).expanduser()
    require(stat.S_ISREG(file.lstat().st_mode), INVALID)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(file, flags), "rb") as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), INVALID)
        return thumbnail(stream.read(MAX_BYTES + 1))


def fetch(digest, consent):
    require(
        mode(True) == "gravatar" and consent is True,
        "Gravatar requires opt-in and consent for this lookup.",
    )
    require(
        isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest), "Invalid Gravatar identifier."
    )
    connection = HTTPSConnection("gravatar.com", timeout=5)
    try:
        connection.request("GET", f"/avatar/{digest}?s=256&r=g&d=404")
        response = connection.getresponse()
        require(response.status == 200, "Gravatar unavailable.")
        raw = response.read(MAX_BYTES + 1)
    except Exception:
        raise Error("No Gravatar received. Your current profile is unchanged.") from None
    finally:
        connection.close()
    return thumbnail(raw)


def read(db, viewer):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='profile_images'").fetchone():
        row = db.execute("SELECT png FROM profile_images WHERE viewer=?", (viewer,)).fetchone()
        if row:
            return base64.b64encode(row[0]).decode()
    return None


def check(store, viewer, revision, remove):
    from .inbox import settings

    require(
        store.workspace and (remove or mode(True) != "initials"),
        "Photos require an enabled protected workspace.",
    )
    require(
        type(revision) is int and revision == settings(store.db, viewer)["revision"],
        "Read the current profile revision first.",
    )


def replace(store, viewer, revision, png):
    import json

    from .inbox import ensure, settings

    with store.db as db:
        db.execute("BEGIN IMMEDIATE")
        check(store, viewer, revision, png is None)
        ensure(db)
        db.execute("CREATE TABLE IF NOT EXISTS profile_images(viewer TEXT PRIMARY KEY,png BLOB NOT NULL)")
        if png is None:
            db.execute("DELETE FROM profile_images WHERE viewer=?", (viewer,))
        else:
            db.execute("INSERT OR REPLACE INTO profile_images VALUES(?,?)", (viewer, png))
        prefs = settings(db, viewer)
        prefs["revision"] = revision + 1
        prefs["has_photo"] = png is not None
        db.execute("INSERT OR REPLACE INTO inbox_profiles VALUES(?,?)", (viewer, json.dumps(prefs)))


def web_edit(store, viewer, payload):
    require(isinstance(payload, dict), "Expected a photo edit.")
    revision = payload.get("revision")
    op = payload.get("op")
    check(store, viewer, revision, op == "remove")
    if op == "remove":
        replace(store, viewer, revision, None)
        return {}
    if op == "gravatar":
        png = fetch(payload.get("digest"), payload.get("consent"))
    else:
        data = payload.get("image")
        require(op in ("preview", "save") and isinstance(data, str), INVALID)
        png = thumbnail(base64.b64decode(data, validate=True))
        if op == "save":
            replace(store, viewer, revision, png)
            return {}
    return preview(png)


def preview(png: bytes) -> dict[str, str]:
    return dict(image=base64.b64encode(png).decode())


def terminal_preview(png: bytes) -> str:
    """Approximate the crop in monochrome using tall terminal cells."""
    from PIL import Image

    ramp = " .:-=+*#%@"
    with Image.open(io.BytesIO(png)) as image:
        small = image.convert("L").resize((32, 16))
        rows = [
            "".join(ramp[small.getpixel((x, y)) * len(ramp) // 256] for x in range(32)) for y in range(16)
        ]
    return "\n".join(
        [
            "Preview only · profile unchanged",
            *("|" + row + "|" for row in rows),
            "Omit --preview to save a new import.",
        ]
    )


def candidate(store, viewer: str, opts: dict) -> bytes | None:
    revision = opts["revision"]
    require(
        not opts["reset"] and all(opts[k] is None for k in ("name", "role", "zone", "quiet")),
        "Save profile text separately.",
    )
    check(store, viewer, revision, opts["remove_photo"])
    png = None
    if opts["photo"] is not None:
        png = local(opts["photo"])
    elif opts["gravatar"]:
        require(
            mode(True) == "gravatar" and sys.stdin.isatty(),
            "Enable Gravatar and use an interactive terminal.",
        )
        print(CONSENT, file=sys.stderr)
        email = getpass.getpass("Email for this lookup only: ").strip().lower()
        require(re.fullmatch(r"[^@\s]+@[^@\s]+", email), "Enter an email address.")
        digest = hashlib.sha256(email.encode()).hexdigest()
        print("Send this hash once? Type yes to continue.", file=sys.stderr)
        png = fetch(digest, input().strip() == "yes")
    return png
