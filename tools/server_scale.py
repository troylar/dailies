"""Check the team server's journal for size and speed on made-up data. It takes a few seconds."""

import sqlite3
import statistics
import time
import unittest
from contextlib import closing

from dailies.server import operations
from dailies.server.sqlite_projects import Projects
from tests.server_kit import OWNER, Server

ENTRIES, CALLS = 3000, 100
# What docs/server.md does not promise but a change must not lose: bytes on disk, and p95 in milliseconds.
BYTES, WRITE_MS, READ_MS = 1024, 5, 50


def _p95(call) -> float:
    took = []
    for _ in range(CALLS):
        began = time.perf_counter()
        call()
        took.append((time.perf_counter() - began) * 1000)
    return statistics.quantiles(took, n=20)[-1]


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
        found = dict(
            bytes=_journal_bytes(server.settings.folder / "projects" / f"{portal.id}.db"),
            write_ms=_p95(result),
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
