"""Check the team server's journal for size and speed on made-up data. It takes a few seconds."""

import json
import sqlite3
import statistics
import time
import unittest
from contextlib import closing, contextmanager
from pathlib import Path

from dailies.server import operations
from dailies.server.sqlite_projects import Projects
from tests.server_kit import OWNER, Server

ENTRIES, CALLS, SAVES = 3000, 100, 1000
# What docs/server.md does not promise but a change must not lose: bytes on disk, and p95 in milliseconds.
BYTES, WRITE_MS, READ_MS = 1024, 5, 50


def _p95(call) -> float:
    took = []
    for _ in range(CALLS):
        began = time.perf_counter()
        call()
        took.append((time.perf_counter() - began) * 1000)
    return statistics.quantiles(took, n=20)[-1]


@contextmanager
def _disk_waits(spent: list):
    """Add up the time each connection takes to commit and to close, which is when SQLite meets the disk."""

    def timed(call, *given):
        began = time.perf_counter()
        try:
            return call(*given)
        finally:
            spent.append((time.perf_counter() - began) * 1000)

    class Timed(sqlite3.Connection):
        def __exit__(self, *failure):
            return timed(super().__exit__, *failure)

        def commit(self):
            return timed(super().commit)

        def close(self):
            return timed(super().close)

    connect = sqlite3.connect
    sqlite3.connect = lambda *given, **more: connect(*given, factory=Timed, **more)
    try:
        yield
    finally:
        sqlite3.connect = connect


def _frames(path: Path, save) -> int:
    """Return how many pages one save writes, from how much it adds to the write-ahead log."""
    log = Path(f"{path}-wal")
    # A second connection keeps the log from being folded away when the save closes its own.
    with closing(sqlite3.connect(path)) as held:
        page = held.execute("PRAGMA page_size").fetchone()[0]
        held.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        save()
        return round((log.stat().st_size - 32) / (page + 24))


class _Bare:
    """A commit of the same number of pages, with the settings and on the disk of a project file."""

    def __init__(self, path: Path, pages: int):
        self.path, self.rows, self.made = path, pages, 0
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY,body BLOB)")
                # Each row fills most of a page, so changing every row writes every one of those pages.
                size = db.execute("PRAGMA page_size").fetchone()[0] * 3 // 4
                db.executemany("INSERT INTO t VALUES (?,zeroblob(?))", [(n, size) for n in range(pages)])
                self.size = size

    def write(self, db: sqlite3.Connection) -> None:
        self.made += 1
        with db:
            body = self.made.to_bytes(8, "big") * (self.size // 8)
            db.execute("UPDATE t SET body=?", (body,))

    def open_and_write(self) -> None:
        """Open, commit and close, which is what a save does."""
        with closing(sqlite3.connect(self.path, timeout=8)) as db:
            db.execute("PRAGMA synchronous=FULL")
            self.write(db)


def _saves(path: Path, save) -> dict:
    """Time saves next to bare commits, and split each save into waiting for the disk and the rest."""
    bare = _Bare(path.with_name("bare.db"), _frames(path, save))
    took: dict = {name: [] for name in ("save", "own", "disk", "cpu", "bare", "held")}

    def clock(name, call, *given):
        began = time.perf_counter()
        call(*given)
        took[name].append((time.perf_counter() - began) * 1000)

    with closing(sqlite3.connect(bare.path.with_name("held.db"), timeout=8)) as db:
        held = _Bare(bare.path.with_name("held.db"), bare.rows)
        db.execute("PRAGMA synchronous=FULL")
        for _ in range(SAVES):
            # In turn, so that a slow spell of the disk falls on all of them alike.
            clock("bare", bare.open_and_write)
            clock("held", held.write, db)
            waits: list = []
            cpu = time.thread_time()
            with _disk_waits(waits):
                clock("save", save)
            took["cpu"].append((time.thread_time() - cpu) * 1000)
            took["disk"].append(sum(waits))
            took["own"].append(took["save"][-1] - sum(waits))
    found = dict(pages=bare.rows, saves=SAVES)
    for name, times in took.items():
        found[f"{name}_median_ms"] = round(statistics.median(times), 3)
        found[f"{name}_p95_ms"] = round(statistics.quantiles(times, n=20)[-1], 3)
    return found


def _journal_bytes(path) -> float:
    """Return the bytes an entry takes with every table and index kept for it."""
    ours = ("journal", "contexts", "origins", "issue_", "promise", "rules")
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("CREATE VIRTUAL TABLE temp.space USING dbstat(main)")
        pages = db.execute("SELECT name,sum(pgsize) FROM temp.space GROUP BY name").fetchall()
        entries = db.execute("SELECT count(*) FROM journal WHERE seq IS NULL").fetchone()[0]
    return (
        sum(size for name, size in pages if name.removeprefix("sqlite_autoindex_").startswith(ours))
        / entries
    )


def check() -> dict:
    """Write a small journal through the server and refuse it if it grew bigger or slower."""
    case = unittest.TestCase()
    try:
        server = Server(case)
        access = server.access(case)
        olive = access.act_as(OWNER)
        work = Projects(access, server.settings.folder)
        portal = work.add(olive, "Portal")
        used = [0]

        def ask(operation, **arguments):
            used[0] += 1
            server.time += 1
            # As a connected computer sends it, with a new commit each time.
            origin = dict(
                tool="claude",
                session="s-8f2",
                repository="https://github.com/example/portal",
                worktree="portal-import",
                branch="import-fix",
                commit=f"{used[0]:040x}",
                via="skill",
            )
            sent = operations.Sent(f"{operation}-{used[0]}", origin=origin)
            return work.operate(olive, "Portal", operation, arguments, sent)

        ask("create_issue", key="A-1", title="Made up", tasks=["One"])

        def result():
            ask("ci_result", source_id=f"{used[0]}:1", result="passed", name="tests", issue="A-1")

        for _ in range(ENTRIES):
            result()
        path = server.settings.folder / "projects" / f"{portal.id}.db"
        size = _journal_bytes(path)
        split = _saves(path, result)
        print("Team server save, in ms:", json.dumps(split))
        found = dict(
            bytes=size,
            write_ms=split["save_p95_ms"],
            read_ms=max(
                _p95(lambda: ask("journal", newest=True, limit=50)),
                _p95(lambda: ask("journal", issue="A-1", newest=True, limit=50)),
                _p95(lambda: ask("journal", branch="import-fix", newest=True, limit=50)),
                _p95(lambda: ask("times", issue="A-1")),
            ),
        )
    finally:
        case.doCleanups()
    assert found["bytes"] < BYTES, found
    assert found["write_ms"] < WRITE_MS, found
    assert found["read_ms"] < READ_MS, found
    return found
