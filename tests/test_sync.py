"""Team sync: two databases, one folder, and files that arrive late, damaged or changed by hand."""

import gzip
import io
import json
import os
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr, redirect_stdout
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

from dailies import cli, sync, sync_format, sync_publish, sync_receive
from dailies.storage import Store
from dailies.tracker import Error

build_parser = cli.parser
PARSER_VARIABLES = ("DAILIES_USER", "DAILIES_AGENT", "DAILIES_LANE", "DAILIES_CONFIG", "DAILIES_TEAM")


@lru_cache
def parser_for(environment):
    """Building the parser takes most of a command's time. Its defaults depend only on these variables."""
    return build_parser()


def cached_parser():
    return parser_for(tuple(sorted(item for item in os.environ.items() if item[0] in PARSER_VARIABLES)))


SECRET = "password = hunter2hunter2"


class SyncCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "shared"
        self.folder.mkdir()
        values = dict(HOME=temp.name, DAILIES_FEATURE="", DAILIES_SESSION="", DAILIES_PROJECT="")
        self.enterContext(patch.dict(os.environ, values))
        self.enterContext(patch.object(cli, "parser", cached_parser))
        self.dana("plan", "WEB-5", "Invite a user", "--project", "Portal")
        self.dana("add", "WEB-5", "Write the email")
        self.dana("plan", "SEC-1", "Hidden plan", "--project", "Skunkworks")
        self.sam("plan", "WEB-5", "Something else", "--project", "Portal")

    def path(self, who):
        return self.root / who / "work.db"

    def run_as(self, who, *args):
        self.errors = io.StringIO()
        with (
            patch.dict(os.environ, DAILIES_DB=str(self.path(who)), DAILIES_USER=who),
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(self.errors),
        ):
            self.code = cli.main(args) or 0
        return output.getvalue()

    def dana(self, *args):
        return self.run_as("dana", *args)

    def sam(self, *args):
        return self.run_as("sam", *args)

    def data(self, who, *args):
        return json.loads(self.run_as(who, *args, "--json"))

    def join(self, *projects):
        self.dana("sync", "folder", str(self.folder), "--as", "Dana")
        for project in projects or ["Portal"]:
            self.dana("sync", "on", project)
        self.dana("sync", "run")
        self.sam("sync", "folder", str(self.folder), "--as", "Sam")
        self.sam("sync", "run")

    def both(self):
        sent = self.data("dana", "sync", "run")
        return sent, self.data("sam", "sync", "run")["received"][0]

    def source(self, who):
        with closing(sqlite3.connect(self.path(who))) as db:
            return db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]

    def directory(self, who="dana"):
        return self.folder / sync_format.FOLDER / self.source(who)

    def manifest(self):
        return json.loads((self.directory() / sync_format.MANIFEST).read_text())["body"]

    def forge(self, change=None, kind="events", *, body=None):
        """Rewrite one part and the manifest with correct checksums, as somebody with folder access could."""
        manifest = dict(self.manifest(), **(body or {}))
        manifest["revision"] += 1
        for part in manifest["projects"][0]["parts"] if change else ():
            if part[0] == kind:
                file = self.directory() / f"{part[2]}.json.gz"
                rows = json.loads(gzip.decompress(file.read_bytes()))["rows"]
                rows = change(rows) or rows
                raw = sync_format.encode_part(manifest["projects"][0]["id"], kind, part[1], rows)
                part[2:] = [sync_format.sha256(raw), len(raw)]
                (self.directory() / f"{part[2]}.json.gz").write_bytes(raw)
        (self.directory() / sync_format.MANIFEST).write_bytes(sync_format.encode_manifest(manifest))

    def content(self):
        """Everything in the folder as text, including names."""
        text = []
        for path in self.folder.rglob("*"):
            text.append(str(path.relative_to(self.folder)))
            if path.is_file():
                raw = path.read_bytes()
                text.append((gzip.decompress(raw) if path.suffix == ".gz" else raw).decode())
        return "\n".join(text)

    def titles(self):
        return {row["key"]: row["title"] for row in self.data("sam", "--person", "Dana", "list")}


class Journey(SyncCase):
    def test_a_teammate_sees_new_work_and_two_issues_with_one_key_stay_apart(self):
        self.join()
        self.assertEqual(self.titles(), {"WEB-5": "Invite a user"})
        self.assertIn("Dana · last update just now", self.errors.getvalue())
        self.assertEqual(self.data("sam", "show", "WEB-5")["title"], "Something else")
        self.dana("start", "WEB-5", "1")
        self.dana("note", "WEB-5", "Half way")
        sent, received = self.both()
        self.assertEqual((sent["sent"]["result"], received["result"]), ("sent", "updated"))
        now = self.data("sam", "--person", "dana", "now")
        self.assertEqual(
            [(row["state"], row["text"]) for row in now["now"]["items"]], [("working", "Write the email")]
        )
        # The permanent IDs are the same on both computers.
        mine, theirs = (
            self.data("dana", "show", "WEB-5"),
            self.data("sam", "--person", "dana", "show", "WEB-5"),
        )
        self.assertEqual(
            (mine["issue_id"], mine["tasks"][0]["task_id"]),
            (theirs["issue_id"], theirs["tasks"][0]["task_id"]),
        )
        self.assertEqual(
            [
                e["detail"]
                for e in self.data("sam", "--person", "dana", "timeline", "WEB-5")["events"]
                if "detail" in e
            ],
            ["", "Half way"],
        )

    def test_a_request_for_me_in_a_teammates_issue_is_listed_as_mine(self):
        self.join()
        self.dana("wait", "WEB-5", "1", "Approve the text", "--on", "sam")
        self.both()
        needs = self.data("sam", "--person", "dana", "now")["now"]["needs_you"]
        self.assertEqual([row["text"] for row in needs], ["Approve the text"])

    def test_syncing_twice_changes_nothing(self):
        self.join()
        self.dana("sync", "run")
        before = {path: path.stat().st_mtime_ns for path in self.folder.rglob("*")}
        self.assertEqual(self.dana("sync", "run"), "Nothing new\n")
        self.assertEqual(self.sam("sync", "run"), "Nothing new\n")
        self.assertEqual({path: path.stat().st_mtime_ns for path in self.folder.rglob("*")}, before)

    def test_decisions_discussions_milestones_and_repositories_arrive(self):
        self.dana("decision", "WEB-5", "--add", "Send it at once")
        thread = self.data("dana", "thread", "WEB-5", "--new", "Tone", "--text", "How formal?")["message"]
        self.dana("project", "repo", "Portal", "--add", "--remote", "https://github.com/example/portal")
        plan = self.data("dana", "milestones", "export", "Portal")
        plan["milestones"] = [dict(id="pilot", name="Pilot", goal="Ready", tasks={"WEB-5": [1]})]
        file = self.root / "plan.json"
        file.write_text(json.dumps(plan))
        self.dana("milestones", "draft", "Portal", "--from", str(file))
        self.dana("milestones", "apply", "Portal", "--draft", "v1")
        link = "https://github.com/example/portal/issues/7"
        self.dana("link", "WEB-5", link)
        check = dict(version=1, id="c", kind="source_check", source="github", actor="Dana")
        check.update(
            repository="github.com/example/portal",
            happened_at="2026-01-05T09:00:00Z",
            data=dict(result="complete"),
        )
        with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(json.dumps(check).encode()))):
            self.dana("post")
        self.join()
        self.assertIn("Send it at once", self.sam("--person", "dana", "decision", "WEB-5"))
        self.assertIn("How formal?", self.sam("--person", "dana", "thread", "WEB-5"))
        self.assertIn(
            "github.com/example/portal", self.sam("--person", "dana", "project", "show", "Portal")
        )
        self.assertIn("Pilot", self.sam("--person", "dana", "milestones", "show", "Portal"))
        mine = self.data("dana", "sources", "Portal")
        theirs = self.data("sam", "--person", "dana", "sources", "Portal")
        self.assertEqual(theirs, mine)
        self.assertIn(link, json.dumps(theirs))
        # A correction and a closed thread reach a copy that already has the message.
        self.dana(
            "thread",
            "WEB-5",
            "--correct",
            thread,
            "--revision",
            "1",
            "--reason",
            "Typo",
            "--text",
            "How casual?",
        )
        self.both()
        self.assertIn("How casual?", self.sam("--person", "dana", "thread", "WEB-5"))

    def test_later_decisions_arrive_and_other_files_are_ignored(self):
        self.dana("decision", "WEB-5", "--add", "First")
        self.join()
        (sync_receive.root(str(self.path("sam"))) / "notes.db").write_text("Not a copy")
        self.dana("decision", "WEB-5", "--add", "Second")
        self.both()
        self.assertIn("Second", self.sam("--person", "dana", "decision", "WEB-5"))

    def test_two_syncs_at_once_do_the_work_once(self):
        self.join()
        for step in range(3):
            self.dana("note", "WEB-5", f"Step {step}")
        for who in ("dana", "sam"):
            with ThreadPoolExecutor(6) as pool:
                results = list(pool.map(sync.run, [str(self.path(who))] * 6))
            self.assertEqual([row for row in results if sync.failed(row)], [])
        self.assertEqual(
            self.data("sam", "--person", "dana", "timeline", "WEB-5")["events"],
            self.data("dana", "timeline", "WEB-5")["events"],
        )

    def test_a_day_offline_catches_up_once(self):
        self.join()
        for step in range(5):
            self.dana("note", "WEB-5", f"Step {step}")
            self.dana("sync", "run")
        self.sam("sync", "run")
        self.sam("sync", "run")
        events = self.data("sam", "--person", "dana", "timeline", "WEB-5")["events"]
        self.assertEqual(events, self.data("dana", "timeline", "WEB-5")["events"])

    def test_long_histories_are_split_and_only_the_end_is_written_again(self):
        with patch.object(sync_publish, "PART_ROWS", 3):
            for step in range(7):
                self.dana("decision", "WEB-5", "--add", f"Decision {step}")
            self.join()
            kinds = [part[0] for part in self.manifest()["projects"][0]["parts"]]
            self.assertEqual((kinds.count("events"), kinds.count("decisions")), (3, 3))
            self.dana("note", "WEB-5", "Fills the last part")
            sent, _ = self.both()
            self.assertEqual(sent["sent"]["files"], 1)
            for step in range(2):
                self.dana("note", "WEB-5", f"Starts another {step}")
                self.both()
        self.assertEqual(
            self.data("sam", "--person", "dana", "timeline", "WEB-5")["events"],
            self.data("dana", "timeline", "WEB-5")["events"],
        )


class Privacy(SyncCase):
    def test_other_projects_and_paths_never_reach_the_folder(self):
        store = Store(self.path("dana"))
        with closing(store.db):
            store.write("WEB-5", "parent", "Dana", parent="SEC-1")
            store.write("WEB-5", "depends", "Dana", add="local:SEC-1", condition="Wait for it")
            store.write(
                "WEB-5",
                "session",
                "Claude",
                user="dana",
                operation="start",
                session="s1",
                repo="/Users/dana/portal",
                worktree="/Users/dana/portal-2",
                branch="invite",
            )
        checkout = self.root / "checkout"
        checkout.mkdir()
        with closing(sqlite3.connect(self.path("dana"))) as db, db:
            [uid] = db.execute("SELECT id FROM project_registry WHERE name='Portal'").fetchone()
            db.execute(
                "INSERT INTO project_repositories VALUES ('github.com/example/portal',?,1,'dana','CLI',?)",
                (uid, str(checkout)),
            )
        self.join()
        text = self.content()
        self.assertIn("Invite a user", text)
        for private in ("SEC-1", "Skunkworks", "Hidden", "/Users/dana", str(checkout), str(self.root)):
            self.assertNotIn(private, text)
        # A link between two synced projects is kept.
        self.dana("sync", "on", "Skunkworks")
        self.both()
        self.assertEqual(self.data("sam", "--person", "dana", "show", "WEB-5")["parent"], "SEC-1")
        self.assertIn("local:SEC-1", self.content())

    def test_a_repository_name_is_kept(self):
        event = dict(kind="session", repo="example/portal", worktree="/x")
        self.assertEqual(sync_format.outgoing(event, None), dict(kind="session", repo="example/portal"))

    def test_turning_sync_off_removes_the_project_everywhere(self):
        self.join("Portal", "Skunkworks")
        self.assertEqual(set(self.titles()), {"WEB-5", "SEC-1"})
        self.assertIn("Removed from the folder", self.dana("sync", "off", "Skunkworks"))
        self.assertNotIn("Hidden plan", self.content())
        self.dana("note", "SEC-1", "Still private")
        self.both()
        self.assertEqual(set(self.titles()), {"WEB-5"})
        self.assertNotIn("Still private", self.content())
        self.assertIn("already off", self.dana("sync", "off", "Skunkworks"))
        self.assertIn("already on", self.dana("sync", "on", "Portal"))

    def test_a_withdrawn_note_and_decision_leave_the_folder_and_the_copy(self):
        with patch.object(sync_publish, "PART_ROWS", 3):
            note = self.dana("note", "WEB-5", "Regrettable words").split(" · ")[1].split()[0]
            decision = self.data("dana", "decision", "WEB-5", "--add", "Unwise choice")["decision"]
            self.dana("note", "WEB-5", "Fine words")
            self.join()
            self.dana("withdraw", "WEB-5", "--note", note)
            self.dana("decision", "WEB-5", "--redact", decision)
            self.both()
        copy = self.sam("--person", "dana", "timeline", "WEB-5") + self.sam(
            "--person", "dana", "decision", "WEB-5"
        )
        for text in (self.content(), copy):
            self.assertNotIn("Regrettable", text)
            self.assertNotIn("Unwise", text)
        self.assertIn("Fine words", copy)

    def test_an_old_credential_keeps_its_issue_local_until_it_is_withdrawn(self):
        self.dana("plan", "WEB-6", "Rotate keys", "--project", "Portal")
        self.dana("note", "WEB-6", "placeholder")
        self.dana("decision", "WEB-6", "--add", "Rotate monthly")
        self.dana("thread", "WEB-6", "--new", "When", "--text", "Friday?")
        # Written before Dailies screened for credentials.
        with closing(sqlite3.connect(self.path("dana"))) as db, db:
            db.execute("UPDATE events SET event=replace(event,'placeholder',?)", (SECRET,))
        self.join()
        self.assertEqual(self.titles().keys(), {"WEB-5"})
        self.assertNotIn("hunter2", self.content())
        self.assertIn("may contain a password or key: WEB-6", self.dana("sync", "status"))
        self.assertIn("WEB-6", self.dana("sync", "run"))
        self.dana("note", "WEB-6", "Something harmless")
        self.assertEqual(self.data("dana", "sync", "run")["sent"]["held"], ["WEB-6"])
        [note] = [row["note"] for row in self.data("dana", "withdraw", "WEB-6") if row["at"]][-1:]
        self.dana("withdraw", "WEB-6", "--note", note)
        self.both()
        self.assertEqual(self.titles().keys(), {"WEB-5", "WEB-6"})
        self.assertNotIn("hunter2", self.content())

    def test_a_held_issue_without_decisions_or_discussions(self):
        self.dana("note", "WEB-5", "placeholder")
        with closing(sqlite3.connect(self.path("dana"))) as db, db:
            db.execute("UPDATE events SET event=replace(event,'placeholder',?)", (SECRET,))
        self.join()
        self.dana("note", "WEB-5", "Harmless")
        self.assertEqual(self.data("dana", "sync", "run")["sent"]["held"], ["WEB-5"])

    def test_a_suspicious_project_plan_stops_the_project(self):
        self.join()
        with closing(sqlite3.connect(self.path("dana"))) as db, db:
            [uid] = db.execute("SELECT id FROM project_registry WHERE name='Portal'").fetchone()
            db.execute(
                "INSERT INTO project_repositories VALUES (?,?,1,'dana','CLI','')",
                ("github.com/example/password=hunter2hunter2", uid),
            )
        self.dana("note", "WEB-5", "News")
        print_out = self.dana("sync", "run")
        self.assertNotIn("hunter2", self.content() + print_out)
        self.assertEqual(self.code, 1)

    def test_a_suspicious_decision_is_held_too(self):
        self.dana("decision", "WEB-5", "--add", "placeholder")
        with closing(sqlite3.connect(self.path("dana"))) as db, db:
            db.execute("UPDATE decisions SET body=?", (SECRET,))
        self.join()
        self.assertNotIn("hunter2", self.content())
        self.assertEqual(self.data("dana", "sync", "status")["held"], ["WEB-5"])


class Arrival(SyncCase):
    """The folder service can deliver files late, half finished or in any order."""

    def parts(self, kind="events"):
        found = [part for part in self.manifest()["projects"][0]["parts"] if part[0] == kind]
        return [self.directory() / f"{part[2]}.json.gz" for part in found]

    def test_nothing_is_read_before_the_manifest(self):
        (self.folder / sync_format.FOLDER / sync_format.new_id()).mkdir(parents=True)
        self.sam("sync", "folder", str(self.folder), "--as", "Sam")
        self.assertIn("waiting · Their list of files has not arrived yet.", self.sam("sync", "run"))
        self.assertEqual(self.code, 0)

    def test_history_waits_for_its_beginning(self):
        with patch.object(sync_publish, "PART_ROWS", 2):
            for step in range(4):
                self.dana("note", "WEB-5", f"Step {step}")
            self.dana("sync", "folder", str(self.folder), "--as", "Dana")
            self.dana("sync", "on", "Portal")
            self.dana("sync", "run")
        first, *_ = self.parts()
        raw = first.read_bytes()
        first.unlink()
        self.sam("sync", "folder", str(self.folder), "--as", "Sam")
        self.assertIn("3 files not here yet", self.sam("sync", "run"))
        self.assertEqual(self.titles(), {})
        self.assertIn("3 files missing", self.sam("sync", "status"))
        # Half a file is still arriving, not damaged.
        first.write_bytes(raw[:50])
        self.assertIn("waiting", self.sam("sync", "run"))
        first.write_bytes(raw)
        self.assertIn("updated", self.sam("sync", "run"))
        self.assertEqual(self.titles(), {"WEB-5": "Invite a user"})

    def test_a_damaged_file_is_skipped_and_the_earlier_copy_stays(self):
        self.join()
        self.dana("note", "WEB-5", "New")
        self.dana("sync", "run")
        [file] = self.parts()
        raw = file.read_bytes()
        file.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        self.assertIn(f"skipped · 1 damaged file skipped: {file.name}", self.sam("sync", "run"))
        self.assertEqual(self.code, 1)
        self.assertEqual(self.titles(), {"WEB-5": "Invite a user"})
        self.assertNotIn("New", self.sam("--person", "dana", "timeline", "WEB-5"))
        file.write_bytes(raw)
        self.sam("sync", "run")
        self.assertIn("New", self.sam("--person", "dana", "timeline", "WEB-5"))

    def test_the_author_replaces_missing_and_cut_off_files(self):
        self.join()
        [file] = self.parts()
        file.write_bytes(b"")
        (self.directory() / sync_format.MANIFEST).write_text("half a man")
        self.dana("sync", "run")
        self.assertGreater(file.stat().st_size, 0)
        self.assertEqual(self.sam("sync", "run"), "Nothing new\n")

    def test_an_older_manifest_and_conflict_copies_are_ignored(self):
        self.join()
        manifest = self.directory() / sync_format.MANIFEST
        old = manifest.read_bytes()
        (self.directory() / "manifest (Dana's conflicted copy).json").write_bytes(b"{}")
        self.dana("note", "WEB-5", "Latest")
        self.both()
        manifest.write_bytes(old)
        self.assertIn("An older file arrived late", self.sam("sync", "run"))
        self.assertIn("Latest", self.sam("--person", "dana", "timeline", "WEB-5"))
        # The author notices and writes the right one again.
        self.dana("sync", "run")
        self.assertEqual(self.sam("sync", "run"), "Nothing new\n")

    def test_a_new_start_keeps_the_old_copy_until_it_is_complete(self):
        self.join()
        self.dana("sync", "on", "Skunkworks")
        self.dana("sync", "run")
        [file] = self.parts()
        raw = file.read_bytes()
        file.unlink()
        self.assertIn("waiting", self.sam("sync", "run"))
        self.assertEqual(self.titles(), {"WEB-5": "Invite a user"})
        file.write_bytes(raw)
        self.sam("sync", "run")
        self.assertEqual(set(self.titles()), {"WEB-5", "SEC-1"})
        self.assertEqual(len(list(sync_receive.root(str(self.path("sam"))).glob("*.db"))), 1)

    def test_later_history_waits_for_an_earlier_file_that_changed(self):
        with patch.object(sync_publish, "PART_ROWS", 3):
            self.join()
            self.dana("add", "WEB-5", "Second task")
            self.dana("start", "WEB-5", "2")
            self.dana("sync", "run")
            first, *later = self.parts()
        self.assertTrue(later)
        raw = first.read_bytes()
        first.unlink()
        self.assertIn("waiting", self.sam("sync", "run"))
        self.assertEqual(self.titles(), {"WEB-5": "Invite a user"})
        first.write_bytes(raw)
        self.sam("sync", "run")
        theirs = self.data("sam", "--person", "dana", "show", "WEB-5")["tasks"]
        self.assertEqual(len(theirs), 2)
        mine = self.data("dana", "show", "WEB-5")["tasks"]
        self.assertEqual([task["task_id"] for task in theirs], [task["task_id"] for task in mine])

    def test_decisions_and_replies_wait_for_what_they_belong_to(self):
        self.dana("decision", "WEB-5", "--add", "Send it at once")
        thread = self.data("dana", "thread", "WEB-5", "--new", "Tone", "--text", "How formal?")["message"]
        self.dana(
            "thread",
            "WEB-5",
            "--correct",
            thread,
            "--revision",
            "1",
            "--reason",
            "Typo",
            "--text",
            "Casual?",
        )
        for kind in ("events", "messages"):
            with self.subTest(kind=kind):
                self.dana("sync", "folder", str(self.folder), "--as", "Dana")
                self.dana("sync", "on", "Portal")
                self.dana("sync", "run")
                [file] = self.parts(kind)
                raw = file.read_bytes()
                file.unlink()
                who = f"reader-{kind}"
                self.run_as(who, "plan", "OWN-1", "Mine")
                self.run_as(who, "sync", "folder", str(self.folder), "--as", who)
                self.assertIn("waiting", self.run_as(who, "sync", "run"))
                file.write_bytes(raw)
                self.run_as(who, "sync", "run")
                self.assertIn("Send it at once", self.run_as(who, "--person", "dana", "decision", "WEB-5"))
                self.assertIn("Casual?", self.run_as(who, "--person", "dana", "thread", "WEB-5"))

    def test_a_restart_repairs_a_damaged_file(self):
        self.join()
        [file] = self.parts()
        raw = file.read_bytes()
        file.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        self.dana("sync", "restart")
        self.assertEqual(file.read_bytes(), raw)

    def test_replaced_files_stay_for_an_hour(self):
        self.join()
        [old] = self.parts()
        self.dana("note", "WEB-5", "New")
        self.dana("sync", "run")
        self.assertTrue(old.exists())
        os.utime(old, (1, 1))
        self.dana("sync", "run")
        self.assertFalse(old.exists())


class Untrusted(SyncCase):
    """Somebody with access to the folder can write correct checksums. Bad content must stay out."""

    def setUp(self):
        super().setUp()
        self.dana("decision", "WEB-5", "--add", "Send it at once")
        self.join()
        self.good = (self.directory() / sync_format.MANIFEST).read_bytes()

    def restore(self):
        (self.directory() / sync_format.MANIFEST).write_bytes(self.good)

    def refused(self, text="damaged file"):
        output = self.sam("sync", "run")
        self.assertIn(text, output)
        self.assertEqual(self.code, 1)
        self.assertEqual(self.titles(), {"WEB-5": "Invite a user"})
        self.assertEqual(self.data("sam", "show", "WEB-5")["title"], "Something else")

    def test_unexpected_history_is_refused(self):
        def event(**changes):
            return lambda rows: rows[0][2].update(changes)

        for change in (
            lambda rows: ["text"],
            lambda rows: rows[0].pop(),
            lambda rows: rows[0].__setitem__(0, 0),
            lambda rows: rows[0].__setitem__(3, "not an id"),
            event(at=-1),
            event(at=True),
            event(actor=None),
            event(user=5),
            event(title="\x1b[2J"),
            event(nested=[{"\x07": 1}]),
            event(attachment=dict(url="javascript:alert(1)")),
            event(attachment="text"),
        ):
            with self.subTest(change=change):
                self.forge(change)
                self.refused()
                self.restore()

    def test_an_issue_that_cannot_be_replayed_is_left_out_and_reported(self):
        self.dana("plan", "WEB-6", "Fine", "--project", "Portal")
        self.dana("sync", "run")

        def add_unknown_task(rows):
            broken = dict(kind="done", id=99, state="done", at=1.0, actor="x")
            return [*rows, [10**6, "WEB-5", broken, None]]

        self.forge(add_unknown_task)
        self.sam("sync", "run")
        self.assertEqual(self.titles(), {"WEB-6": "Fine"})
        self.assertIn("1 issue could not be read", self.sam("sync", "status"))
        # Later entries cannot bring half of it back.
        self.forge(
            lambda rows: [
                *rows,
                [10**6 + 1, "WEB-5", dict(kind="note", at=2.0, actor="x", detail=""), None],
            ]
        )
        self.sam("sync", "run")
        self.assertEqual(self.titles(), {"WEB-6": "Fine"})

    def test_an_issue_cannot_claim_another_project(self):
        self.forge(lambda rows: rows[0][2].update(project="Payroll"))
        self.sam("sync", "run")
        self.assertEqual(self.titles(), {})

    def test_unexpected_decisions_and_projects_are_refused(self):
        self.forge(lambda rows: rows[0].__setitem__(2, "yesterday"), "decisions")
        self.refused()
        self.restore()
        for field, row in (
            ("created", "now"),
            ("repositories", [["../../etc", 1, "x"]]),
            ("plans", [[1, "v0", [], 1, "a", "b", None]]),
            ("plans", [[1, "v0", [dict(id="BAD")], 1, "a", "b", None, None]]),
            ("checks", [["gitlab", 1, None, None]]),
        ):
            with self.subTest(field=field, row=row):
                self.forge(lambda rows, field=field, row=row: rows[0].update({field: row}), "project")
                self.refused()
                self.restore()

    def test_a_decision_for_an_unknown_issue_is_ignored(self):
        self.forge(lambda rows: rows[0].__setitem__(1, "PAY-1"), "decisions")
        self.sam("sync", "run")
        self.assertEqual(self.code, 0)

    def test_a_changed_manifest_is_refused(self):
        path = self.directory() / sync_format.MANIFEST
        good = path.read_text()
        for text in (
            "[" * 100_000,
            "[]",
            json.dumps(dict(body=[], sha256="")),
            good.replace("Portal", "Payroll"),
        ):
            with self.subTest(text=text[:20]):
                path.write_text(text)
                self.refused("skipped")
        path.write_text(good)
        part = ["events", 0, "0" * 64, 5]
        project = self.manifest()["projects"][0]
        for body in (
            dict(schema="dailies.sync.v9"),
            dict(name="\x1b[2J"),
            dict(at=10**400),
            dict(at=float("inf")),
            dict(projects=[dict(project, id="../../etc")]),
            dict(projects=[project, project]),
            dict(projects=[dict(project, parts=[["events", 0, "../../etc/passwd", 5]])]),
            dict(projects=[dict(project, parts=[part, part])]),
        ):
            with self.subTest(body=body):
                self.forge(body=body)
                self.refused("skipped")
                path.write_text(good)

    def test_a_part_must_be_what_the_manifest_says(self):
        directory = self.directory()
        uid = self.manifest()["projects"][0]["id"]

        def part(raw, size=None):
            digest = sync_format.sha256(raw)
            (directory / f"{digest}.json.gz").write_bytes(raw)
            return ["events", 0, digest, len(raw) if size is None else size]

        for raw, size in (
            (b"plain text", None),
            (gzip.compress(b"{}")[:-9], None),
            (gzip.compress(b"[1"), None),
            (sync_format.encode_part(uid, "events", 7, []), None),
            (b"x", sync_format.MAX_FILE + 1),
        ):
            with self.subTest(raw=raw[:12], size=size), self.assertRaises(Error):
                sync_format.read_part(directory, uid, part(raw, size))
        big = part(gzip.compress(b" " * 1000))
        with patch.object(sync_format, "MAX_CONTENT", 10), self.assertRaisesRegex(Error, "too large"):
            sync_format.read_part(directory, uid, big)

    def test_links_in_the_folder_are_not_followed(self):
        own = self.directory()
        moved = self.root / "elsewhere"
        own.rename(moved)
        own.symlink_to(moved)
        self.assertEqual(self.data("sam", "sync", "run")["received"], [])
        self.assertIn("Remove the link", self.dana("sync", "run"))


class Settings(SyncCase):
    def test_first_steps_explain_what_is_missing(self):
        self.assertIn("Everything stays on this computer", self.dana("sync", "status"))
        self.assertIsNone(self.data("dana", "sync", "status")["folder"])
        for args in (["sync", "run"], ["sync", "on", "Portal"], ["sync", "restart"]):
            with self.subTest(args=args), self.assertRaisesRegex(Error, "Choose a shared folder first"):
                self.dana(*args)
        with self.assertRaisesRegex(Error, "Choose a shared folder first"):
            self.run_as("new", "sync", "status")
        with self.assertRaisesRegex(Error, "existing folder"):
            self.dana("sync", "folder", str(self.root / "none"), "--as", "Dana")
        with self.assertRaisesRegex(Error, "outside the shared folder"):
            self.dana("sync", "folder", str(self.root), "--as", "Dana")
        with self.assertRaisesRegex(Error, "up to 60"):
            self.dana("sync", "folder", str(self.folder), "--as", "D" * 61)
        self.dana("sync", "folder", str(self.folder), "--as", "Dana")
        self.assertIn("not yet", self.dana("sync", "status"))
        with self.assertRaisesRegex(Error, "Unknown project"):
            self.dana("sync", "on", "Protal")

    def test_a_reader_needs_no_project(self):
        self.join()
        self.run_as("lee", "sync", "folder", str(self.folder), "--as", "Lee")
        self.assertIn("Dana · updated", self.run_as("lee", "sync", "run"))
        status = self.data("lee", "sync", "status")
        self.assertEqual([person["name"] for person in status["people"]], ["Dana", "Sam"])

    def test_the_folder_can_be_away_for_a_while(self):
        self.join()
        self.folder.rename(self.root / "unmounted")
        output = self.dana("sync", "run")
        self.assertIn("Your work is saved here", output)
        self.assertEqual(self.code, 1)
        self.assertFalse(self.folder.exists())
        self.assertIn("Problem", self.dana("sync", "status"))
        self.assertIn("Still in the folder until the next sync", self.dana("sync", "off", "Portal"))
        (self.root / "unmounted").rename(self.folder)
        self.dana("sync", "run")
        self.assertNotIn("Invite a user", self.content())
        self.assertNotIn("Problem", self.dana("sync", "status"))

    def test_a_disk_error_is_reported_in_plain_words(self):
        self.join()
        with patch.object(sync_publish, "write_file", side_effect=OSError("disk")):
            self.dana("note", "WEB-5", "x")
            self.assertIn("Your work is saved here", self.dana("sync", "run"))

    def test_a_new_folder_gets_everything(self):
        self.join()
        other = self.root / "other"
        other.mkdir()
        self.dana("sync", "folder", str(other), "--as", "Dana")
        self.dana("sync", "folder", str(other), "--as", "Dana L")
        self.dana("sync", "run")
        self.sam("sync", "folder", str(other), "--as", "Sam")
        self.sam("sync", "run")
        self.assertEqual(self.data("sam", "sync", "status")["people"][0]["name"], "Dana L")

    def test_a_restored_database_does_not_overwrite_newer_updates(self):
        self.join()
        backup = self.path("dana").with_name("backup.db")
        with closing(sqlite3.connect(self.path("dana"))) as old, closing(sqlite3.connect(backup)) as new:
            old.backup(new)
        self.dana("note", "WEB-5", "After the backup")
        self.both()
        for suffix in ("-wal", "-shm"):
            Path(str(self.path("dana")) + suffix).unlink(missing_ok=True)
        backup.replace(self.path("dana"))
        self.dana("note", "WEB-5", "On the restored copy")
        self.assertIn("dailies sync restart", self.dana("sync", "run"))
        self.assertIn("Sent your latest work", self.dana("sync", "restart"))
        self.sam("sync", "run")
        timeline = self.sam("--person", "dana", "timeline", "WEB-5")
        self.assertIn("On the restored copy", timeline)
        self.assertNotIn("After the backup", timeline)

    def test_an_interrupted_sync_is_repeated(self):
        self.join()
        self.dana("note", "WEB-5", "Important")
        original = sync_publish.write_file

        def stop(path, raw):
            if path.name == sync_format.MANIFEST:
                raise OSError("interrupted")
            original(path, raw)

        with patch.object(sync_publish, "write_file", stop):
            self.dana("sync", "run")
        self.dana("sync", "run")
        self.sam("sync", "run")
        self.assertIn("Important", self.sam("--person", "dana", "timeline", "WEB-5"))

    def test_an_interrupted_removal_is_finished_by_the_next_sync(self):
        note = self.dana("note", "WEB-5", "Regrettable words").split(" · ")[1].split()[0]
        self.join("Portal", "Skunkworks")
        original = sync_publish.write_file

        def stop(path, raw):
            if path.name == sync_format.MANIFEST:
                raise OSError("interrupted")
            original(path, raw)

        for change, private in (
            (("sync", "off", "Skunkworks"), "Hidden plan"),
            (("withdraw", "WEB-5", "--note", note), "Regrettable words"),
        ):
            with self.subTest(private=private):
                self.assertIn(private, self.content())
                with patch.object(sync_publish, "write_file", stop):
                    self.dana(*change)
                    self.dana("sync", "run")
                self.assertIn(private, self.content())
                self.dana("sync", "run")
                self.assertNotIn(private, self.content())

    def test_an_idle_computer_still_says_it_is_there(self):
        self.join()
        later = time.time() + 2 * 3600
        with (
            patch("dailies.storage.time.time", return_value=later),
            patch("dailies.cli.time.time", return_value=later),
        ):
            self.sam("--person", "dana", "now")
            self.assertIn("last update 2 h ago · may have stopped syncing", self.errors.getvalue())
            self.assertTrue(self.data("sam", "sync", "status")["people"][0]["old"])
            self.dana("sync", "run")
            self.sam("sync", "run")
            self.assertFalse(self.data("sam", "sync", "status")["people"][0]["old"])

    def test_sharing_pause_stops_sending_but_not_reading(self):
        self.join()
        self.sam("sync", "on", "Portal")
        self.sam("sharing", "pause")
        self.dana("note", "WEB-5", "News")
        self.dana("sync", "run")
        output = self.sam("sync", "run")
        self.assertIn("Not sent · Publication paused", output)
        self.assertIn("Dana · updated", output)
        self.assertIn("Paused", self.sam("sync", "status"))
        self.assertNotIn("Something else", self.content())

    def test_limits_and_assistant_sessions(self):
        self.join()
        with self.assertRaisesRegex(Error, "at least 10"):
            self.dana("sync", "run", "--interval", "1")
        with (
            patch.dict(os.environ, DAILIES_SESSION="s"),
            self.assertRaisesRegex(Error, "outside a launched"),
        ):
            self.dana("sync", "off", "Portal")
        with patch.object(sync_receive, "MAX_PEOPLE", 0):
            self.assertEqual(self.data("sam", "sync", "run")["received"], [])

    def test_a_teammates_work_is_read_only(self):
        self.join()
        for args in (["note", "WEB-5", "x"], ["decision", "WEB-5", "--add", "x"]):
            with self.subTest(args=args), self.assertRaisesRegex(Error, "read-only"):
                self.sam("--person", "dana", *args)
        with self.assertRaisesRegex(Error, "Nothing received from Kim"):
            self.sam("--person", "Kim", "now")

    def test_two_computers_with_one_name_are_told_apart(self):
        self.join()
        self.run_as("laptop", "plan", "APP-1", "On the laptop", "--project", "App")
        self.run_as("laptop", "sync", "folder", str(self.folder), "--as", "dana")
        self.run_as("laptop", "sync", "on", "App")
        self.run_as("laptop", "sync", "run")
        self.sam("sync", "run")
        with self.assertRaisesRegex(Error, r"more than one computer.*\(App\)"):
            self.sam("--person", "dana", "now")
        self.assertIn("On the laptop", self.sam("--person", self.source("laptop")[:8], "list"))

    def test_follow_repeats_and_survives_problems(self):
        self.join()
        self.dana("note", "WEB-5", "x")
        broken = sqlite3.OperationalError("database is locked")
        results = [sync.run, sync.run, broken, broken, sync.run]
        with patch.object(
            sync, "run", side_effect=lambda path, real=sync.run: self.step(results, real, path)
        ):
            for json_flag in ([], ["--json"]):
                results = [None, None, broken, broken]
                self.results = results
                with (
                    patch.object(sync.time, "sleep", side_effect=[None, None, None, KeyboardInterrupt]),
                    patch("sys.stdout", new=io.StringIO()) as output,
                    self.assertRaises(KeyboardInterrupt),
                ):
                    sync.follow(str(self.path("dana")), 60, bool(json_flag))
                self.assertEqual(output.getvalue().count("database is locked"), 1)

    def step(self, _, real, path):
        outcome = self.results.pop(0)
        if outcome:
            raise outcome
        return real(path)

    def test_follow_from_the_command_line(self):
        self.join()
        with (
            patch.object(sync.time, "sleep", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.dana("sync", "run", "--follow")

    def test_long_lists_are_shortened(self):
        self.assertIn("A, B, C, D, E and 1 more", sync.held_text(list("ABCDEF")))


if __name__ == "__main__":
    unittest.main()
