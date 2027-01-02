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
def _disk_waits(spent: dict):
    """Add up the time connections take to commit and to close, which is when SQLite meets the disk."""

    def timed(name, call, *given):
        began = time.perf_counter()
        try:
            return call(*given)
        finally:
            spent[name] += (time.perf_counter() - began) * 1000

    class Timed(sqlite3.Connection):
        def __exit__(self, *failure):
            return timed("commit", super().__exit__, *failure)

        def commit(self):
            return timed("commit", super().commit)

        def close(self):
            return timed("close", super().close)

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
    """A commit of the same number of pages, into a file of the same size, with the same settings."""

    def __init__(self, path: Path, written: int, pages: int):
        self.path, self.written, self.rows, self.made = path, written, pages, 0
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY,body BLOB)")
                # Each row fills most of a page, so each row changed writes one page.
                self.size = db.execute("PRAGMA page_size").fetchone()[0] * 3 // 4
                db.executemany(
                    "INSERT INTO t VALUES (?,zeroblob(?))", [(n, self.size) for n in range(pages)]
                )

    def write(self, db: sqlite3.Connection) -> None:
        self.made += 1
        # Spread over the file, as a table and its indexes are, and elsewhere each time.
        step = self.rows // self.written
        ids = [(self.made + n * step) % self.rows for n in range(self.written)]
        body = self.made.to_bytes(8, "big") * (self.size // 8)
        with db:
            db.executemany("UPDATE t SET body=? WHERE id=?", [(body, n) for n in ids])

    def open_and_write(self) -> None:
        """Open, commit and close, which is what a save does."""
        db = sqlite3.connect(self.path, timeout=8)
        try:
            db.execute("PRAGMA synchronous=FULL")
            self.write(db)
        finally:
            db.close()


def _figures(took: dict) -> dict:
    found = {}
    for name, times in took.items():
        found[f"{name}_median_ms"] = round(statistics.median(times), 3)
        found[f"{name}_p95_ms"] = round(statistics.quantiles(times, n=20)[-1], 3)
    return found


def _saves(path: Path, save) -> dict:
    """Time saves next to bare commits, and split each save into waiting for the disk and the rest."""
    written = _frames(path, save)
    with closing(sqlite3.connect(path)) as db:
        pages = db.execute("PRAGMA page_count").fetchone()[0]
    bare = _Bare(path.with_name("bare.db"), written, pages)
    held = _Bare(path.with_name("held.db"), written, pages)
    names = "save own disk commit close cpu bare bare_commit bare_close held".split()
    took: dict = {name: [] for name in names}

    def clock(call, *given) -> tuple[float, dict]:
        waits = dict(commit=0.0, close=0.0)
        with _disk_waits(waits):
            began = time.perf_counter()
            call(*given)
            return (time.perf_counter() - began) * 1000, waits

    def ours() -> None:
        cpu = time.thread_time()
        spent, waits = clock(save)
        took["cpu"].append((time.thread_time() - cpu) * 1000)
        took["save"].append(spent)
        took["commit"].append(waits["commit"])
        took["close"].append(waits["close"])
        took["disk"].append(waits["commit"] + waits["close"])
        took["own"].append(spent - took["disk"][-1])

    def theirs() -> None:
        spent, waits = clock(bare.open_and_write)
        took["bare"].append(spent)
        took["bare_commit"].append(waits["commit"])
        took["bare_close"].append(waits["close"])

    with closing(sqlite3.connect(held.path, timeout=8)) as db:
        db.execute("PRAGMA synchronous=FULL")

        def kept() -> None:
            took["held"].append(clock(held.write, db)[0])

        turns = [ours, theirs, kept]
        for number in range(SAVES):
            # In turn and in a changing order, so that a slow spell of the disk falls on all of them alike.
            for turn in turns[number % 3 :] + turns[: number % 3]:
                turn()
    found = dict(pages=written, file_pages=pages, saves=SAVES) | _figures(took)
    # The same saves while another connection keeps the file open, so that none folds the log away.
    took = dict(open_save=[])
    with closing(sqlite3.connect(path)) as db:
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        for _ in range(SAVES):
            took["open_save"].append(clock(save)[0])
    return found | _figures(took)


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
