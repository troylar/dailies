"""Project records, linked repositories and permanent IDs across copies and older databases."""

import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
import uuid
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, handoff, projects, recovery
from dailies.storage import Store
from dailies.tracker import Error

TABLES = ("project_registry", "project_repositories", "issue_identities")
PORTAL = "github.com/example/portal"


def downgrade(path):
    """Leave exactly what a schema 6 database held before project records existed."""
    with closing(sqlite3.connect(path)) as db, db:
        for table in TABLES:
            db.execute(f"DROP TABLE {table}")


class Projects(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.path = self.root / "work.db"
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=temp.name,
                DAILIES_DB=str(self.path),
                DAILIES_USER="Sam",
                DAILIES_FEATURE="",
                DAILIES_PROJECT="",
                DAILIES_SESSION="",
            )
        )

    def command(self, *args, path=None):
        with (
            patch.dict(os.environ, DAILIES_DB=str(path or self.path)),
            redirect_stdout(io.StringIO()) as output,
        ):
            cli.main(args)
        return output.getvalue()

    def data(self, *args, path=None):
        return json.loads(self.command(*args, "--json", path=path))

    def seed(self, path=None):
        for key in ("WEB-1", "WEB-2", "WEB-3"):
            self.command("plan", key, "Portal work", "--project", "Portal", path=path)
        self.command("plan", "ME-1", "Tidy notes", path=path)

    def git(self, *args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd or self.root, check=True, capture_output=True)

    def checkout(self, name, url=None):
        directory = self.root / name
        self.git("init", "-q", str(directory))
        if url:
            self.git("remote", "add", "origin", url, cwd=directory)
        return directory

    def assertRefused(self, message, *args):
        before = self.contents()
        with self.assertRaisesRegex(Error, message):
            self.command(*args)
        self.assertEqual(self.contents(), before)

    def contents(self, path=None):
        with closing(sqlite3.connect(path or self.path)) as db:
            return list(db.iterdump())

    def test_counts(self):
        self.seed()
        rows = self.data("project", "list")
        self.assertEqual(
            [(row["project"], row["issues"], row["repos"]) for row in rows],
            [("Personal", 1, []), ("Portal", 3, [])],
        )
        self.assertEqual(self.command("project", "list"), "Personal · 1 issue\nPortal · 3 issues\n")
        self.assertIn("No repositories", self.command("project", "show", "Portal"))

    def test_empty_store(self):
        message = "No projects yet. Create one with dailies plan KEY TITLE --project NAME.\n"
        self.assertEqual(self.command("project", "list"), message)
        self.assertEqual(self.data("project", "list"), [])
        with self.assertRaisesRegex(Error, "Unknown project Portal"):
            self.command("project", "repo", "Portal", "--add", "--remote", PORTAL)
        self.assertFalse(self.path.exists())

    def test_worktrees_share_one_repository(self):
        self.seed()
        first = self.checkout("first", "git@github.com:example/portal.git")
        self.git(
            "-c",
            "user.name=Sam",
            "-c",
            "user.email=sam@example.org",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "Start",
            cwd=first,
        )
        self.git("worktree", "add", "-q", str(self.root / "linked"), cwd=first)
        second = self.checkout("second", "https://sam:hunter2@github.com/Example/Portal")
        self.assertEqual(
            self.data("project", "repo", "Portal", "--add", "--path", str(first)),
            {"result": "linked", "project": "Portal", "remote": PORTAL},
        )
        before = self.contents()
        for directory in (self.root / "linked", second):
            output = self.command("project", "repo", "Portal", "--add", "--path", str(directory))
            self.assertIn("already linked", output)
            self.assertNotIn("hunter2", output)
        self.assertEqual(self.contents(), before)
        [repo] = self.data("project", "show", "Portal")["repos"]
        self.assertEqual((repo["remote"], repo["actor"]), (PORTAL, "Sam"))
        self.assertEqual(set(repo), {"remote", "added", "actor"})
        self.assertIn(f"  {PORTAL} · added ", self.command("project", "show", "Portal"))

    def test_checkout_path_stays_local(self):
        self.seed()
        directory = self.checkout("private-place", "https://token@github.com/example/portal.git")
        (directory / "docs").mkdir()
        self.command("project", "repo", "Portal", "--add", "--remote", f"https://{PORTAL}")
        self.command("project", "repo", "Portal", "--add", "--path", str(directory / "docs"))
        with closing(Store(self.path, read_only=True).db) as db:
            self.assertEqual(
                db.execute("SELECT checkout FROM project_repositories").fetchall(), [(str(directory),)]
            )
        project = self.data("project", "show", "Portal")
        hidden = ["private-place", PORTAL, project["id"], self.data("show", "WEB-1")["issue_id"]]
        self.assertNotIn("token", "".join(self.contents()))
        folder = self.root / "team"
        folder.mkdir()
        self.command("share", "--folder", str(folder), "--project", "Portal", "--as", "Sam")
        page = self.root / "update.html"
        self.command("publish", "WEB-1", "-o", str(page))
        store = Store(self.path, read_only=True)
        with closing(store.db):
            feed = json.dumps(store.event_batch(0, 100))
        shared = [file.read_text() for file in folder.rglob("*") if file.is_file()]
        self.assertTrue(shared)
        for text in (*shared, page.read_text(), feed):
            for value in hidden:
                self.assertNotIn(value, text)
        text = self.command("project", "show", "Portal") + self.command("project", "list")
        text += self.command("show", "WEB-1")
        for value in ("private-place", project["id"], hidden[-1]):
            self.assertNotIn(value, text)
        self.assertNotIn("private-place", json.dumps(project))

    def portal(self):
        """Make two worktrees of a linked repository."""
        self.seed()
        main = self.checkout("main", "git@github.com:example/portal.git")
        self.git(
            "-c",
            "user.name=a",
            "-c",
            "user.email=a@example.com",
            "commit",
            "--allow-empty",
            "-m",
            "x",
            cwd=main,
        )
        self.git("worktree", "add", str(self.root / "tree"), "-b", "next", cwd=main)
        self.command("project", "repo", "Portal", "--add", "--path", str(main))
        return main, self.root / "tree"

    def test_current_project_in_every_checkout(self):
        checkouts = [*self.portal(), self.checkout("clone", f"https://someone:secret@{PORTAL}")]
        uid = self.data("project", "show", "Portal")["id"]
        expected = dict(
            project="Portal", id=uid, remote=PORTAL, reason=None, source="repository", conflicts=[]
        )
        before = self.path.read_bytes()
        for directory in checkouts:
            self.assertEqual(self.data("project", "current", "--path", str(directory)), expected)
            with contextlib.chdir(directory):
                self.assertEqual(self.command("project", "current"), "Project Portal · from repository\n")
                self.assertEqual(self.data("info")["project"], expected)
                self.assertIn("Project Portal · from repository", self.command("info"))
        self.assertEqual(self.path.read_bytes(), before)

    def test_no_current_project(self):
        other = self.checkout("other", "https://github.com/example/other")
        odd = self.checkout("odd", "/srv/secret")
        for seeded in (False, True):
            if seeded:
                self.seed()
            for directory, reason in (
                (other, "example/other is not linked"),
                (odd, "Unsupported origin"),
                (self.root, "No origin remote"),
            ):
                with contextlib.chdir(directory):
                    row = self.data("project", "current")
                    self.assertEqual((row["project"], row["source"], row["conflicts"]), (None, "none", []))
                    self.assertIn(reason, row["reason"])
                    self.assertIn("No project · ", self.command("project", "current"))
                    self.assertNotIn("Project", self.command("info"))
            self.assertEqual(self.path.exists(), seeded)

    def test_environment_wins_over_the_repository(self):
        _, tree = self.portal()
        with contextlib.chdir(tree), patch.dict(os.environ, DAILIES_PROJECT="Billing"):
            with redirect_stderr(io.StringIO()) as errors:
                row = self.data("project", "current")
            self.assertEqual((row["project"], row["id"], row["source"]), ("Billing", None, "env"))
            self.assertEqual(row["conflicts"], [dict(project="Portal", source="repository")])
            self.assertEqual(errors.getvalue(), "This repository is linked to Portal.\n")
            self.assertIn(
                "Project Billing · from DAILIES_PROJECT · this repository is linked to Portal",
                self.command("plan", "B-1", "Send"),
            )
            self.assertEqual(self.data("show", "B-1")["project"], "Billing")
            with redirect_stderr(io.StringIO()):
                self.assertTrue(self.data("project", "current")["id"])
        with contextlib.chdir(self.root), patch.dict(os.environ, DAILIES_PROJECT="Billing"):
            self.assertIn("Project Billing · from DAILIES_PROJECT\n", self.command("plan", "B-2", "Send"))
        with patch.dict(os.environ, DAILIES_PROJECT="a\nb"), self.assertRaisesRegex(Error, "printable"):
            self.command("project", "current")

    def test_new_issues_go_to_the_current_project(self):
        _, tree = self.portal()
        with contextlib.chdir(tree):
            self.assertIn(
                "Project Portal · from repository", self.command("plan", "WEB-20", "Avatar upload")
            )
            event = self.data("plan", "WEB-21", "Avatar crop")
            self.assertEqual((event["project"], event["project_source"]), ("Portal", "repository"))
            self.assertIn(
                "Project Billing · this repository is linked to Portal",
                self.command("plan", "B-1", "Send", "--project", "Billing"),
            )
            with self.assertRaisesRegex(Error, "already exists"):
                self.command("plan", "WEB-20", "Avatar upload")
        with contextlib.chdir(self.root):
            self.assertNotIn("Project", self.command("plan", "ME-2", "Read"))
        for key, project in (("WEB-20", "Portal"), ("B-1", "Billing"), ("ME-2", "Personal")):
            self.assertEqual(self.data("show", key)["project"], project)

    def test_updates_name_their_project(self):
        _, tree = self.portal()
        file = self.root / "proof.txt"
        file.write_text("ok")
        updates = (("add", "Check"), ("note", "Seen"), ("attach", "--add", str(file)))
        with contextlib.chdir(tree):
            for action, *rest in updates:
                self.assertIn("\nProject Portal\n", self.command(action, "WEB-1", *rest))
                self.assertIn(
                    "\nProject Personal · this repository is linked to Portal\n",
                    self.command(action, "ME-1", *rest),
                )
            for action in ("add", "note"):
                self.assertEqual(self.data(action, "WEB-1", "More")["project"], "Portal")
                self.assertEqual(
                    self.data(action, "ME-1", "More")["conflicts"],
                    [dict(project="Portal", source="repository")],
                )
        with contextlib.chdir(self.root):
            self.assertNotIn("Project", self.command("add", "WEB-1", "Outside"))
            self.assertNotIn("project", self.data("note", "WEB-1", "Outside"))

    def test_several_repositories(self):
        self.seed()
        self.command("project", "repo", "Portal", "--add", "--remote", f"https://{PORTAL}")
        self.command(
            "project", "repo", "Portal", "--add", "--remote", "ssh://git@github.com/example/api.git"
        )
        self.assertIn(
            f"Portal · 3 issues · github.com/example/api · {PORTAL}", self.command("project", "list")
        )
        self.assertRefused("is not linked to Personal", "project", "repo", "Personal", "--remove", PORTAL)
        self.command("project", "repo", "Portal", "--remove", "GitHub.com/Example/Portal")
        [repo] = self.data("project", "show", "Portal")["repos"]
        self.assertEqual(repo["remote"], "github.com/example/api")

    def test_refusals(self):
        self.seed()
        self.command("plan", "PAY-1", "Invoices", "--project", "Billing")
        self.command("project", "repo", "Billing", "--add", "--remote", f"https://{PORTAL}")
        add = ("project", "repo", "Portal", "--add")
        self.assertRefused("already linked to Billing", *add, "--remote", "git@github.com:example/portal")
        plain = self.root / "plain"
        plain.mkdir()
        self.assertRefused(f"No origin remote in {plain}[.]$", *add, "--path", str(plain))
        fresh = self.checkout("fresh")
        self.assertRefused(f"No origin remote in {fresh}[.]$", *add, "--path", str(fresh))
        local = self.checkout("local", "/srv/secret/portal")
        self.assertRefused("Unsupported origin remote", *add, "--path", str(local))
        self.assertRefused("SSH or HTTPS repository URL", *add, "--remote", "https://example.org:bad/a/b")
        self.assertRefused("Unknown project Nope", "project", "show", "Nope", "--json")
        remove = ("project", "repo", "Portal", "--remove")
        self.assertRefused("Use the linked remote", *remove, "portal")
        self.assertRefused("with --add", *remove, PORTAL, "--path", ".")

    def test_default_checkout_is_the_current_directory(self):
        self.seed()
        previous = Path.cwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(self.checkout("fresh"))
        self.assertRefused(
            "No origin remote in the current directory", "project", "repo", "Portal", "--add"
        )
        os.chdir(self.checkout("here", f"https://{PORTAL}"))
        self.assertIn("linked", self.command("project", "repo", "Portal", "--add"))

    def test_independent_databases(self):
        other = self.root / "other.db"
        identities = []
        for path in (self.path, other):
            self.command("plan", "WEB-5", "Portal work", "--project", "Portal", path=path)
            identities.append(
                (
                    self.data("project", "show", "Portal", path=path)["id"],
                    self.data("show", "WEB-5", path=path),
                )
            )
        (left, first), (right, second) = identities
        self.assertNotEqual(left, right)
        self.assertNotEqual(first["issue_id"], second["issue_id"])
        for value in (left, right, first["issue_id"]):
            self.assertEqual(str(uuid.UUID(value)), value)

    def test_copied_database(self):
        self.command("plan", "WEB-8", "Before the copy", "--project", "Portal")
        self.command("add", "WEB-8", "Check the header")
        copy = self.root / "copy.db"
        recovery.snapshot(self.path, copy)
        before = self.data("show", "WEB-8")
        for path in (self.path, copy):
            self.command("plan", "WEB-9", "Different work", "--project", "Portal", path=path)
            self.assertEqual(self.data("show", "WEB-8", path=path)["issue_id"], before["issue_id"])
            self.assertEqual(
                self.data("show", "WEB-8", path=path)["tasks"][0]["task_id"], before["tasks"][0]["task_id"]
            )
        self.assertNotEqual(
            self.data("show", "WEB-9")["issue_id"], self.data("show", "WEB-9", path=copy)["issue_id"]
        )
        self.assertEqual(
            self.data("project", "show", "Portal")["id"],
            self.data("project", "show", "Portal", path=copy)["id"],
        )

    def test_issue_from_before_stored_ids(self):
        self.command("plan", "WEB-1", "Existing", "--project", "Portal")
        self.command("defaults", "Portal", "Review", "Release")
        downgrade(self.path)
        with closing(Store(self.path, read_only=True).db) as db:
            source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        # The rule used by every earlier release, written out independently.
        workspace = uuid.uuid5(uuid.NAMESPACE_URL, f"dailies:workspace:{source}")
        expected = str(uuid.uuid5(workspace, "issue:1"))
        before = self.path.read_bytes()
        self.assertEqual(self.data("show", "WEB-1")["issue_id"], expected)
        self.assertIsNone(self.data("project", "show", "Portal")["id"])
        store = Store(self.path, read_only=True)
        with closing(store.db):
            pin = handoff.preview(store, "WEB-1")["pin"]
            self.assertFalse(projects.available(store.db))
        self.assertEqual(self.path.read_bytes(), before)
        self.command("add", "WEB-1", "First task")
        stored = self.data("project", "show", "Portal")["id"]
        self.assertIsNotNone(stored)
        self.assertEqual(self.data("show", "WEB-1")["issue_id"], expected)
        self.assertEqual(self.data("handoff", "WEB-1", "--pin", pin)["pin"], pin)
        self.command("defaults", "Portal", "--clear")
        self.assertEqual(self.data("project", "show", "Portal")["id"], stored)

    def test_first_link_on_an_older_database(self):
        self.seed()
        downgrade(self.path)
        self.command("project", "repo", "Portal", "--add", "--remote", f"https://{PORTAL}")
        personal, portal = self.data("project", "list")
        self.assertIsNone(personal["id"])
        self.assertIsNotNone(portal["id"])
        self.assertEqual([repo["remote"] for repo in portal["repos"]], [PORTAL])

    def test_defaults_name_a_project(self):
        self.command("defaults", "Portal", "Review")
        self.assertEqual(self.data("project", "show", "Portal")["issues"], 0)
        self.command("defaults", "Typo", "--clear")
        self.assertEqual([row["project"] for row in self.data("project", "list")], ["Portal"])

    def test_defaults_from_an_older_database_name_a_project(self):
        self.command("defaults", "Portal", "Review")
        downgrade(self.path)
        self.assertEqual(
            self.data("project", "list"), [dict(id=None, project="Portal", issues=0, repos=[])]
        )
        self.command("project", "repo", "Portal", "--add", "--remote", f"https://{PORTAL}")
        self.assertIsNotNone(self.data("project", "show", "Portal")["id"])

    def test_backup_restore_and_rebuild(self):
        self.seed()
        self.command("project", "repo", "Portal", "--add", "--remote", f"https://{PORTAL}")
        projects_before = self.data("project", "list")
        issue = self.data("show", "WEB-2")["issue_id"]
        backup, restored = self.root / "backup.db", self.root / "restored.db"
        recovery.snapshot(self.path, backup)
        recovery.snapshot(backup, restored, restore=True)
        store = Store(restored)
        with closing(store.db), store.db:
            store.rebuild_summaries()
        self.assertEqual(self.data("project", "list", path=restored), projects_before)
        self.assertEqual(self.data("show", "WEB-2", path=restored)["issue_id"], issue)

    def test_read_commands_never_write(self):
        self.seed()
        self.command("project", "repo", "Portal", "--add", "--remote", f"https://{PORTAL}")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
        old = self.root / "old.db"
        shutil.copyfile(self.path, old)
        downgrade(old)
        for path in (self.path, old):
            before = path.read_bytes()
            for args in (("project", "list"), ("project", "show", "Portal"), ("show", "WEB-1"), ("list",)):
                self.command(*args, path=path)
                self.data(*args, path=path)
            self.assertEqual(path.read_bytes(), before)

    def test_concurrent_writes(self):
        self.seed()
        downgrade(self.path)
        barrier = threading.Barrier(4)
        results, failures = [], []

        def work(link):
            store = Store(self.path)
            with closing(store.db):
                try:
                    barrier.wait()
                    if link:
                        results.append(projects.link(store, "Portal", "Sam", PORTAL, None))
                    else:
                        store.write("ME-1", "note", "Sam", detail="Ready")
                except Exception as exc:
                    failures.append(exc)

        threads = [threading.Thread(target=work, args=(n < 2,)) for n in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failures, [])
        self.assertEqual(sorted(results), ["already linked", "linked"])
        with closing(Store(self.path, read_only=True).db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM project_repositories").fetchone(), (1,))
            self.assertEqual(
                db.execute("SELECT name FROM project_registry ORDER BY name").fetchall(),
                [("Personal",), ("Portal",)],
            )

    def test_large_store_uses_the_project_index(self):
        store = Store(self.path)
        with closing(store.db) as db:
            with db:
                db.executemany(
                    "INSERT INTO summaries VALUES (?,?,?,'{}','[]')",
                    ((f"K-{n}", f"Project {n % 20:02}", n) for n in range(10_000)),
                )
            statements = []
            db.set_trace_callback(statements.append)
            rows = projects.listing(db)
            db.set_trace_callback(None)
            self.assertEqual([row["issues"] for row in rows], [500] * 20)
            self.assertLessEqual(len(statements), 4)
            [scan] = [text for text in statements if "FROM summaries" in text]
            plan = db.execute("EXPLAIN QUERY PLAN " + scan).fetchall()
            self.assertIn("USING COVERING INDEX projects", plan[0][3])
