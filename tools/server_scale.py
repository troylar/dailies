"""Time server access at ten times a large team, and try every way into another project.

Run python -m tools.server_scale. The defaults are 500 people, 200 projects, 5,000 keys and
1,000,000 log entries, and 50 projects with work, the first of them with 10,000 issues.
It uses a temporary folder and made-up names only.
"""

import argparse
import json
import os
import random
import sqlite3
import sys
import tempfile
import time
import uuid
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from dailies.server import access, activity, backups, settings
from dailies.server.access import DAY, Access, Caller, Refused
from dailies.server.roles import Action, Role
from dailies.server.sqlite_projects import Projects
from dailies.server.sqlite_store import SqliteStore
from dailies.server.store import Entry, Key, Person, Project
from dailies.storage import Store
from dailies.tracker import Error
from tools.sync_scale import fill as fill_issues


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


def work_checks(server: Access, folder: Path, issues: int, files: int) -> dict:
    """Time requests on one large project, then try each of the others with a key for that one."""
    work = Projects(server, folder)
    owner = server.act_as("person0@example.com")
    with tempfile.TemporaryDirectory() as home:
        source = Path(home) / "work.db"
        fill_issues(source, issues, 1)
        local = Store(source)
        with closing(local.db):
            started = time.perf_counter()
            work.bring_in(owner, "Project 0", local)
            result = {"import_s": round(time.perf_counter() - started, 1)}
    for number in range(1, files):
        work.add(owner, f"Other {number}")
        work.call(owner, f"Other {number}", "create_issue", dict(key="O-1", title=f"Secret {number}"))
    caller = server.use_key(server.add_key(owner, "scale", ["Project 0"])[1])
    keys = [f"WEB-{n}" for n in random.Random(3).sample(range(issues), min(100, issues))]

    def run(tool: str, **fields):
        return lambda key: work.call(caller, "Project 0", tool, {k: v or key for k, v in fields.items()})

    def send(key: str) -> dict:
        change = dict(issue=key, tasks=[f"Sent for {key}"])
        return work.send(caller, "Project 0", "add_tasks", change, f"scale-{key}", days=90)

    result["find_issues"] = measure(run("find_issues", query=""), keys[:20])
    result["show_issue"] = measure(run("show_issue", issue=""), keys)
    result["add_tasks"] = measure(run("add_tasks", issue="", tasks=["One more"]), keys)
    result["now"] = measure(lambda _: work.now(caller, "Project 0", {}), keys[:10])
    result["send"] = measure(send, keys)
    result["send_again"] = measure(send, keys)
    item = dict(kind="issue", title="Ready soon", summary="Plain words", date=None)
    goals = [
        dict(
            id=f"goal-{n}", name=f"Goal {n}", goal="Ship it",
            tasks={f"WEB-{i}": [1, 2, 3] for i in range(n, issues, 20)},
        )
        for n in range(20)
    ]  # fmt: skip
    draft = work.draft_plan(owner, "Project 0", dict(version=1, project="Project 0", milestones=goals))
    work.approve_plan(owner, "Project 0", draft["draft"])
    items = [item | dict(id=key) for key in keys[:10]]
    items += [item | dict(kind="milestone", id=goal["id"]) for goal in goals]
    view = dict(title="Your project", summary="", items=items)
    started = time.perf_counter()
    work.client_share(owner, "Project 0", view, 0)
    result["client_share_s"] = round(time.perf_counter() - started, 2)
    server.set_role(owner, "client@example.com", "Project 0", Role.CLIENT)
    client = server.act_as("client@example.com")
    result["client_page"] = measure(lambda _: work.client_page(client, "Project 0"), keys[:20])

    def changed_page(key: str) -> dict:
        run("add_tasks", issue="", tasks=["Another"])(key)
        return work.client_page(client, "Project 0")

    result["client_page_after_a_change"] = measure(changed_page, keys[:20])
    result["plan"] = measure(lambda _: work.plan(caller, "Project 0"), keys[:20])
    result["now_again"] = measure(lambda _: work.now(caller, "Project 0", {}), keys[:20])
    leaked = 0
    for number in range(1, files):
        for name, key in ((f"Other {number}", "O-1"), ("Project 0", "O-1")):
            try:
                work.call(caller, name, "show_issue", dict(issue=key))
                leaked += 1
            except Error:
                pass
    repeated = 0
    for key in keys:
        shown = work.call(caller, "Project 0", "show_issue", dict(issue=key))["task_list"]
        repeated += sum(task["name"] == f"Sent for {key}" for task in shown) > 1
    return result | {"other_files_tried": 2 * (files - 1), "leaked": leaked, "sent_twice": repeated}


def backup_checks(home: Path, projects: list[str]) -> dict:
    """Time a backup of the large access data, and a restore of it onto an empty server."""
    for name in ("away", "secrets"):
        (home / name).mkdir()
    (home / "secrets" / "github").write_text("secret")
    backups.new_key(home / "secrets" / "key")
    lines = (
        '[address]\nowner = "person0@example.com"\nurl = "https://dailies.test"',
        '[sign_in.github]\nenabled = true\nclient_id = "id"\nclient_secret_file = "secrets/github"',
        '[backups]\nto = "away"\nkey_file = "secrets/key"\ncheck = false',
    )
    (home / "settings.toml").write_text("\n".join(lines))
    (home / "data" / "projects").mkdir()
    for id in projects:
        with closing(sqlite3.connect(home / "data" / "projects" / f"{id}.db")) as db:
            db.execute("CREATE TABLE empty(id)")
    result = {}

    def timed(name: str, run) -> None:
        started = time.perf_counter()
        run()
        result[name] = round(time.perf_counter() - started, 1)

    saved = backups.Backups(settings.load(home / "settings.toml", {}))
    timed("make_s", saved.make)
    result["file_mb"] = round(next((home / "away").iterdir()).stat().st_size / 1e6)
    moved = {settings.BY_NAME["storage.folder"].variable: "restored"}
    timed("restore_s", lambda: backups.Backups(settings.load(home / "settings.toml", moved)).restore(None))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name, size in (
        ("people", 500),
        ("projects", 200),
        ("keys", 5000),
        ("entries", 1_000_000),
        ("issues", 10_000),
        ("files", 50),
    ):
        parser.add_argument(f"--{name}", type=int, default=size)
    args = parser.parse_args()
    now = int(time.time())
    with tempfile.TemporaryDirectory() as home:
        os.umask(0o077)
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
            result["backup"] = backup_checks(Path(home), [place.id for place in made["places"]])
        with closing(SqliteStore(Path(home) / "work" / "access.db", create=True)) as store:
            server = Access(store, via="scale")
            server.start("person0@example.com", "")
            result["work"] = work_checks(server, Path(home) / "work", args.issues, args.files)
    print(json.dumps(result, indent=2))
    wrong = result["other_projects"]["wrong"], result["work"]["leaked"], result["work"]["sent_twice"]
    sys.exit(1 if any(wrong) else 0)


if __name__ == "__main__":
    main()
