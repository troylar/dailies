"""Bounded plain-text comparison worker. Only the standard library is available."""

import difflib
import sys

LIMIT = 16 * 1024
MAX_LINES = 300


def render(before: bytes, after: bytes) -> bytes | None:
    """Return unified hunks without file labels. Reject whole inputs instead of truncating."""
    if max(len(before), len(after)) > LIMIT:
        return None
    inputs = []
    for data in (before, after):
        text = data.decode("utf-8", errors="surrogateescape")
        lines = text.splitlines()
        if len(lines) > MAX_LINES or not text.translate({9: None, 10: None, 13: None}).isprintable():
            return None
        inputs.append(lines)
    if inputs[0] == inputs[1]:
        return b"=same" if before == after else b"=endings"
    diff = difflib.unified_diff(*inputs, lineterm="")
    next(diff)
    next(diff)
    return "\n".join(diff).encode("utf-8")


def main() -> None:
    """Two-byte big-endian length for the first body, then both bodies through EOF."""
    frame = sys.stdin.buffer.read(2 + 2 * LIMIT + 1)
    split = 2 + int.from_bytes(frame[:2], "big")
    if split <= len(frame):
        result = render(frame[2:split], frame[split:])
        if result is not None:
            sys.stdout.buffer.write(result)


if __name__ == "__main__":
    main()
