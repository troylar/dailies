"""Set up a server and manage its people, keys and activity log from a terminal on it."""

import argparse
import getpass
import json
import os
import sys
import uuid
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from ..storage import Store
from ..tracker import Error, require
from . import operations
from . import settings as options
from .access import KEY_DAYS, KEY_DAYS_MOST, LOG_DAYS_LEAST, Access, Caller, Rules
from .activity import WORDS
from .roles import MEANING, Action, Role
from .sqlite_projects import Projects
from .sqlite_store import SqliteStore
from .store import Entry, Key, Membership

DATA = "DAILIES_SERVER_DATA"
FILE = "access.db"
SECRET_LIMIT = 200


def count(text: str) -> int:
    if not text.isdecimal() or not 1 <= int(text) <= 10000:
        raise argparse.ArgumentTypeError("Use a whole number from 1 to 10000.")
    return int(text)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="dailies-server",
        description="Run a shared Dailies server and manage who can use it.",
        allow_abbrev=False,
    )
    p.add_argument("--data", help=f"folder for the server's data (default: {DATA} or ~/.dailies-server)")
    p.add_argument(
        "--settings", metavar="FILE", help=f"the server's settings file (default: {options.FILE}, if set)"
    )
    p.add_argument("--as", dest="email", metavar="EMAIL", help="person this command acts for")
    areas = p.add_subparsers(dest="area", required=True)

    def command(group, name: str, run: Callable, text: str) -> argparse.ArgumentParser:
        c = group.add_parser(name, help=text, description=text, allow_abbrev=False)
        c.add_argument("--json", action="store_true", help="print JSON")
        c.set_defaults(run=run)
        return c

    def area(name: str, text: str):
        a = areas.add_parser(name, help=text, description=text, allow_abbrev=False)
        return a.add_subparsers(dest="command", required=True)

    chosen = area("settings", "Write, check or explain the settings file")
    c = command(chosen, "new", settings_new, "Write a settings file that explains every setting")
    c.add_argument("file")
    command(chosen, "check", settings_check, "Check the settings file and show what it decides")
    command(chosen, "list", settings_list, "List every setting with its default and range")

    command(areas, "serve", serve, "Start the server")
    c = command(areas, "health", health, "Check that the server answers and can read its data")
    c.add_argument(
        "--serving", action="store_true", help="check only what a restart can fix, as a container does"
    )
    c.add_argument("--strict", action="store_true", help="fail on warnings too, for monitoring")
    c = command(areas, "tls", tls_check, "Try each kind of connection and show what the server accepts")
    c.add_argument("--certificate", metavar="FILE", help="trust this certificate for the check")

    c = command(areas, "init", init, "Create the server's data and its first owner")
    c.add_argument("--email", required=True, dest="owner")
    c.add_argument("--name", default="")

    projects = area("project", "Add, list or remove projects")
    command(projects, "add", project_add, "Add a project").add_argument("name")
    c = command(projects, "import", project_import, "Copy a project from a local Dailies database")
    c.add_argument("name")
    c.add_argument("--from", dest="source", required=True, metavar="FILE", help="the local database")
    c.add_argument(
        "--leave-out", action="store_true", help="skip issues with text that looks like a password or key"
    )
    command(projects, "list", project_list, "List the projects you can open")
    c = command(projects, "journal", project_journal, "Show what happened in a project, oldest first")
    c.add_argument("name")
    c.add_argument("--after", type=int, default=0, help="only entries numbered above this")
    c.add_argument("--limit", type=count, default=50, help="how many, up to 200")
    command(
        projects, "remove", project_remove, "Remove a project and everyone's access to it"
    ).add_argument("name")

    people = area("person", "Add, list or remove people")
    c = command(people, "add", person_add, "Put someone on a project, change their role or add an owner")
    c.add_argument("address", metavar="EMAIL")
    c.add_argument("--name", default="", help="their name, if they are new")
    c.add_argument("--project")
    c.add_argument("--role", type=Role, choices=list(Role))
    c.add_argument("--owner", action="store_true", help="give them the whole server")
    command(people, "list", person_list, "List people and their roles")
    c = command(people, "remove", person_remove, "Remove someone from a project or from the server")
    c.add_argument("address", metavar="EMAIL")
    where = c.add_mutually_exclusive_group(required=True)
    where.add_argument("--project", help="take them off this project only")
    where.add_argument("--everywhere", action="store_true", help="remove them and cancel their keys")

    c = command(people, "invite", person_invite, "Make a one-time sign-in link for someone")
    c.add_argument("address", metavar="EMAIL")
    c = command(people, "sign-out", person_sign_out, "End someone's browser sessions")
    c.add_argument("address", metavar="EMAIL")

    keys = area("key", "Make, list or remove keys for assistants")
    c = command(keys, "add", key_add, "Make a key that can never do more than you can")
    c.add_argument("name", help="what the key is for, such as laptop-claude")
    c.add_argument("--project", action="append", required=True, help="repeat to choose more")
    c.add_argument("--days", type=count, help=f"1 to {KEY_DAYS_MOST} (default: {KEY_DAYS})")
    only = c.add_mutually_exclusive_group()
    only.add_argument("--read-only", action="store_true")
    only.add_argument(
        "--results-only", action="store_true", help="only add test and CI results, for one project"
    )
    c.add_argument("--to", metavar="FILE", help="save the key to a new private file instead of showing it")
    command(keys, "list", key_list, "List keys that have not been removed")
    command(keys, "remove", key_remove, "Cancel a key").add_argument("id")

    c = command(areas, "check", check, "See whether a person or key may do something right now")
    c.add_argument("action", type=Action, choices=list(Action))
    c.add_argument("--project", required=True)
    c.add_argument("--key-file", metavar="FILE", help="check this key. Use - to read it from input")

    c = command(areas, "call", call, "Run one operation on a project, as a person or with a key")
    c.add_argument("tool", choices=list(operations.BY_NAME))
    c.add_argument("--project", required=True)
    c.add_argument("--with", dest="fields", default="{}", metavar="JSON", help="its arguments")
    c.add_argument("--id", default="", help="for a change: use the same one to try again")
    c.add_argument(
        "--from", dest="said", default="{}", metavar="JSON", help="where it came from, as the sender says"
    )
    c.add_argument("--key-file", metavar="FILE", help="use this key. Use - to read it from input")

    saved = area("backup", "Make, check and restore encrypted backups")
    c = command(saved, "key", backup_key, "Make the key that encrypts and opens your backups")
    c.add_argument("file")
    command(saved, "make", backup_make, "Make a backup now")
    command(saved, "list", backup_list, "List the backups, oldest first")
    c = command(saved, "check", backup_check, "Fetch a backup and prove that it can be restored")
    c.add_argument("name", nargs="?", help="the newest one if you leave it out")
    c = command(saved, "status", backup_status, "Fail if the newest backup is too old, for monitoring")
    c = command(saved, "restore", backup_restore, "Restore a backup where the server has no data yet")
    c.add_argument("name", nargs="?", help="the newest one if you leave it out")
    c.add_argument("--keep-keys", action="store_true", help="let assistant keys from then work again")

    log = area("log", "Read, export and check the activity log")
    c = command(log, "show", log_show, "Show the newest entries")
    c.add_argument("--limit", type=count, default=50)
    c.add_argument("--refused", action="store_true", help="only what was refused")
    command(log, "export", log_export, "Print every entry as one JSON object per line")
    c = command(log, "verify", log_verify, "Check that no entry was changed")
    c.add_argument("--seen", metavar="NUMBER:HASH", help="also match an entry from an earlier check")
    c.add_argument("--project", help="check one project's history, and match --seen against it")
    c = command(log, "keep", log_keep, "Set how long entries are kept and drop older ones")
    c.add_argument("days", type=count, help=f"{LOG_DAYS_LEAST} or more")
    command(log, "prune", log_prune, "Drop entries older than the log keeps")
    return p


def shown(args: argparse.Namespace, data: object, text: str) -> None:
    print(json.dumps(data, ensure_ascii=False) if args.json else text)


def moment(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def init(access: Access, args: argparse.Namespace) -> None:
    person = access.start(args.owner, args.name)
    shown(args, asdict(person), f"Server data created. {person.email} is the owner.")


def work(access: Access, args: argparse.Namespace) -> Projects:
    return Projects(access, data_folder(args))


def project_add(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    project = work(access, args).add(caller, args.name)
    shown(args, asdict(project), f"Added {project.name}. Only owners can open it so far.")


def project_import(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    source = Store(args.source, existing=True, existing_timeout=8)
    source.origin = "Server import"
    with closing(source.db):
        project, report = work(access, args).bring_in(caller, args.name, source, leave_out=args.leave_out)
    text = f"Copied {project.name} with {report['issues']} issues. Only owners can open it so far."
    if report["left_out"]:
        text += "\nLeft out: " + ", ".join(report["left_out"])
    shown(args, asdict(project) | report, text)


def project_list(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    found = access.projects(caller)
    names = "\n".join(project.name for project in found) or "No projects yet."
    shown(args, [asdict(project) for project in found], names)


def project_journal(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    page = work(access, args).journal(caller, args.name, args.after, args.limit)
    lines = [
        f"{row['number']}  {row['received']}  {row.get('kind', '-')}  {row['sentence']}"
        + ("  (corrected later)" if row.get("corrected_by") else "")
        for row in page["entries"]
    ]
    if page["next"]:
        lines.append(f"More: --after {page['next']}")
    shown(args, page, "\n".join(lines) or "Nothing yet.")


def project_remove(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    project = access.remove_project(caller, args.name)
    shown(args, asdict(project), f"Removed {project.name}. Nobody can open it now.")


def person_add(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    require(
        bool(args.project) == bool(args.role) != args.owner, "Use --project with --role, or --owner alone."
    )
    if args.owner:
        person = access.add_owner(caller, args.address, args.name)
        text = f"{person.email} is now an owner. They need a new invite, to make a passkey."
        shown(args, {"email": person.email, "owner": True}, text)
        return
    changed = access.set_role(caller, args.address, args.project, args.role, args.name)
    word = "is now" if changed else "is already"
    shown(
        args,
        {"email": args.address, "project": args.project, "role": args.role, "changed": changed},
        f"{args.address} {word} {'' if args.role is Role.VIEWER else 'a '}{args.role.words} on {args.project}.",
    )


def membership_text(item: Membership) -> str:
    if item.person.owner:
        place = "owner"
    elif item.project:
        place = f"{item.role.words} on {item.project.name}"
    else:
        place = "no projects"
    return f"{item.person.email}  {item.person.name}  {place}"


def person_list(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    found = access.people(caller)
    lines = "\n".join(map(membership_text, found)) or "No people you can manage."
    shown(args, [asdict(item) for item in found], lines)


def person_remove(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    if args.project:
        access.drop_role(caller, args.address, args.project)
        text = f"{args.address} can no longer open {args.project}."
    else:
        access.remove_person(caller, args.address)
        text = f"{args.address} was removed. Their keys no longer work."
    shown(args, {"email": args.address, "project": args.project, "removed": True}, text)


def person_invite(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    from .sign_in import SignIn

    chosen = settings(args)
    code = SignIn(access, chosen.lengths).invite(caller, args.address)
    link = f"{chosen.url}/invite#{code}"
    text = f"Send this link to {args.address} yourself. It works once, for {chosen['invites.days']} days.\n{link}"
    shown(args, {"email": args.address, "link": link}, text)


def person_sign_out(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    access.sign_out(caller, args.address)
    shown(args, {"email": args.address, "signed_out": True}, f"{args.address} has to sign in again.")


def key_data(key: Key) -> dict:
    return asdict(key) | {"projects": sorted(key.projects), "read_only": key.read_only}


def key_add(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    def make() -> tuple[Key, str]:
        return access.add_key(
            caller,
            args.name,
            args.project,
            days=args.days,
            read_only=args.read_only,
            results_only=args.results_only,
        )

    if not args.to:
        key, secret = make()
        text = (
            f"Key {key.id} works until {moment(key.expires)}. Save it now, it is not shown again.\n{secret}"
        )
        shown(args, key_data(key) | {"secret": secret}, text)
        return
    # Open the file first. If it cannot be written, no key is made.
    path = Path(args.to).expanduser()
    place, key = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), None
    try:
        with os.fdopen(place, "w") as file:
            key, secret = make()
            file.write(secret + "\n")
            file.flush()
            os.fsync(place)
    except BaseException:
        path.unlink()
        if key:  # Nobody has its secret.
            access.remove_key(caller, key.id)
        raise
    shown(args, key_data(key), f"Key {key.id} works until {moment(key.expires)}. Saved to {path}.")


def key_list(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    found, now = access.keys(caller), access.now()

    def line(key: Key) -> str:
        state = "expired" if key.expires <= now else "works until"
        used = f"last used {moment(key.last_used)}" if key.last_used else "never used"
        limit = {"read": "read only", "write": "can change work", "results": "adds results only"}.get(
            key.scope
        )
        return f"{key.id}  {key.name}  {limit}  {state} {moment(key.expires)}  {used}"

    lines = "\n".join(map(line, found)) or "No keys yet."
    shown(args, [key_data(key) for key in found], lines)


def key_remove(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    key = access.remove_key(caller, args.id)
    shown(args, {"id": key.id, "removed": True}, f"Key {key.id} ({key.name}) no longer works.")


def read_secret(source: str) -> str:
    if source == "-":
        return sys.stdin.read(SECRET_LIMIT).strip()
    with open(Path(source).expanduser(), encoding="utf-8", errors="replace") as file:
        return file.read(SECRET_LIMIT).strip()


def identity(access: Access, args: argparse.Namespace) -> Caller:
    return access.use_key(read_secret(args.key_file)) if args.key_file else access.act_as(args.email)


def call(access: Access, args: argparse.Namespace) -> None:
    try:
        fields = json.loads(args.fields)
    except (ValueError, RecursionError) as exc:
        raise Error("Use a JSON object with --with.") from exc
    require(isinstance(fields, dict), "Use a JSON object with --with.")
    try:
        origin = json.loads(args.said)
    except (ValueError, RecursionError) as exc:
        raise Error("Use a JSON object with --from.") from exc
    chosen = operations.BY_NAME[args.tool]
    uid = args.id or (str(uuid.uuid4()) if chosen.writes else "")
    result = work(access, args).operate(
        identity(access, args), args.project, args.tool, fields, operations.Sent(uid, origin=origin)
    )
    print(json.dumps(result, ensure_ascii=False, indent=None if args.json else 2))


def check(access: Access, args: argparse.Namespace) -> None:
    caller = identity(access, args)
    project = access.permit(caller, args.action, args.project)
    who = "This key" if args.key_file else "This person"
    shown(
        args,
        {"allowed": True, "action": args.action, "project": project.name},
        f"Allowed. {who} can {MEANING[args.action]} on {project.name}.",
    )


def log_show(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    entries, names = access.log(caller, args.limit, refused=args.refused)

    def line(entry: Entry) -> str:
        who = names.get(entry.actor, "unknown")
        if entry.key:
            who += f" with key {names.get(entry.key, entry.key)}"
        about = [names.get(id, id) for id in (entry.subject, entry.project) if id]
        about += [entry.detail] if entry.detail else []
        return "  ".join(
            [str(entry.number), moment(entry.at), entry.outcome, who, WORDS[entry.action], *about]
        )

    text = "\n".join(map(line, entries)) or "Nothing was refused."
    shown(args, [asdict(entry) for entry in entries], text)


def log_export(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    for entry in access.export_log(caller):
        print(json.dumps(asdict(entry)))


def log_verify(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    mark = access.verify_log(caller, None if args.project else args.seen)
    text = f"No entry was changed. Save this somewhere else to check against later:\n{mark}"
    found, broken, lines = {}, [], []
    names = [args.project] if args.project else [project.name for project in access.projects(caller)]
    projects = work(access, args)
    for name in names:
        try:
            newest, waiting = projects.check_history(caller, name, args.seen if args.project else None)
        except Error as error:
            broken.append(f"{name}: {error}")
            continue
        found[name] = dict(newest=newest, waiting=waiting)
        late = f" · {waiting} not chained yet" if waiting else ""
        lines.append(f"{name} {newest}{late}")
    require(not broken, " ".join(broken))
    text = "\n".join([text, *lines])
    shown(args, {"verified": True, "newest": mark, "projects": found}, text)


def log_keep(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    dropped = access.keep_log(caller, args.days)
    shown(
        args,
        {"days": args.days, "dropped": dropped},
        f"The log is kept for {args.days} days. Dropped {dropped} older entries.",
    )


def log_prune(access: Access, args: argparse.Namespace, caller: Caller) -> None:
    dropped = access.prune_log(caller)
    shown(args, {"dropped": dropped}, f"Dropped {dropped} older entries.")


def settings_file(args: argparse.Namespace) -> str | None:
    return args.settings or os.environ.get(options.FILE)


def settings(args: argparse.Namespace) -> options.Settings:
    path = settings_file(args)
    require(path, f"Name the settings file with --settings FILE or {options.FILE}.")
    return options.load(Path(path).expanduser())


def settings_new(args: argparse.Namespace) -> None:
    path = Path(args.file).expanduser()
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
        file.write(options.starter())
    text = f"Wrote {path}. Fill in the owner, the address and one way to sign in."
    shown(args, {"file": str(path)}, text)


def settings_check(args: argparse.Namespace) -> None:
    chosen = settings(args)
    lines = [
        f"{name} = {'(not set)' if value is None else json.dumps(value)}"
        for name, value in chosen.values.items()
    ]
    shown(args, dict(chosen.values), "\n".join(lines) + "\nThese settings are valid.")


def settings_list(args: argparse.Namespace) -> None:
    rows = [
        dict(
            name=item.name,
            default=item.default,
            least=item.least if item.kind is int else None,
            most=item.most if item.kind is int else None,
            choices=list(item.choices),
            variable=item.variable,
            help=item.help,
        )
        for item in options.SETTINGS
    ]
    shown(args, rows, "\n".join(f"{row['name']}\n  {row['help']}\n  {row['variable']}" for row in rows))


def with_server(run: Callable[[], None]) -> None:
    try:
        run()
    except ModuleNotFoundError as exc:
        if (exc.name or "").startswith("dailies"):
            raise
        raise Error("The server needs more parts. Run pip install 'dailies-tracker[server]'.") from exc


def serve(args: argparse.Namespace) -> None:
    def start() -> None:
        from .serve import run

        run(settings(args))

    with_server(start)


def health(args: argparse.Namespace) -> None:
    def ask() -> None:
        from .health import report

        found = report(settings(args), full=not args.serving)
        wrong = found["failures"] + (found["warnings"] if args.strict else [])
        lines = [] if found["failures"] else ["The server answers."]
        lines += [f"Failed: {each}" for each in found["failures"]]
        lines += [f"Warning: {each}" for each in found["warnings"]]
        lines += [f"{name}: {value}" for name, value in found["facts"].items()]
        data = dict(healthy=not wrong, failures=found["failures"], warnings=found["warnings"])
        shown(args, data | found["facts"], "\n".join(lines))
        require(not wrong, " ".join(wrong))

    with_server(ask)


def tls_check(args: argparse.Namespace) -> None:
    from .tls import QUANTUM_SIGNATURE, probe

    chosen = settings(args)
    place = chosen["address.listen"], chosen["address.port"], chosen.host
    own = None if chosen.certificate else chosen.folder / "self-signed.crt"
    rows = probe(*place, Path(args.certificate).expanduser() if args.certificate else own)
    if chosen.quantum_certificate:
        rows += probe(*place, chosen.quantum_certificate, QUANTUM_SIGNATURE)

    def line(row: dict) -> str:
        result = (
            f"accepted, {row['negotiated']} with {row['cipher']}, signed with {row['signature']}"
            if row["accepted"]
            else "refused"
        )
        return f"{row['version']} {row['offered']}: {result}"

    shown(args, rows, "\n".join(map(line, rows)))


def with_backups(args: argparse.Namespace, run: Callable) -> None:
    def start() -> None:
        from .backups import Backups

        run(Backups(settings(args)))

    with_server(start)


def backup_key(args: argparse.Namespace) -> None:
    def make() -> None:
        from .backups import new_key

        path = Path(args.file).expanduser()
        new_key(path)
        text = f"Saved a new backup key in {path}.\nCopy it somewhere else now, such as a password manager."
        shown(args, dict(file=str(path)), text + " Without it, nobody can open your backups.")

    with_server(make)


def backup_make(args: argparse.Namespace) -> None:
    def make(backups) -> None:
        made = backups.make()
        tried = " It was fetched again and can be opened." if backups.settings["backups.check"] else ""
        shown(args, asdict(made), f"Made {made.name}.{tried}")
        wrong = [f" Could not copy {', '.join(made.left_out)}."] if made.left_out else []
        if made.changed:
            wrong.append(f" The history does not check for {', '.join(made.changed)}.")
        kept = " Complete backups from before are kept. Run dailies-server health."
        require(not wrong, "This backup is incomplete." + "".join(wrong) + kept)

    with_backups(args, make)


def backup_list(args: argparse.Namespace) -> None:
    def show(backups) -> None:
        found = backups.list()
        lines = "\n".join(
            f"{moment(each.made)}  {each.name}" + ("  incomplete" if each.incomplete else "")
            for each in found
        )
        shown(args, [asdict(each) for each in found], lines or "No backups yet.")

    with_backups(args, show)


def described(name: str, contents) -> str:
    text = f"{name}, from {moment(contents.made)}, with {len(contents.names) - 1} projects"
    if contents.left_out:
        lacking = ", ".join(f"{row['name']} ({row['id']})" for row in contents.left_out)
        text += f". It is incomplete and lacks {lacking}"
    if contents.changed:
        names = ", ".join(row["name"] for row in contents.changed)
        text += f". The history does not check for {names}"
    return text


def backup_check(args: argparse.Namespace) -> None:
    def check(backups) -> None:
        name, contents = backups.check(args.name)
        shown(
            args,
            dict(name=name) | asdict(contents),
            f"This backup can be restored: {described(name, contents)}.",
        )

    with_backups(args, check)


def backup_status(args: argparse.Namespace) -> None:
    def check(backups) -> None:
        found = backups.list()
        require(found, "There are no backups yet.")
        see = "See dailies-server log show --refused."
        require(
            not found[-1].incomplete,
            f"The newest backup, from {moment(found[-1].made)}, is incomplete. {see}",
        )
        late = backups.clock() - found[-1].made > 2 * 3600 * backups.settings["backups.every_hours"]
        require(not late, f"The newest backup is from {moment(found[-1].made)}. {see}")
        shown(args, asdict(found[-1]), f"The newest backup is from {moment(found[-1].made)}.")

    with_backups(args, check)


def backup_restore(args: argparse.Namespace) -> None:
    def restore(backups) -> None:
        name, contents = backups.restore(args.name, keep_keys=args.keep_keys)
        newer = [each for each in backups.list() if each.incomplete and each.made > contents.made]
        keys = "still work" if args.keep_keys else "were canceled"
        text = (
            f"Restored {described(name, contents)}.\nEveryone must sign in again. Assistant keys {keys}."
            "\nRoles, removals and passkeys are as they were then. Check dailies-server person list before you start the server."
        )
        if newer and not args.name:
            text += (
                f"\nA newer but incomplete backup was not used: {newer[-1].name}."
                " To use it instead, restore it by name into an empty folder."
            )
        shown(args, dict(name=name) | asdict(contents), text)

    with_backups(args, restore)


def data_folder(args: argparse.Namespace) -> Path:
    if settings_file(args) and not args.data:
        return settings(args).folder
    return Path(args.data or os.environ.get(DATA) or "~/.dailies-server").expanduser()


ALONE = (  # These do not open the server's data first.
    settings_new,
    settings_check,
    settings_list,
    serve,
    health,
    tls_check,
    backup_key,
    backup_make,
    backup_list,
    backup_check,
    backup_status,
    backup_restore,
)


def account() -> str:
    """Name the account that runs this command. In a container it often has only a number."""
    try:
        return getpass.getuser()
    except (OSError, KeyError):  # Python before 3.13 raises KeyError.
        return f"account {os.getuid()}"


def main(argv: list[str]) -> None:
    args = parser().parse_args(argv)
    if args.run in ALONE:
        args.run(args)
        return
    folder = data_folder(args)
    rules = settings(args).rules if settings_file(args) else Rules()
    # A launched assistant's own session must not limit or label what the server saves.
    for name in ("DAILIES_FEATURE", "DAILIES_SESSION"):
        os.environ.pop(name, None)
    creating = args.run is init
    with closing(SqliteStore(folder / FILE, create=creating)) as store:
        access = Access(store, via=f"command line ({account()})", rules=rules)
        if creating:
            try:
                init(access, args)
            except BaseException:
                (folder / FILE).unlink()
                raise
        elif args.run in (check, call):
            args.run(access, args)
        else:
            args.run(access, args, access.act_as(args.email))


def entrypoint() -> None:
    try:
        main(sys.argv[1:])
    except (Error, OSError) as exc:
        sys.exit(f"dailies-server: {exc}")
    except KeyboardInterrupt:
        sys.exit(130)
