"""Who wrote each new piece of server history, and when the work happened.

These are extra keys on an event. History written before them stays as it is and replays the same.
"""

import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

# The oldest offline change whose time is kept. Older ones are still saved.
LATE = 7 * 86400
UNKNOWN = "sent late, time unknown"
# A computer that says nothing about a change's age is not claiming anything about its time.
NOT_SAID = object()


def true_time(received: float, age: object) -> dict:
    """Work the time out from how long a change waited, on the server's clock only."""
    if age is NOT_SAID:
        return {}
    if type(age) in (int, float) and 0 <= age <= LATE:
        return dict(happened_at=received - age)
    return dict(time_unknown=UNKNOWN)


def new_id(now: float) -> str:
    """Return a UUID version 7, which sorts by time. Python makes these itself only from 3.14."""
    random = int.from_bytes(os.urandom(10))
    value = int(now * 1000) << 80 | 7 << 76 | (random >> 68) << 64 | 0b10 << 62 | random & (1 << 62) - 1
    return str(uuid.UUID(int=value))


@dataclass
class Stamp:
    """The facts about one request that its events keep."""

    person: str
    email: str
    key: str | None
    person_id: Callable[[str], str | None]
    age: object = NOT_SAID
    # Where the sender says this came from: what is saved once, and what each update keeps.
    sent_from: tuple[dict, dict] | None = None
    untimed: bool = field(default=False, init=False)  # Set when an event was saved without its time.

    def __call__(self, event: dict) -> dict:
        added: dict = dict(entry=new_id(event["at"]))
        if event.get("user", "").casefold() == self.email.casefold():
            added["user_id"] = self.person
        if (on := event.get("on")) and (found := self.person_id(on)):
            added["on_id"] = found
        if self.key:
            added["key_id"] = self.key
        added |= true_time(event["at"], self.age)
        if self.sent_from:
            added["sent_from"] = self.sent_from[1]
        self.untimed |= "time_unknown" in added
        return added
