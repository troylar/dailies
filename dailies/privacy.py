"""Small offline guardrail for common credential shapes. Never log matching values."""

import re

from .tracker import Error

FIELD = r"(?:pass(?:word|wd)|api[_ -]?key|client[_ -]?secret|access[_ -]?token|refresh[_ -]?token|private[_ -]?key)"
SENSITIVE = re.compile(FIELD, re.I)
MARKERS = (
    ("private key", re.compile(r"-----BEGIN (?:[A-Z0-9-]+ ){0,4}PRIVATE KEY-----", re.I)),
    ("credential assignment", re.compile(rf"""\b{FIELD}["']?\s*[:=]\s*["']?[^\s"'<>]""", re.I)),
    (
        "authorization value",
        re.compile(r"\b(?:bearer|authorization\s*:\s*basic)\s+[-A-Za-z0-9_./+=]{8,}", re.I),
    ),
    ("URL with credentials", re.compile(r"\bhttps?://[^/\s?#@]+@", re.I)),
    ("access token", re.compile(r"\b(?:gh[pousr]_|github_pat_|sk-|dls_)[A-Za-z0-9_-]{20,}")),
)


def screen(value, field):
    """Use only fixed, caller-supplied field labels. Bound nested JSON/YAML traversal."""
    stack = [value]
    seen = set()
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            for reason, pattern in MARKERS:
                if pattern.search(item):
                    raise Error(f"Blocked {field}: possible {reason}. Remove sensitive content and retry.")
        elif isinstance(item, (list, tuple, dict)):
            if id(item) in seen:
                continue
            seen.add(id(item))
            if isinstance(item, dict):
                for key, child in item.items():
                    if (
                        isinstance(key, str)
                        and SENSITIVE.fullmatch(key.strip())
                        and child not in ("", None)
                    ):
                        raise Error(
                            f"Blocked {field}: possible credential field. Remove sensitive content and retry."
                        )
                    stack.extend((key, child))
            else:
                stack.extend(item)
