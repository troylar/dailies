"""A person can approve a milestone plan while assistants keep working. Expected results come from issue 614."""

import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import closing, redirect_stdout
from datetime import datetime
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from dailies import cli, milestones, web
from dailies.milestones import Project
from dailies.storage import Store
from dailies.tracker import Error

START = datetime(2026, 1, 12, 9).timestamp()


def goal(uid, tasks):
    return dict(id=uid, name=uid.title(), goal="Works", tasks=tasks)


class DraftReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "work.db"
        self.now = START
        self.enterContext(
            patch.dict(os.environ, HOME=temp.name, DAILIES_DB=str(self.path), DAILIES_USER="Riley")
        )
        self.enterContext(patch("time.time", side_effect=lambda: self.now))
        for key in ("A", "B", "C"):
            self.write(key, "plan", title=f"Title {key}", project="Portal")
            for number in (1, 2):
                self.write(key, "add", name=f"Task {number}")

    def write(self, key, action, path=None, **data):
        self.now += 60
        store = Store(path or self.path)
        with closing(store.db):
            if action == "correct":
                data["expected_events"] = len(store.read(key).events)
            store.write(key, action, "Codex", user="Sam", **data)

    def run_plan(self, operation, path=None, **options):
        """Use a fresh reader each time, as separate commands do."""
        self.now += 60
        store = Store(path or self.path)
        with closing(store.db):
            return Project(store, "Portal").run(operation, user=options.pop("user", "Riley"), **options)

    def draft(self, document=None, **goals):
        document = document or self.run_plan("export")
        if goals:
            document["milestones"] = [goal(uid, tasks) for uid, tasks in goals.items()]
        return self.run_plan("draft", document=document)["draft"]

    def cli(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            self.assertFalse(cli.main(["milestones", *args]))
        return output.getvalue()

    def test_notes_and_progress_do_not_block_approval(self):
        draft = self.draft(login={"A": [1, 2]})
        self.write("A", "note", detail="Found the cause")
        self.write("A", "done", id=1)
        self.write("B", "roadmap", due="2026-02-01")
        review = self.run_plan("diff", draft=draft)
        self.assertEqual((review["stale_draft"], review["stale_reason"]), (False, None))
        self.assertEqual((review["changed_since_draft"], review["added_since_draft"]), ([], []))
        self.assertEqual(review["milestones"][0]["done"], 1)
        self.assertIn("Proposed v1", self.cli("diff", "Portal"))
        self.assertIn("Applied v1", self.cli("apply", "Portal", "--draft", "v1"))
        self.assertEqual(self.run_plan("show")["milestones"][0]["percent"], 50)

    def test_new_tasks_are_listed_and_count_after_approval(self):
        draft = self.draft(login={"A": [1, 2], "B": [1]}, pilot={"B": [2]})
        self.write("A", "add", name="Third")
        self.write("B", "add", name="Unclear")
        self.write("C", "add", name="Elsewhere")
        review = self.run_plan("diff", draft=draft)
        added = [
            dict(feature="A", task=3, name="Third", milestone="login"),
            dict(feature="B", task=3, name="Unclear", milestone=None),
        ]
        self.assertEqual((review["stale_draft"], review["added_since_draft"]), (False, added))
        text = self.cli("diff", "Portal")
        self.assertIn("2 tasks added since this draft was written. You can still approve it", text)
        self.assertIn("A #3 Third · counts in Login", text)
        self.assertIn("B #3 Unclear · stays unassigned", text)
        self.assertNotIn("C #3 Elsewhere ·", text)
        self.assertNotIn("since approval", text)
        applied = self.run_plan("apply", draft=draft)
        self.assertEqual(applied["added_since_draft"], added)
        shown = self.run_plan("show")
        # The review shows the same totals that approval gives.
        for report in (review, applied, shown):
            self.assertEqual([(g["total"], g["added"]) for g in report["milestones"]], [(4, 1), (1, 0)])
            self.assertEqual(report["unclear"], 1)
        # The record is still the plan that the person read, and the issue's own page agrees.
        self.assertEqual(
            self.run_plan("export", draft=draft)["milestones"][0]["tasks"], {"A": [1, 2], "B": [1]}
        )
        with redirect_stdout(io.StringIO()) as output:
            cli.main(["show", "A", "--json"])
        issue = json.loads(output.getvalue())["milestones"]
        self.assertEqual([(g["id"], g["total"]) for g in issue], [("login", 3)])
        page = web.view(self.path, "view=work&key=A", None, False)[2]["issue"]["milestones"]
        self.assertEqual(page, issue)

    def test_a_long_list_of_new_tasks_is_cut_short(self):
        self.draft(login={"A": [1, 2]})
        self.write("A", "add", name="Third")
        self.assertIn("1 task added since this draft was written", self.cli("diff", "Portal"))
        for number in range(4, 14):
            self.write("A", "add", name=f"Task {number}")
        text = self.cli("diff", "Portal")
        self.assertIn("11 tasks added", text)
        self.assertIn("and 1 more. Use --json", text)
        self.assertIn("A #12 Task 12 · counts", text)
        self.assertNotIn("A #13 Task 13 · counts", text)
        self.assertEqual(len(json.loads(self.cli("diff", "Portal", "--json"))["added_since_draft"]), 11)

    def test_a_changed_task_blocks_approval_and_is_named(self):
        for action, data, label, fixed in (
            ("drop", dict(id=2, detail="Not needed"), "A #2 was dropped", [1]),
            ("add", dict(parent=1, name="Part"), "A #1 was split into #3", [3]),
        ):
            with self.subTest(action=action):
                draft = self.draft(login={"A": [1, 2] if action == "drop" else [1], "B": [1, 2]})
                self.write("A", action, **data)
                review = self.run_plan("diff", draft=draft)
                self.assertTrue(review["stale_draft"])
                (changed,) = review["changed_since_draft"]
                self.assertEqual((changed["feature"], changed["task"]), ("A", data.get("id", 1)))
                text = self.cli("diff", "Portal")
                self.assertIn(f"STALE draft {draft}", text)
                self.assertIn(f"{label}. Run dailies milestones export Portal --draft {draft}", text)
                self.assertNotIn("You can still approve it", text)
                with self.assertRaisesRegex(Error, label):
                    self.run_plan("apply", draft=draft)
                # Correct only that task. The rest of the draft is used again.
                revision = self.run_plan("export", draft=draft)
                revision["milestones"][0]["tasks"]["A"] = fixed
                again = self.run_plan("draft", document=revision)["draft"]
                self.assertEqual(self.run_plan("apply", draft=again)["approved"], again)

    def test_a_dropped_task_that_returns_does_not_block(self):
        draft = self.draft(login={"A": [1, 2]})
        self.write("A", "drop", id=2, detail="Not needed")
        self.write("A", "reopen", id=2)
        self.assertEqual(self.run_plan("apply", draft=draft)["approved"], draft)

    def test_a_renamed_task_needs_another_look(self):
        self.write("A", "correct", id=1, title="First name", reason="Typo")
        document = self.run_plan("export")
        self.write("A", "correct", id=1, title="Sign in", reason="Before the draft was saved")
        draft = self.draft(document, login={"A": [1, 2]})
        self.write("A", "correct", id=None, title="New issue title", reason="Clearer")
        self.write("B", "correct", id=1, title="Not in the plan", reason="Clearer")
        self.assertFalse(self.run_plan("diff", draft=draft)["stale_draft"])
        self.write("A", "correct", id=1, title="Delete accounts", reason="Changed")
        self.assertEqual(
            self.run_plan("diff", draft=draft)["changed_since_draft"],
            [dict(feature="A", task=1, reason="renamed", successors=[], previous="Sign in")],
        )
        with self.assertRaisesRegex(Error, "A #1 was renamed, previously Sign in"):
            self.run_plan("apply", draft=draft)
        self.write("A", "correct", id=1, title="Sign in", reason="Back")
        self.assertEqual(self.run_plan("apply", draft=draft)["approved"], draft)

    def test_many_changed_tasks_are_summarized(self):
        for number in range(3, 9):
            self.write("A", "add", name=f"Task {number}")
        draft = self.draft(login={"A": "all"})
        for number in range(1, 8):
            self.write("A", "drop", id=number, detail="Not needed")
        with self.assertRaisesRegex(Error, "A #5 was dropped; and 2 more. Run"):
            self.run_plan("apply", draft=draft)
        self.assertEqual(len(self.run_plan("diff", draft=draft)["changed_since_draft"]), 7)

    def test_another_approved_plan_is_named(self):
        document = self.run_plan("export")
        self.draft(document, login={"A": [1]})
        self.draft(document, login={"A": [2]})
        self.run_plan("apply", draft="v2", user="Dana")
        for action in (
            lambda: self.run_plan("apply", draft="v1"),
            lambda: self.draft(document, login={"A": [1]}),
        ):
            with self.assertRaisesRegex(Error, r"v2 was approved by Dana on 2026-01-12 \d\d:\d\d"):
                action()

    def test_two_people_approve_at_once(self):
        draft = self.draft(login={"A": [1, 2]})
        barrier, results = threading.Barrier(2), []

        def approve(user):
            store = Store(self.path)
            with closing(store.db):
                barrier.wait()
                try:
                    results.append(
                        Project(store, "Portal").run("apply", draft=draft, user=user)["approved"]
                    )
                except Error as error:
                    results.append(str(error))

        people = [threading.Thread(target=approve, args=(name,)) for name in ("Riley", "Dana")]
        for person in people:
            person.start()
        for person in people:
            person.join()
        winner = self.run_plan("history")["history"][0]["approver"]
        refused = f"v1 was already applied by {winner} on {milestones.when(self.now - 60)}."
        self.assertCountEqual(results, [draft, refused])

    def test_two_busy_writers_never_block_a_review(self):
        stop, errors = threading.Event(), []
        written = dict.fromkeys("AB", 0)

        def work(key):
            store = Store(self.path)
            with closing(store.db):
                try:
                    number = 0
                    while not stop.is_set():
                        number += 1
                        store.write(key, "note", "Codex", user="Sam", detail=f"Step {number}")
                        store.write(key, "add", "Codex", user="Sam", name=f"Extra {number}")
                        written[key] = number
                        # SQLite does not queue writers. Leave a gap, as real assistants do.
                        stop.wait(0.02)
                except Error as error:
                    errors.append(error)

        writers = [threading.Thread(target=work, args=(key,)) for key in ("A", "B")]
        for writer in writers:
            writer.start()
        try:
            for round_number in range(1, 6):
                document = self.run_plan("export")
                document["milestones"] = [goal("login", {"A": [1, 2], "B": [1]}), goal("pilot", {"B": [2]})]
                draft = self.run_plan("draft", document=document)["draft"]
                before, deadline = dict(written), monotonic() + 30
                while any(written[key] < before[key] + 2 for key in written) and monotonic() < deadline:
                    stop.wait(0.01)
                review = self.run_plan("diff", draft=draft)
                self.assertFalse(review["stale_draft"])
                # Both writers added work after this draft was saved.
                self.assertEqual({row["feature"] for row in review["added_since_draft"]}, {"A", "B"})
                self.assertEqual(self.run_plan("apply", draft=draft)["approved"], f"v{round_number}")
        finally:
            stop.set()
            for writer in writers:
                writer.join()
        self.assertEqual(errors, [])
        # What the person approved is exactly what the draft said.
        self.assertEqual(self.run_plan("export", draft="v5")["milestones"], document["milestones"])

    def test_work_after_an_export_does_not_waste_the_edit(self):
        document = self.run_plan("export")
        document["milestones"] = [goal("login", {"A": [1, 2]})]
        self.write("A", "add", name="Third")
        self.write("D", "plan", title="A new issue", project="Portal")
        compared = self.run_plan("compare", document=document)
        self.assertEqual(compared["proposed"]["total"], 3)
        draft = self.draft(document)
        self.assertEqual([t["task"] for t in self.run_plan("diff")["added_since_draft"]], [3])
        self.run_plan("apply", draft=draft)
        self.assertEqual(self.run_plan("show")["milestones"][0]["total"], 3)
        # Nothing moves when the same plan is compared again after another task arrives.
        document = self.run_plan("export")
        self.write("A", "add", name="Fourth")
        compared = self.run_plan("compare", document=document)
        self.assertEqual((compared["entered"]["total"], compared["exited"]["total"]), (0, 0))

    def test_another_copy_is_refused(self):
        draft = self.draft(login={"A": [1, 2]})
        copy = self.path.with_name("copy.db")
        store, other = Store(self.path), Store(copy)
        with closing(store.db), closing(other.db):
            store.db.backup(other.db)
        self.write("A", "add", name="Here")
        self.write("A", "add", path=copy, name="There")
        document = self.run_plan("export")
        self.write("A", "note", path=copy, detail="More work there")
        with self.assertRaisesRegex(Error, "stale base. It does not match this project's history"):
            self.run_plan("draft", path=copy, document=document)
        # Both copies still contain the point where the first draft was written.
        self.assertEqual(self.run_plan("apply", path=copy, draft=draft)["approved"], draft)

    def test_a_base_from_an_old_release(self):
        draft = self.draft(login={"A": [1, 2]})
        self.run_plan("apply", draft=draft)
        store = Store(self.path)
        with closing(store.db), store.db:
            store.db.execute("UPDATE milestone_plans SET base='v0/3'")
        # Approved plans still open. An open draft gives the next step.
        self.write("A", "add", name="Third")
        self.assertEqual(self.run_plan("show")["milestones"][0]["added"], 1)
        store = Store(self.path)
        with closing(store.db), store.db:
            store.db.execute("UPDATE milestone_plans SET approved=NULL,approver=NULL")
        with self.assertRaisesRegex(Error, "Stale draft. It does not match .* Export, review and draft"):
            self.run_plan("apply", draft=draft)
        self.assertEqual(self.run_plan("diff", draft=draft)["added_since_draft"][0]["task"], 3)


if __name__ == "__main__":
    unittest.main()
