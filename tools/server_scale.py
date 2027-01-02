"""Check the team server's journal for size and speed on made-up data. It takes about a minute at most.

A save waits for the disk, which on a shared runner varies several times over from one run to the next, so
what every run refuses is what the code controls. On the machine that will run the server, add --strict
to hold the whole save to 5 ms, and name a folder on the disk that will hold the data:

    python -B -m tools.server_scale --strict --folder /path/on/that/disk
"""

import argparse
import json
import sqlite3
import statistics
import tempfile
import time
import unittest
from contextlib import closing, contextmanager
from pathlib import Path

from dailies.server import operations
from dailies.server.sqlite_projects import Projects
from tests.server_kit import OWNER, Server

ENTRIES, CALLS, SAVES = 3000, 100, 1000
# What docs/server.md does not promise but a change must not lose: bytes on disk, and milliseconds.
BYTES, WRITE_MS, READ_MS = 1024, 5, 50
# The p95 of a save outside its commit and close. It measured 1.0 to 2.2 ms on a Mac and on ubuntu-24.04
# runners, while the p95 of the whole save ranged from 1.6 to 19 ms with the disk.
OWN_MS = 3.5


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


def _saves(path: Path, save) -> dict:
    """Time saves next to bare commits, and split each save into waiting for the disk and the rest."""
    written = _frames(path, save)
    with closing(sqlite3.connect(path)) as db:
        pages = db.execute("PRAGMA page_count").fetchone()[0]
    bare = _Bare(path.with_name("bare.db"), written, pages)
    took: dict = {name: [] for name in ("save", "own", "disk", "bare")}

    def clock(call) -> tuple[float, float]:
        waits = dict(commit=0.0, close=0.0)
        with _disk_waits(waits):
            began = time.perf_counter()
            call()
            return (time.perf_counter() - began) * 1000, sum(waits.values())

    def ours() -> None:
        spent, waited = clock(save)
        took["save"].append(spent)
        took["disk"].append(waited)
        took["own"].append(spent - waited)

    def theirs() -> None:
        took["bare"].append(clock(bare.open_and_write)[0])

    for number in range(SAVES):
        # In turn and in a changing order, so that a slow spell of the disk falls on both alike.
        for turn in (ours, theirs) if number % 2 else (theirs, ours):
            turn()
    found = dict(pages=written, file_pages=pages, saves=SAVES)
    for name, times in took.items():
        found[f"{name}_median_ms"] = round(statistics.median(times), 3)
        found[f"{name}_p95_ms"] = round(statistics.quantiles(times, n=20)[-1], 3)
    return found


def refused(found: dict, *, strict: bool) -> list[str]:
    """Name what is over its limit."""
    limits = dict(bytes=BYTES, save_median_ms=WRITE_MS, own_p95_ms=OWN_MS, read_p95_ms=READ_MS)
    if strict:
        limits["save_p95_ms"] = WRITE_MS
    return [
        f"{name} is {found[name]:.2f}, limit {limit}"
        for name, limit in limits.items()
        if found[name] >= limit
    ]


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


def check(*, strict: bool = False) -> dict:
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
        found = _saves(path, result) | dict(
            bytes=size,
            read_p95_ms=max(
                _p95(lambda: ask("journal", newest=True, limit=50)),
                _p95(lambda: ask("journal", issue="A-1", newest=True, limit=50)),
                _p95(lambda: ask("journal", branch="import-fix", newest=True, limit=50)),
                _p95(lambda: ask("times", issue="A-1")),
            ),
        )
    finally:
        case.doCleanups()
    print("Team server save, in ms:", json.dumps(found))
    assert not (wrong := refused(found, strict=strict)), "; ".join(wrong)
    return found


def summary(found: dict) -> str:
    return (
        f"Team server journal: {found['bytes']:.0f} bytes an entry,"
        f" save p95 {found['save_p95_ms']:.2f} ms next to a bare commit's p95 {found['bare_p95_ms']:.2f} ms,"
        f" save median {found['save_median_ms']:.2f} ms, own work p95 {found['own_p95_ms']:.2f} ms,"
        f" first page p95 {found['read_p95_ms']:.2f} ms"
    )


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    parser.add_argument("--strict", action="store_true", help="also hold the p95 of a whole save to 5 ms")
    parser.add_argument("--folder", type=Path, help="make the temporary data here, on the disk to measure")
    args = parser.parse_args(argv)
    if not __debug__:
        parser.error("The check requires Python assertions. Disable optimization.")
    if args.folder:
        tempfile.tempdir = str(args.folder.resolve(strict=True))
    print(summary(check(strict=args.strict)))


if __name__ == "__main__":
    main()
