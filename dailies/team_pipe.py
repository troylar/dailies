"""One bounded encrypted batch on an explicitly connected POSIX pipe."""

import os
import select
import stat
import time
from contextlib import contextmanager

from .tracker import require

TIMEOUT = 30


def endpoint(stream, grant):
    require(grant.get("allow_pipe") is True, "Folder-only grant. Pipe transfer is not authorized.")
    fd = stream.fileno()
    require(os.name == "posix" and stat.S_ISFIFO(os.fstat(fd).st_mode), "Connect a POSIX pipe.")
    return fd


@contextmanager
def bounded(fd):
    """Wait outside database transactions. Never block on a full pipe during a write."""
    blocking = os.get_blocking(fd)
    os.set_blocking(fd, False)
    try:
        yield time.monotonic() + TIMEOUT
    finally:
        os.set_blocking(fd, blocking)


def ready(fd, deadline, *, writing=False):
    remaining = deadline - time.monotonic()
    readers, writers = ([], [fd]) if writing else ([fd], [])
    require(remaining > 0 and any(select.select(readers, writers, [], remaining)), "Pipe timed out.")


def read(fd, limit):
    payload = bytearray()
    with bounded(fd) as deadline:
        while True:
            ready(fd, deadline)
            chunk = os.read(fd, limit + 1 - len(payload))
            if not chunk:
                require(payload, "Empty progress pipe.")
                return bytes(payload)
            payload.extend(chunk)
            require(len(payload) <= limit, "Progress batch exceeds 256 KiB.")


def write(fd, payload, authorize):
    pending = memoryview(payload)
    with bounded(fd) as deadline:
        while pending:
            ready(fd, deadline, writing=True)
            with authorize():
                count = os.write(fd, pending)
            require(count > 0, "Pipe closed.")
            pending = pending[count:]
