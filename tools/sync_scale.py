"""Time team sync at ten times a large team. Uses temporary folders and made-up work only.

Run python -m tools.sync_scale. The defaults are one person with 10,000 issues, then 50 people.
"""

import argparse
import json
import shutil
import tempfile
import time
import uuid
from contextlib import closing
from pathlib import Path

from dailies import live_board, sync
from dailies.storage import Store


def history(key: str, project: str, start: float):
    """Twenty entries for one issue: a plan, six tasks, some finished, and notes."""
    base = dict(actor="Claude", user="Dana", origin="CLI")
    yield dict(
        base, kind="plan", key=key, title=f"Improve screen {key}", project=project, refs=[], at=start
    )
    for task in range(1, 7):
        yield dict(base, kind="add", id=task, name=f"Task {task}", parent=0, test=False, at=start + task)
    for task in range(1, 5):
        yield dict(base, kind="start", id=task, state="active", detail="", at=start + 10 * task)
        yield dict(base, kind="done", id=task, state="done", detail="", at=start + 10 * task + 5)
    for step in range(5):
        text = f"Checked step {step} of {key} and wrote down what changed."
        yield dict(base, kind="note", id=None, detail=text, nonce=uuid.uuid4().hex, at=start + 60 + step)


def fill(path: Path, issues: int, projects: int) -> None:
    store = Store(path)
    now = time.time()
    with closing(store.db) as db, db:
        for index in range(issues):
            key = f"WEB-{index}"
            events = history(key, f"Project {index % projects}", now - 86400 * 20 + index * 60)
            db.executemany(
                "INSERT INTO events(feature,event) VALUES (?,?)", [(key, json.dumps(e)) for e in events]
            )
        store.rebuild_summaries()


def timed(label: str, action):
    started = time.perf_counter()
    result = action()
    print(f"{label}: {time.perf_counter() - started:.2f} s")
    return result


def setup(path: Path, folder: Path, name: str, projects: int) -> None:
    store = Store(path)
    with closing(store.db):
        sync.choose_folder(store, str(path), str(folder), name)
        for index in range(projects):
            sync.switch(store, f"Project {index}", True, name)


def write(path: Path, key: str) -> None:
    store = Store(path)
    with closing(store.db):
        store.write(key, "note", "Dana", user="Dana", detail="One more thing", check_in=True)


def read_now(path: Path) -> dict:
    store = Store(path, read_only=True)
    with closing(store.db) as db:
        db.execute("BEGIN")
        return live_board.read(store, "Sam", time.time())


def exercise(issues: int, people: int) -> None:
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        shared = root / "shared"
        shared.mkdir()
        dana, sam = root / "dana.db", root / "sam.db"
        fill(dana, issues, 20)
        Store(sam).db.close()
        setup(dana, shared, "Dana", 20)
        setup(sam, shared, "Sam", 0)
        print(f"{issues:,} issues, {issues * 20:,} history entries, 20 projects")
        timed("  First send", lambda: sync.run(str(dana)))
        files = [path for path in shared.rglob("*") if path.is_file()]
        print(f"  Folder: {len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB")
        timed("  First read by a teammate", lambda: sync.run(str(sam)))
        write(dana, "WEB-7")
        sent = timed("  Send one new note", lambda: sync.run(str(dana)))
        assert sent["sent"]["files"] == 1, sent
        timed("  Read one new note", lambda: sync.run(str(sam)))
        assert timed("  Nothing new, sender", lambda: sync.run(str(dana)))["sent"]["files"] == 0
        timed("  Nothing new, reader", lambda: sync.run(str(sam)))
        copy = sync.sync_receive.people(str(sam))[0]
        assert sum(row["issues"] for row in copy["projects"]) == issues and not copy["unreadable"]
        timed(
            "  Open the teammate's now view",
            lambda: read_now(sync.sync_receive.root(str(sam)) / f"{copy['id']}.db"),
        )

        crowd = root / "crowd"
        crowd.mkdir()
        original = root / "person.db"
        fill(original, 300, 6)
        for index in range(people):
            path = root / f"person-{index}.db"
            shutil.copy(original, path)
            with closing(Store(path).db) as db, db:
                db.execute("UPDATE metadata SET value=? WHERE key='source'", (str(uuid.uuid4()),))
            setup(path, crowd, f"Person {index}", 6)
        reader = root / "reader.db"
        Store(reader).db.close()
        setup(reader, crowd, "Reader", 0)
        print(f"{people} people with 300 issues each")
        for index in range(people):
            path = root / f"person-{index}.db"
            store = Store(path)
            with closing(store.db):
                sync.sync_publish.publish(store, str(path))
        timed("  First read of everyone", lambda: sync.run(str(reader)))
        for index in range(people):
            path = root / f"person-{index}.db"
            write(path, "WEB-1")
            store = Store(path)
            with closing(store.db):
                sync.sync_publish.publish(store, str(path))
        result = timed("  One update from everyone", lambda: sync.run(str(reader)))
        assert [row["result"] for row in result["received"]] == ["updated"] * people
        timed("  Nothing new", lambda: sync.run(str(reader)))
        assert len(sync.sync_receive.people(str(reader))) == people


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issues", type=int, default=10_000)
    parser.add_argument("--people", type=int, default=50)
    options = parser.parse_args()
    exercise(options.issues, options.people)
