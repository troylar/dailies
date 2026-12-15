"""Replay synthetic agent work in a disposable store and verify its restored copy."""

import argparse
import hashlib
import json
import math
import shutil
import tempfile
import time
from contextlib import closing
from pathlib import Path

from dailies import recovery, sharing
from dailies.storage import Store

HOURS = 72
SECONDS = HOURS * 3600


def record(digest, key, event):
    digest.update(json.dumps([key, event], sort_keys=True, separators=(",", ":")).encode())
    digest.update(b"\n")


def verify(db, count, expected):
    digest = hashlib.sha256()
    rows = db.execute("SELECT seq,feature,event FROM events ORDER BY seq")
    seen = 0
    for seen, (sequence, key, event) in enumerate(rows, 1):
        if sequence != seen:
            raise ValueError("Gap in synthetic event sequence")
        record(digest, key, json.loads(event))
    if seen != count or digest.digest() != expected:
        raise ValueError("Acknowledged events differ from replay")
    projections = hashlib.sha256()
    for key, body in db.execute("SELECT feature,body FROM summaries ORDER BY feature"):
        record(projections, key, json.loads(body))
    return projections.digest()


def restore(path, count, digest, projection):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        backup, copy = Path(tmp) / "backup.db", Path(tmp) / "copy.db"
        recovery.snapshot(path, backup)
        recovery.snapshot(backup, copy, restore=True)
        with closing(Store(copy, read_only=True).db) as db:
            if not sharing.state(db)[0]:
                raise ValueError("Restored copy lacks a publication hold")
            if verify(db, count, digest) != projection:
                raise ValueError("Restored summaries differ from live summaries")


def tick(store, index, digest):
    issue, step = divmod(index, 100)
    key = f"DEMO-{issue}"
    if not step:
        action, data = "plan", {"title": f"Delivery {issue}"}
    else:
        task, phase = divmod(step - 1, 3)
        action = ("add", "start", "done")[phase]
        data = {"name": f"Check {task + 1}"} if not phase else {"id": task + 1}
    (event,) = store.write(key, action, "fixture", **data)
    record(digest, key, event)
    return key


def run(path, sustained=False):
    if path.exists() or path.is_symlink():
        raise FileExistsError(path)
    store = Store(path)
    with closing(store.db) as db, closing(Store(path, read_only=True).db) as reader:
        wal = Path(str(path) + "-wal")
        digest = hashlib.sha256()
        wall = time.time()
        start = previous = time.monotonic()
        peak = 0
        reads, writes = [], []
        target = SECONDS if sustained else 200
        for index in range(target):
            if sustained:
                time.sleep(max(0, start + index - time.monotonic()))
            before = time.monotonic()
            if before - previous > 10 or (sustained and before - start - index > 10):
                raise RuntimeError("Workload interrupted or fell behind")
            previous = before
            key = tick(store, index, digest)
            written = time.monotonic()
            row = reader.execute("SELECT revision FROM summaries WHERE feature=?", (key,)).fetchone()
            if row != (index + 1,):
                raise ValueError("Reader failed to observe acknowledged event")
            reads.append(time.monotonic() - written)
            writes.append(written - before)
            peak = max(peak, wal.stat().st_size if wal.exists() else 0)
            if index % 3600 == 0:
                if shutil.disk_usage(path.parent).free < 1024**3:
                    raise RuntimeError("Less than 1 GiB free for drill")
                if sustained:
                    print(
                        json.dumps(dict(events=index + 1, wal_peak=peak, bytes=path.stat().st_size)),
                        flush=True,
                    )
        if sustained:
            time.sleep(max(0, start + SECONDS - time.monotonic()))
        elapsed = time.monotonic() - start
        if sustained and (not SECONDS <= elapsed <= SECONDS + 10 or abs(time.time() - wall - elapsed) > 10):
            raise RuntimeError("Continuous workload duration outside tolerance")
        projection = verify(db, target, digest.digest())
        checkpoint = time.monotonic()
        if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise RuntimeError("Checkpoint busy")
        checkpoint_ms = (time.monotonic() - checkpoint) * 1000
        size = path.stat().st_size
        restore_start = time.monotonic()
        restore(path, target, digest.digest(), projection)
        return dict(
            workload="72h" if sustained else "smoke",
            events=target,
            elapsed_seconds=elapsed,
            wal_peak_bytes=peak,
            growth_bytes_per_second=size / elapsed,
            database_bytes=size,
            bytes_per_event=size / target,
            checkpoint_ms=checkpoint_ms,
            backup_restore_verify_seconds=time.monotonic() - restore_start,
            write_p95_ms=1000 * sorted(writes)[math.ceil(0.95 * target) - 1],
            read_p95_ms=1000 * sorted(reads)[math.ceil(0.95 * target) - 1],
            replay_sha256=digest.hexdigest(),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--soak", action="store_true", help="Run for 72 real hours at one event per second")
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp) / "synthetic.db", opts.soak), sort_keys=True))


if __name__ == "__main__":
    main()
