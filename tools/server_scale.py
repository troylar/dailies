"""Time server access at ten times a large team, and try every way into another project.

Run python -m tools.server_scale. The defaults are 500 people, 200 projects, 5,000 keys and
1,000,000 log entries. It uses a temporary folder and made-up names only.
"""

import argparse
import json
import random
import sys
import tempfile
import time
import uuid
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from dailies.server import access, activity
from dailies.server.access import DAY, Access, Caller, Refused
from dailies.server.roles import Action, Role
from dailies.server.sqlite_store import SqliteStore
from dailies.server.store import Entry, Key, Person, Project


def fill(store: SqliteStore, people: int, projects: int, keys: int, entries: int, now: int) -> dict:
    """Write directly to the store. One in fifty people is an owner; the rest are on four projects."""
    chance = random.Random(1)
    persons = [
        Person(str(uuid.uuid4()), f"person{n}@example.com", f"Person {n}", n % 50 == 0, now)
        for n in range(people)
    ]
    places = [Project(str(uuid.uuid4()), f"Project {n}", now) for n in range(projects)]
    roles: dict[str, dict[str, Role]] = {}
    secrets: list[tuple[Key, str]] = []
    with store.transaction():
        for person in persons:
            store.add_person(person)
        for place in places:
            store.add_project(place)
        for person in persons:
            mine = (
                {} if person.owner else {p.id: chance.choice(list(Role)) for p in chance.sample(places, 4)}
            )
            roles[person.id] = mine
            for place, role in mine.items():
                store.set_role(person.id, place, role)
        for n in range(keys):
            person = persons[n % people]
            chosen = list(roles[person.id])[:2] or [places[0].id]
            key = Key(
                uuid.uuid4().hex[:12], f"key {n}", person.id, frozenset(chosen), False, now, now + DAY
            )
            store.add_key(key, access.key_digest(f"secret-{n}"))
            secrets.append((key, f"secret-{n}"))
        previous = ""
        for number in range(1, entries + 1):
            entry = Entry(
                number, now - entries + number, persons[number % people].id, "", "scale", "key.use",
                "done", places[number % projects].id, "", "", "",
            )  # fmt: skip
            previous = activity.digest(previous, entry)
            store.add_entry(replace(entry, hash=previous))
    return dict(persons=persons, places=places, roles=roles, secrets=secrets)


def measure(work, items: list) -> dict:
    times = []
    for item in items:
        started = time.perf_counter()
        work(item)
        times.append((time.perf_counter() - started) * 1000)
    times.sort()
    return {
        "median_ms": round(times[len(times) // 2], 2),
        "p95_ms": round(times[int(len(times) * 0.95)], 2),
    }


def cross_checks(server: Access, made: dict) -> dict:
    """Ask for every project as every person, read only, and compare with the roles written above."""
    wrong = tried = 0
    for person in made["persons"]:
        with server.store.reading():
            for place in made["places"]:
                tried += 1
                role = made["roles"][person.id].get(place.id)
                expected = person.owner or role in (Role.MEMBER, Role.MANAGER)
                try:
                    server._permit(Caller(person.id), Action.READ, place.name)
                    found = True
                except Refused:
                    found = False
                wrong += found != expected
    return {"tried": tried, "wrong": wrong}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name, size in (("people", 500), ("projects", 200), ("keys", 5000), ("entries", 1_000_000)):
        parser.add_argument(f"--{name}", type=int, default=size)
    args = parser.parse_args()
    now = int(time.time())
    with tempfile.TemporaryDirectory() as home:
        path = Path(home) / "data" / "access.db"
        with closing(SqliteStore(path, create=True)) as store:
            made = fill(store, args.people, args.projects, args.keys, args.entries, now)
            server = Access(store, via="scale")
            owner = Caller(made["persons"][0].id)
            chance = random.Random(2)
            asked = [(key, secret) for key, secret in chance.sample(made["secrets"], min(500, args.keys))]
            names = {place.id: place.name for place in made["places"]}

            def request(item):
                key, secret = item
                caller = server.use_key(secret)
                server.permit(caller, Action.CLIENT_VIEW, names[min(key.projects)])

            result = {"sizes": vars(args), "file_mb": round(path.stat().st_size / 1e6)}
            result["first_key_request_today"] = measure(request, asked)
            result["key_request"] = measure(request, asked)
            result["list_people"] = measure(lambda _: server.people(owner), [0] * 20)
            result["list_keys"] = measure(lambda _: server.keys(owner), [0] * 20)
            result["newest_log"] = measure(lambda _: server.log(owner, 50), [0] * 20)
            result["refused_log"] = measure(lambda _: server.log(owner, 50, refused=True), [0] * 20)
            started = time.perf_counter()
            server.verify_log(owner)
            result["verify_log_s"] = round(time.perf_counter() - started, 1)
            result["other_projects"] = cross_checks(server, made)
    print(json.dumps(result, indent=2))
    sys.exit(1 if result["other_projects"]["wrong"] else 0)


if __name__ == "__main__":
    main()
