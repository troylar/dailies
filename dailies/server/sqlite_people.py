"""New entries hold who somebody is, not their address. Reading looks the address up again."""

import re
from collections.abc import Callable

# A person's ID where their address was. Nobody can type these marks: every request is checked for them.
MARK = re.compile("\x01([0-9a-f-]{1,40})\x02")
ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def mark(uid: str) -> str:
    return f"\x01{uid}\x02"


def whole(text: str) -> str:
    """Drop a mark that shortening a text cut in half."""
    return re.sub("\x01[^\x02]*(?=…?$)", "", text)


def _each(value: object, change: Callable[[str], str]) -> object:
    if isinstance(value, str):
        return change(value)
    if isinstance(value, dict):
        return {name: _each(item, change) for name, item in value.items()}
    if isinstance(value, list):
        return [_each(item, change) for item in value]
    return value


def encode(value: object, person: Callable[[str], str | None]) -> object:
    """Put the ID in place of each address that belongs to somebody on this server."""

    def known(found: re.Match) -> str:
        uid = person(found[0].casefold())
        return mark(uid) if uid else found[0]

    return _each(value, lambda text: ADDRESS.sub(known, text))


def decode(value: object, address: Callable[[str], str]) -> object:
    """Put each person's address back."""
    return _each(value, lambda text: MARK.sub(lambda found: address(found[1]), text))


def marked(value: object) -> bool:
    """Say whether something a caller sent holds the marks only this server writes."""
    found = []

    def look(text: str) -> str:
        found.append("\x01" in text or "\x02" in text)
        return text

    _each(value, look)
    return any(found)
