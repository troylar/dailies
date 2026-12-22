"""The shared update format: one record per report, no guesses, and separate results in a batch."""

import io
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, projects, seen, status_updates, web
from dailies.storage import Store
from dailies.tracker import Error

PORTAL = "github.com/example/portal"
FIRST, SECOND, THIRD = "a" * 40, "b" * 40, "c" * 40


def update(**changes):
    document = dict(
        version=1,
        id="note-1",
        kind="note",
        source="assistant",
        actor="Reviewer",
        issue_key="WEB-5",
        happened_at="2026-01-05T09:00:00Z",
        data={"text": "Draft saving works offline."},
    )
    document.update(changes)
    return {name: value for name, value in document.items() if value is not None}


def commit(sha=FIRST, **changes):
    data = changes.pop("data", dict(commit=sha, branch="drafts", subject="Save drafts"))
    return update(**(dict(id=sha, kind="commit", source="git", repository=PORTAL, data=data) | changes))


class UpdateCase(unittest.TestCase):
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
                DAILIES_SESSION="",
            )
        )
        self.command("plan", "WEB-5", "Save a draft", "--project", "Portal")
        self.command("plan", "WEB-6", "Share a draft", "--project", "Portal")
        self.command("plan", "BILL-1", "Send an invoice", "--project", "Billing")
        self.command("project", "repo", "Portal", "--add", "--remote", f"https://{PORTAL}")

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            self.code = cli.main(args)
        return output.getvalue()

    def data(self, *args):
        return json.loads(self.command(*args, "--json"))

    def send(self, document, *args):
        raw = document if isinstance(document, bytes) else json.dumps(document).encode()
        with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(raw))):
            return self.command("post", *args)

    def post(self, document):
        return json.loads(self.send(document, "--json"))["updates"]

    def events(self, key="WEB-5"):
        return self.data("timeline", key)["events"]

    def rows(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT count(*) FROM events").fetchone()[0]

    def assertRefused(self, document, message):
        before = self.rows()
        [row] = self.post(document)
        self.assertEqual((row["result"], self.code), ("refused", 1))
        self.assertRegex(row["error"], message)
        self.assertEqual(self.rows(), before)
        return row


class Updates(UpdateCase):
    def test_note_is_recorded_once(self):
        expected = dict(id="note-1", project="Portal", issue="WEB-5")
        self.assertEqual(self.post(update()), [dict(result="recorded", **expected)])
        self.assertEqual(self.code, 0)
        event = self.events()[-1]
        self.assertEqual(event["detail"], "Draft saving works offline.")
        self.assertEqual((event["actor"], event["origin"]), ("Reviewer", "assistant · update"))
        self.assertEqual(event["update"]["happened_at"], "2026-01-05T09:00:00Z")
        before = self.rows()
        later = update(observed_at="2026-01-06T09:00:00Z")
        self.assertEqual(self.post(later), [dict(result="already recorded", **expected)])
        self.assertEqual(self.rows(), before)
        self.assertRefused(update(data={"text": "Something else"}), "already used")
        # A posted note can be withdrawn like any other note.
        [note] = self.data("withdraw", "WEB-5")
        self.command("withdraw", "WEB-5", "--note", note["note"])
        self.assertNotIn("offline", self.command("timeline", "WEB-5"))

    def test_text_output_and_files(self):
        path = self.root / "update.json"
        path.write_text(
            json.dumps([update(evidence="https://example.com/run/7"), update(id="2", issue_key="NO-1")])
        )
        output = self.command("post", "--from", str(path))
        self.assertEqual(
            output, "Recorded · Portal · WEB-5\nRefused · Unknown issue_key NO-1. Run dailies list.\n"
        )
        self.assertEqual(self.code, 1)
        self.assertIn("https://example.com/run/7", self.events()[-1]["detail"])
        self.assertIn("Cannot read", self.command("post", "--from", str(self.root / "missing")))

    def test_batch_reports_each_update(self):
        rows = self.post([update(id="1"), update(id="2", version=2), "text", update(id="3")])
        self.assertEqual([row["result"] for row in rows], ["recorded", "refused", "refused", "recorded"])
        self.assertEqual([row["id"] for row in rows], ["1", "2", None, "3"])
        self.assertEqual(self.code, 1)

    def test_invalid_updates(self):
        for document, message in (
            (b"{", "Expected one JSON"),
            (b"[]", "1.100 updates"),
            (b" " * (status_updates.MAX_INPUT + 1), "256 KiB"),
            (update(version=2), "Unsupported update version"),
            (update(version=True), "Unsupported update version"),
            (update(actor=None, id=None), "Missing actor, id"),
            (update(surprise=1), "Unknown field"),
            (update(id=" "), "unique single-line id"),
            (update(kind="deploy"), "Unknown kind"),
            (update(kind=["note"]), "Unknown kind"),
            (update(source="Git Hub"), "short lowercase source"),
            (update(actor="two\nlines"), "single-line actor"),
            (update(issue_key=5), "single-line text"),
            (update(issue_id="x"), "one way"),
            (update(data=[]), "Expected an object"),
            (update(data={}), "A note needs text"),
            (update(data={"text": "bad\x07"}), "printable Markdown"),
            (update(data={"text": "password = hunter22"}), "Blocked update"),
            (update(happened_at="yesterday"), "ISO 8601 happened_at"),
            (update(happened_at=5), "ISO 8601 happened_at"),
            (update(happened_at="2026-01-05T09:00:00"), "timezone"),
            (update(observed_at="2999-01-01T00:00:00Z"), "in the future"),
            (update(evidence="file:///tmp/log"), "HTTP"),
            (update(repository="nowhere"), "repository URL"),
            (commit(repository=None), "needs its repository"),
            (commit("abc"), "full hash"),
            (commit(data=dict(commit=FIRST, subject="x" * 301)), "300 characters"),
            (commit(kind="commit_replaced", data=dict(commit=FIRST, replaced_by=FIRST)), "two different"),
        ):
            with self.subTest(message=message):
                self.assertRefused(document, message)

    def test_issue_is_never_guessed(self):
        self.command("link", "WEB-5", "example/portal#7", "https://jira.example.com/browse/AB-1")
        self.command("link", "WEB-6", "https://github.com/example/portal/issues/8", "--kind", "issue")
        self.command("link", "WEB-5", "AB-2")
        self.command("link", "WEB-6", "AB-2")
        for number, (link, key) in enumerate(
            (
                ("https://github.com/Example/portal/issues/7", "WEB-5"),
                ("example/portal#7", "WEB-5"),
                ("https://jira.example.com/browse/AB-1", "WEB-5"),
                ("example/portal#8", "WEB-6"),
            )
        ):
            [row] = self.post(update(id=str(number), issue_key=None, issue_link=link))
            self.assertEqual(row["issue"], key, link)
        row = self.assertRefused(update(id="x", issue_key=None, issue_link="AB-2"), "more than one")
        self.assertEqual(row["candidates"], ["WEB-5", "WEB-6"])
        # The text appears in an issue title, but nothing links to it.
        self.assertRefused(update(id="x", issue_key=None, issue_link="Save a draft"), "Unknown issue_link")
        self.assertRefused(update(id="x", issue_key=None), "Name the issue")
        row = self.assertRefused(commit(issue_key="BILL-1"), "No matching issue in Portal")
        self.assertEqual(row["candidates"], ["BILL-1"])

    def test_permanent_ids(self):
        project = self.data("project", "show", "Portal")["id"]
        issue = self.data("show", "WEB-5")["issue_id"]
        [row] = self.post(update(issue_key=None, issue_id=issue, project_id=project))
        self.assertEqual(row["issue"], "WEB-5")
        self.assertRefused(update(id="2", project_id="none"), "Unknown project_id")
        billing = self.data("project", "show", "Billing")["id"]
        self.assertRefused(commit(project_id=billing), "different projects")
        self.assertRefused(commit(repository="github.com/example/other"), "not linked to a project")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM issue_identities")
        derived = self.data("show", "WEB-5")["issue_id"]
        [row] = self.post(update(id="3", issue_key=None, issue_id=derived))
        self.assertEqual(row["issue"], "WEB-5")
        # A database from before project records has neither table.
        with closing(sqlite3.connect(self.path)) as db, db:
            for table in ("project_registry", "project_repositories", "issue_identities"):
                db.execute(f"DROP TABLE {table}")
        self.assertRefused(update(id="4", project_id=project), "Unknown project_id")
        self.assertRefused(commit(), "not linked to a project")
        [row] = self.post(update(id="5", issue_key=None, issue_id=derived))
        self.assertEqual(row["issue"], "WEB-5")

    def test_commits_count_once(self):
        # Two reporters with different ids describe the same commit.
        self.assertEqual(self.post(commit())[0]["result"], "recorded")
        [row] = self.post(
            commit(id="other", source="assistant", repository="git@github.com:Example/Portal.git")
        )
        self.assertEqual(row["result"], "already recorded")
        # Reports can arrive late and in any order. The replacement arrives before the new commit.
        replaced = commit(id="r", kind="commit_replaced", data=dict(commit=FIRST, replaced_by=SECOND))
        self.post(replaced)
        self.post(commit(SECOND, happened_at="2026-01-05T10:00:00Z"))
        self.post(commit(THIRD, happened_at="2026-01-04T10:00:00Z", data=dict(commit=THIRD)))
        listed = self.data("show", "WEB-5")["commits"]
        self.assertEqual([row["commit"] for row in listed], [SECOND, THIRD])
        self.assertIn("Commits   2 · latest bbbbbbb · Save drafts", self.command("show", "WEB-5"))
        self.assertEqual(self.data("show", "WEB-6")["commits"], [])
        timeline = self.command("timeline", "WEB-5")
        self.assertIn("Commit aaaaaaa on drafts · Save drafts", timeline)
        self.assertIn("Commit aaaaaaa replaced by bbbbbbb", timeline)
        self.assertIn("Commit ccccccc · Subject not recorded", timeline)
        store = Store(self.path)
        with closing(store.db):
            feature = store.read("WEB-5")
        change = seen.summarize(feature, 0, 0)
        self.assertEqual(change["counts"]["Commits"], 3)
        [item] = [item for item in change["highlights"] if item["kind"] == "record"]
        self.assertEqual((item["label"], item["text"]), ("Commit", "ccccccc · Subject not recorded"))
        items = web.view(self.path, "view=work&key=WEB-5", None, True)[2]["issue"]["events"]
        self.assertEqual({item["label"] for item in items if item["kind"] == "record"}, {"Commit"})

    def test_only_the_newest_commit_without_a_subject(self):
        self.post(commit(data=dict(commit=FIRST)))
        self.assertIn("latest aaaaaaa · Subject not recorded", self.command("show", "WEB-5"))

    def test_reports_never_finish_work(self):
        self.command("add", "WEB-5", "Build it")
        before = self.data("show", "WEB-5")
        self.post([commit(), update()])
        after = self.data("show", "WEB-5")
        for name in ("status", "done", "total", "delivery"):
            self.assertEqual(after[name], before[name])

    def test_update_topic_is_reserved(self):
        with self.assertRaisesRegex(Error, "Use dailies post"):
            self.command("record", "WEB-5", status_updates.TOPIC, "{}")

    def test_assistant_session_stays_on_its_issue(self):
        self.command("session", "WEB-5", "start", "s-1", "--user", "Sam")
        with patch.dict(os.environ, DAILIES_FEATURE="WEB-5", DAILIES_SESSION="s-1"):
            self.assertEqual(self.post(update())[0]["result"], "recorded")
            self.assertRefused(update(id="2", issue_key="WEB-6"), "active assistant session")
        # A process can outlive its session. Retries stay safe, but it cannot add anything new.
        for change in (("end", "s-1"), ("start", "s-2")):
            self.command("session", "WEB-5", *change, "--user", "Sam")
            with patch.dict(os.environ, DAILIES_FEATURE="WEB-5", DAILIES_SESSION="s-1"):
                self.assertRefused(update(id="3"), "active assistant session")
                self.assertEqual(self.post(update())[0]["result"], "already recorded")

    def test_missing_store_is_not_created(self):
        missing = self.root / "none.db"
        with patch.dict(os.environ, DAILIES_DB=str(missing)):
            self.assertEqual(self.post(update())[0]["result"], "refused")
        self.assertFalse(missing.exists())

    def test_two_writers(self):
        barrier = threading.Barrier(2)
        results = []

        def write():
            store = Store(self.path)
            with closing(store.db):
                barrier.wait()
                results.append(status_updates.apply(store, commit(), "Sam")["result"])

        threads = [threading.Thread(target=write) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["already recorded", "recorded"])
        self.assertEqual(len(self.data("show", "WEB-5")["commits"]), 1)

    def test_clock_behind_the_history(self):
        store = Store(self.path, clock=lambda: 1_800_000_000)
        with closing(store.db):
            status_updates.apply(store, update(), "Sam")
        behind = Store(self.path, clock=lambda: 1_790_000_000)
        with closing(behind.db):
            status_updates.apply(behind, commit(), "Sam")
            self.assertEqual(behind.read("WEB-5").events[-1]["at"], 1_800_000_000)

    def test_backup_and_restore_keep_receipts(self):
        self.post(commit())
        backup, restored = self.root / "backup.db", self.root / "restored.db"
        self.command("backup", str(backup))
        with patch.dict(os.environ, DAILIES_DB=str(restored)):
            self.command("restore", str(backup))
        with patch.dict(os.environ, DAILIES_DB=str(restored)):
            self.assertEqual(self.post(commit())[0]["result"], "already recorded")

    def test_shared_reports_leave_commits_out(self):
        self.post(commit())
        target = self.root / "status.html"
        self.command("publish", "WEB-5", "-o", str(target))
        self.assertNotIn(FIRST[:7], target.read_text())

    def test_published_examples(self):
        guide = Path(__file__).parents[1] / "docs" / "updates.md"
        examples = [json.loads(body) for body in re.findall(r"```json\n(.*?)```", guide.read_text(), re.S)]
        self.assertEqual({row["kind"] for row in examples}, set(status_updates.KINDS))
        self.command("link", "WEB-5", "https://example.atlassian.net/browse/WEB-5")
        for row in examples:
            self.assertEqual(self.post(row)[0]["result"], "recorded", row["kind"])

    def test_unlinked_project_has_no_unmatched_list(self):
        store = Store(self.path)
        with closing(store.db):
            linked = status_updates.linked_project(store.db, PORTAL)
            self.assertEqual(status_updates.unmatched(store.db, linked[0], 5)["unmatched_total"], 0)
            projects.unlink(store, "Portal", PORTAL)
            with self.assertRaisesRegex(Error, "not linked"):
                status_updates.apply(store, commit(issue_key=None), "Sam", hold="No match")
