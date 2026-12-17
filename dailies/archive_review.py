"""Read a trusted offline custody archive without consulting the work tracker."""

import json
import os
import re
import shutil
import sqlite3
import textwrap
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import custody, policy, readiness, retention
from .rollouts import encoded
from .team import read_regular
from .team_notices import _ml_dsa
from .tracker import Error, require

FORMAT = "dailies.archive.checkpoint.v1"
NEXT = {
    "held": "Ask the records owner to check all active holds.",
    "reopened": "Wait for the records owner to confirm closure again.",
    "missing classification": "Confirm the record classification with the owner.",
    "missing closure": "Obtain the signed closure date.",
    "conflicting records": "Reconcile competing submissions with the custodian.",
    "missing records": "Recover missing submissions with the custodian.",
    "retention period": "Check again on the due date or after a policy change.",
    "needs owner review": "Request an owner decision and recheck the latest evidence.",
}


def checkpoint(stream: retention.Stream, current: str) -> bytes:
    """Encode public pins for a trusted channel separate from the archive."""
    require(isinstance(current, str) and re.fullmatch("[0-9a-f]{64}", current), "Invalid decision digest.")
    return encoded(
        dict(
            format=FORMAT,
            archive=stream.archive,
            stream=stream.stream,
            custodian=stream.custodian.hex(),
            owner=stream.owner.hex(),
            current=current,
        )
    )


def _pins(path: Path) -> tuple[retention.Stream, str]:
    try:
        raw = read_regular(path, 12288)
        data = json.loads(raw, object_pairs_hook=policy.unique_object)
        stream = retention.Stream(
            data["archive"], data["stream"], bytes.fromhex(data["custodian"]), bytes.fromhex(data["owner"])
        )
        current = data["current"]
        require(json.loads(checkpoint(stream, current)) == data, "Unexpected checkpoint fields.")
        return stream, current
    except (KeyError, TypeError, ValueError, OSError, RecursionError) as exc:
        raise Error("Keep records. Supply a trusted, current archive checkpoint.") from exc


def _offline(path: Path, stream: retention.Stream, current: str, today: date) -> retention.Review:
    try:
        require(not path.is_symlink() and path.is_file(), "Select a regular offline copy.")
        before, sides = readiness.inventory(path)
        require(not sides, "Use a closed archive copy without SQLite sidecars.")
        uri = path.absolute().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2 * custody.MAX_RECORD)
            result = stream.review(db, current, today)
        after, sides = readiness.inventory(path)
        require(
            not sides
            and before.st_mtime_ns == after.st_mtime_ns
            and before.st_size == after.st_size
            and before.st_ino == after.st_ino,
            "Archive changed during review.",
        )
        return result
    except Error as exc:
        raise Error(f"Keep records. {exc}") from exc
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        raise Error(
            "Keep records. Cannot verify the offline archive. Check the copy and checkpoint."
        ) from exc


def _demo(today: date) -> retention.Review:
    with _ml_dsa() as provider, closing(sqlite3.connect(":memory:")) as db:
        custodian = provider.MLDSA65PrivateKey.generate()
        owner = provider.MLDSA65PrivateKey.generate()
        stream = retention.Stream(
            "demo",
            "sample",
            custodian.public_key().public_bytes_raw(),
            owner.public_key().public_bytes_raw(),
        )
        custody.initialize(db)
        retention.initialize(db)
        sample = AESGCM(AESGCM.generate_key(bit_length=256)).encrypt(os.urandom(12), b"synthetic", None)
        custody.submit(db, custodian, stream.custodian, "demo", "sample", 1, sample)
        rule = retention.Schedule(
            "example", "demo", "sample", 1, date(2024, 2, 28), 2, place=("first", "second")
        )
        current = stream.apply(db, None, rule, stream.preview(db, None, rule).sign(owner))
        return stream.review(db, current, today)


def _ranges(numbers: tuple[int, ...]) -> list[tuple[int, int]]:
    """Group the ordered sequence numbers from one verified review."""
    pairs: list[tuple[int, int]] = []
    for number in numbers:
        if pairs and pairs[-1][1] + 1 == number:
            pairs[-1] = (pairs[-1][0], number)
        else:
            pairs.append((number, number))
    return pairs


def _sequence_text(label: str, pairs: list[tuple[int, int]], width: int) -> str:
    values = ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in pairs)
    return textwrap.fill(
        f"{label} sequences · {values or 'none'}",
        width=width,
        subsequent_indent="  ",
        break_long_words=False,
    )


def show(
    archive: str | None, checkpoint: str | None, demo: bool, as_json: bool, sequences: bool = False
) -> int:
    """Show sequence positions only on explicit request. Never print record contents."""
    today = datetime.now(timezone.utc).date()
    if demo:
        require(not archive and not checkpoint, "Use --demo alone without archive files.")
        result = _demo(today)
    else:
        require(archive and checkpoint, "Use archive-review ARCHIVE --checkpoint FILE or --demo.")
        result = _offline(Path(archive).expanduser(), *_pins(Path(checkpoint).expanduser()), today)
    review = result.reason == "needs owner review"
    report = dict(
        demo=demo,
        decision="owner review" if review else "retain",
        reason=result.reason,
        as_of_utc=today.isoformat(),
        due=result.due.isoformat() if result.due else None,
        holds=len(result.holds),
        missing=len(result.missing),
        conflicts=len(result.conflicts),
        next=NEXT[result.reason],
        deletion_authorized=False,
    )
    if sequences:
        report["sequences"] = dict(missing=_ranges(result.missing), conflicts=_ranges(result.conflicts))
    if as_json:
        print(json.dumps(report))
    else:
        title = "Owner review required" if review else "Keep records · " + result.reason.capitalize()
        print(("Demo · " if demo else "") + title)
        print(f"Reviewed {today} UTC  ·  Due {report['due'] or 'unknown'}")
        print(
            f"Active holds {report['holds']}  ·  Missing records {report['missing']}  ·  Conflicts {report['conflicts']}"
        )
        if sequences:
            width = max(24, min(88, shutil.get_terminal_size().columns))
            print(_sequence_text("Missing", report["sequences"]["missing"], width))
            print(_sequence_text("Conflicting", report["sequences"]["conflicts"], width))
        print(f"Next · {report['next']}")
        print("No deletion authorized.")
    return 0
