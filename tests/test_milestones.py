"""Cross-feature planning, review races, scope changes and the terminal view."""

import io
import json
import os
import shlex
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import yaml

from dailies import cli, milestone_view, policy
from dailies.dashboard import ESC, width
from dailies.demo import milestone_demo
from dailies.milestones import Project
from dailies.storage import Store, description
from dailies.tracker import Error

NOW = datetime(2026, 12, 11, 15).timestamp()


def goal(uid, tasks):
    return {"id": uid, "name": uid.title(), "goal": "Confirm " + uid, "tasks": tasks}


def plan():
    return {
        "version": 1,
        "project": "Portal",
        "milestones": [goal("profile", {"W": [2], "A": [1]}), goal("pilot", {})],
    }


class MilestoneTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "demo.db"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.project = Project(self.store, "Portal")
        for key in ("W", "A", "X"):
            self.write(key, "plan", title=key, project="Portal" if key != "X" else "Separate")
            self.write(key, "add", name="Profile", milestone="Form" if key == "W" else None)
        self.write("A", "add", name="Verify", test=True)

    def write(self, key, verb, **data):
        self.store.write(key, verb, "builder", user="Sam", now=NOW, **data)

    def run_action(self, operation="show", **kwargs):
        return self.project.run(operation, now=NOW, user="Riley", agent="planner", **kwargs)

    def test_inspection_preserves_backup(self):
        self.run_action("draft", document=plan())
        snapshot = self.path.with_name("backup.db")
        db = sqlite3.connect(snapshot)
        try:
            self.store.db.backup(db)
            db.execute("PRAGMA journal_mode=DELETE")
        finally:
            db.close()
        original = snapshot.read_bytes()
        for operation in ("diff", "export", "watch"):
            path = self.path.with_name(operation + ".db")

            def inspect(*extra, path=path, operation=operation):
                with patch.dict(os.environ, DAILIES_DB=str(path)), redirect_stdout(io.StringIO()):
                    return cli.main(["milestones", operation, "Portal", *extra])

            with self.subTest(operation=operation):
                path.write_bytes(original)
                self.assertIn(inspect(), (0, None))
                self.assertTrue(original == path.read_bytes())
                if operation != "watch":
                    with self.assertRaises(Error):
                        inspect("--draft", "v99")
                    self.assertTrue(original == path.read_bytes())
                path.unlink()
                with self.assertRaises(Error):
                    inspect()
                self.assertFalse(path.exists())
                path.write_bytes(original)
                with sqlite3.connect(path) as db:
                    db.execute("PRAGMA user_version=5")
                db.close()
                previous = path.read_bytes()
                with self.assertRaises(Error):
                    inspect()
                self.assertTrue(previous == path.read_bytes())

    def test_offline_roadmap(self):
        output = self.path.with_suffix(".html")
        doc = plan()
        doc["milestones"][0]["name"] = "Review <draft> & decisions"
        self.run_action("draft", document=doc)
        self.run_action("apply", draft="v1")
        self.write("A", "done", id=1)

        def export(*args):
            buf = io.StringIO()
            with patch.dict(os.environ, DAILIES_DB=str(self.path)), redirect_stdout(buf):
                cli.main(["milestones", "show", "Portal", "--html", str(output), *args])
            return buf.getvalue()

        for args in [(), ("--release", "gone"), ("--release", "profile", "--release", "gone")]:
            with self.assertRaises(Error):
                export(*args)
            self.assertFalse(output.exists())
        with patch("dailies.vault.selected", return_value=True), self.assertRaisesRegex(Error, "protected"):
            export("--release", "profile")
        receipt = json.loads(export("--release", "profile", "--release", "profile", "--json"))
        self.assertEqual(receipt["milestones"], 1)
        html = output.read_text()
        self.assertIn("50%", html)
        self.assertIn("Review &lt;draft&gt; &amp; decisions", html)
        self.assertIn(receipt["captured"], html)
        for text in ("Pilot", "Confirm profile", "Verify", "Sam", "<script", "http:", "https:"):
            self.assertNotIn(text, html)
        with self.assertRaises(FileExistsError):
            export("--release", "pilot")
        self.assertEqual(output.read_text(), html)
        output.unlink()
        self.assertIn("Output", export("--release", "pilot"))
        self.assertIn("No tasks", output.read_text())
        self.assertNotIn("<progress", output.read_text())

    def test_roadmap_change_during_render(self):
        from dailies import roadmap_report

        self.run_action("draft", document=plan())
        self.run_action("apply", draft="v1")
        out = self.path.with_suffix(".html")
        original = roadmap_report.render
        other = Store(self.path, existing=True)
        self.addCleanup(other.db.close)

        def drop(*args):
            body = original(*args)
            other.write("W", "drop", "builder", id=2, detail="Deferred", user="Riley", now=NOW + 1)
            return body

        with (
            patch.object(roadmap_report, "render", side_effect=drop),
            self.assertRaisesRegex(Error, "Selected work changed"),
        ):
            roadmap_report.export(self.project, ["profile"], str(out))
        self.assertFalse(out.exists())
        with self.assertRaisesRegex(Error, "missing or changed"):
            roadmap_report.export(self.project, ["profile"], str(out))
        self.assertFalse(out.exists())

    def test_roadmap_publication_interlocks(self):
        from dailies import roadmap_report, sharing

        self.run_action("draft", document=plan())
        self.run_action("apply", draft="v1")
        out = self.path.with_suffix(".html")
        with self.assertRaisesRegex(Error, "html"):
            roadmap_report.export(self.project, ["profile"], "a.md")
        original = roadmap_report.render

        def approve(*args):
            doc = self.run_action("export")
            doc["milestones"][0]["name"] = "New profile"
            self.run_action("draft", document=doc)
            self.run_action("apply", draft="v2")
            return original(*args)

        with (
            patch.object(roadmap_report, "render", side_effect=approve),
            self.assertRaisesRegex(Error, "Approved plan changed"),
        ):
            roadmap_report.export(self.project, ["profile"], str(out))

        def pause_and_resume(*args):
            with self.store.db:
                sharing.pause(self.store, "review", "Sam")
                self.store.db.execute("UPDATE sharing_pauses SET closed=1")
            return original(*args)

        with (
            patch.object(roadmap_report, "render", side_effect=pause_and_resume),
            self.assertRaisesRegex(Error, "settings changed"),
        ):
            roadmap_report.export(self.project, ["profile"], str(out))
        with self.store.db:
            sharing.pause(self.store, "review", "Sam")
        with self.assertRaisesRegex(Error, "paused"):
            roadmap_report.export(self.project, ["profile"], str(out))
        self.assertFalse(out.exists())

    def test_roadmap(self):
        from dailies import web
        from dailies.milestones import roadmap

        self.run_action("draft", document=plan())
        self.run_action("apply", draft="v1")
        self.write("A", "done", id=1)

        def run(*args):
            out = io.StringIO()
            with patch.dict(os.environ, DAILIES_DB=str(self.path)), redirect_stdout(out):
                cli.main(["milestones", "show", "Portal", "--release", "profile", *args])
            return out.getvalue()

        query = "view=portfolio&project=Portal&release=profile&release=profile"
        summary = web.view(self.path, query, None, True)[2]["overview"]["roadmap"]
        self.assertEqual(summary, json.loads(run("--json"))["roadmap"])
        self.assertEqual((summary["total"], summary["percent"]), (2, 50))
        self.assertIn("1 of 2 known tasks", run())
        self.assertIn("Delivery unknown · 2 without stages", run())
        self.write("A", "stages", names=["Deploy"])
        self.assertIn("0 of 2 issues delivered · 1 with stages left · 1 unknown (no stages)", run())
        with patch.dict(os.environ, DAILIES_DB=str(self.path)), redirect_stdout(io.StringIO()) as out:
            cli.main(["milestones", "show", "Portal", "--release", "pilot"])
        self.assertIn("No issues in current scope", out.getvalue())
        self.write("W", "wait", id=2, detail="Test inbox")
        self.assertIn("Profile [profile] · 1/2 · 1 blocked", run())
        self.assertIn("finished today · 0 active · 0 stale", run())
        self.assertIn("Review scope", run("--release", "retired"))
        self.assertIsNone(json.loads(run("--release", "retired", "--json"))["roadmap"]["percent"])
        report = self.run_action()
        self.assertIsNone(roadmap(report, ["pilot"])["percent"])
        report["milestones"][0]["scope_changes"] = [{"retired": 1}]
        self.assertIsNone(roadmap(report, ["profile"])["percent"])

    def test_release_delivery_on_repeated_reads(self):
        from dailies import web

        doc = plan()
        doc["milestones"][1]["tasks"] = {"A": [2]}
        self.run_action("draft", document=doc)
        self.run_action("apply", draft="v1")
        self.write("A", "done", id=1)
        self.write("A", "result", id=2, outcome="pass", detail="Verified")
        self.write("W", "done", id=2)
        query = "view=portfolio&project=Portal&release=pilot&release=profile&release=pilot"

        def check(delivered, pending):
            summary = web.view(self.path, query, None, True)[2]["overview"]["roadmap"]
            self.assertEqual((summary["total"], summary["percent"]), (3, 100))
            self.assertEqual(
                summary["delivery"],
                dict(issues=2, delivered=delivered, pending=pending, unplanned=2 - delivered - pending),
            )

        check(0, 0)
        self.write("A", "stages", names=["Deploy"])
        check(0, 1)
        self.write("A", "stage", name="Deploy", detail="Confirmed")
        check(1, 0)
        self.write("A", "stage", name="Deploy", reopen=True, detail="Retry")
        check(0, 1)

    def test_remaining_tasks_in_selected_releases(self):
        from dailies import web

        doc = plan()
        doc["milestones"][1]["tasks"] = {"A": [2]}
        self.write("A", "add", name="Outside")
        self.run_action("draft", document=doc)
        self.run_action("apply", draft="v1")
        self.write("W", "done", id=2)
        base = (
            "view=portfolio&project=Portal&release=pilot&release=profile&release=profile&releaseRemaining=1"
        )

        def run(*args):
            with patch.dict(os.environ, DAILIES_DB=str(self.path)), redirect_stdout(io.StringIO()) as out:
                cli.main(["milestones", "show", "Portal", "--remaining", *args])
            return out.getvalue()

        def check(page):
            args = ["--release", "pilot", "--release", "profile", "--page", str(page)]
            summary = json.loads(run(*args, "--json"))["roadmap"]
            url = base + f"&releasePage={page}"
            self.assertEqual(web.view(self.path, url, None, True)[2]["overview"]["roadmap"], summary)
            section = summary["remaining_page"]
            self.assertEqual(section["count"], summary["left"])
            self.assertIn(f"{summary['left']} left · Page", run(*args))
            self.assertNotIn("delivery_page", summary)
            return section

        items = check(1)["items"]
        self.assertEqual(
            [(i["milestone"], i["key"], i["task"]) for i in items], [("profile", "A", 1), ("pilot", "A", 2)]
        )
        self.assertIn("A #2", run("--release", "pilot"))
        self.assertNotIn("Outside", run("--release", "pilot"))
        with patch("dailies.milestones.RELEASE_PAGE_SIZE", 1):
            self.assertEqual(check(2)["items"], items[1:])
            self.write("A", "done", id=1)
            self.assertEqual(check(2)["page"], 1)
            self.write("A", "result", id=2, outcome="pass", detail="OK")
            self.assertEqual(check(1)["items"], [])
        for args in (
            [],
            ["--release", "pilot", "--delivery", "pending"],
            ["--release", "pilot", "--html", "a.html"],
        ):
            with self.assertRaises(Error):
                run(*args)
        for query in (
            base + "&releaseDelivery=pending",
            base + "&releasePage=0",
            base[:-1] + "9",
            "view=portfolio&project=Portal&releaseRemaining=1",
        ):
            with self.assertRaises(Error):
                web.view(self.path, query, None, False)

    def test_release_issue_pages_share_scope_and_clamp_after_delivery(self):
        from dailies import web

        doc = plan()
        self.write("A", "add", name="Outside")
        doc["milestones"][1]["tasks"] = {"A": [2]}
        self.run_action("draft", document=doc)
        self.run_action("apply", draft="v1")
        self.write("A", "done", id=1)
        self.write("A", "result", id=2, outcome="pass", detail="OK")
        self.write("A", "done", id=3)
        base = "view=portfolio&project=Portal&release=profile&release=pilot&release=profile"

        def run(*args):
            with patch.dict(os.environ, DAILIES_DB=str(self.path)), redirect_stdout(io.StringIO()) as out:
                cli.main(["milestones", "show", "Portal", *args])
            return out.getvalue()

        def check(bucket, page=1):
            args = ["--release", "profile", "--release", "pilot", "--delivery", bucket, "--page", str(page)]
            result = json.loads(run(*args, "--json"))["roadmap"]
            query = base + f"&releaseDelivery={bucket}&releasePage={page}"
            self.assertEqual(web.view(self.path, query, None, True)[2]["overview"]["roadmap"], result)
            self.assertIn(
                "selected tasks done" if result["delivery_page"]["items"] else "0 issues", run(*args)
            )
            return result["delivery_page"]

        rows = check("unknown")
        self.assertEqual(rows["count"], 2)
        self.assertIn(dict(key="A", title="A", done=2, total=2), rows["items"])
        self.assertEqual(check("pending")["items"], [])
        with patch("dailies.milestones.RELEASE_PAGE_SIZE", 1):
            self.assertNotEqual(check("unknown")["items"], check("unknown", 2)["items"])
            self.write("A", "stages", names=["ship"])
            self.assertEqual(check("unknown", 2)["page"], 1)
            self.assertEqual(check("pending")["items"][0]["key"], "A")
            self.write("A", "stage", name="ship")
            self.assertEqual(check("delivered")["items"][0]["key"], "A")
        for args in (
            ["--delivery", "pending"],
            ["--release", "pilot", "--page", "2"],
            ["--release", "pilot", "--delivery", "unknown", "--page", "0"],
            ["--release", "pilot", "--html", "file.html", "--delivery", "unknown"],
        ):
            with self.assertRaises(Error):
                run(*args)
        with self.assertRaisesRegex(Error, "Unknown delivery"):
            web.view(self.path, base + "&releaseDelivery=bad", None, False)

        for query in (base + "&releasePage=2", "view=portfolio&project=Portal&releaseDelivery=unknown"):
            with self.assertRaisesRegex(Error, "Choose"):
                web.view(self.path, query, None, False)

    def test_daily_release_activity(self):
        from dailies.milestones import roadmap

        doc = plan()
        doc["milestones"][1]["tasks"] = {"A": [2, 3]}
        self.write("A", "add", name="Third")
        self.write("A", "add", name="Unassigned")
        self.run_action("draft", document=doc)
        self.run_action("apply", draft="v1")
        self.write("A", "done", id=1)
        self.write("A", "done", id=4)
        self.write("A", "start", id=3)
        self.write("W", "wait", id=2, detail="Test inbox")
        self.write("A", "result", id=2, outcome="pass", detail="Verified")
        selected = ["pilot", "profile", "pilot"]

        def activity(report):
            group = roadmap(report, selected)
            return group["finished_today"], group["active"], group["blocked"]

        self.assertEqual(activity(self.run_action()), (2, 1, 1))
        tomorrow = self.project.run("show", now=NOW + 86400)
        self.assertEqual(activity(tomorrow), (0, 0, 1))
        self.assertEqual(roadmap(tomorrow, selected)["stale"], 1)
        self.write("A", "reopen", id=1)
        self.assertEqual(activity(self.run_action()), (1, 1, 1))

    def test_follow_issue_across_approved_milestones(self):
        def command(*args):
            output = io.StringIO()
            with patch.dict(os.environ, DAILIES_DB=str(self.path)), redirect_stdout(output):
                cli.main(list(args))
            return output.getvalue()

        doc = plan()
        doc["milestones"] = [goal("profile", {"A": [1], "W": [2]}), goal("pilot", {"A": [2]})]
        self.run_action("draft", document=doc)
        self.assertNotIn("milestones", json.loads(command("show", "A", "--json")))
        self.run_action("apply", draft="v1")
        self.write("A", "done", id=1)
        select = ("milestones", "show", "Portal", "--milestone")
        self.assertEqual(json.loads(command(*select, "unassigned", "--json"))["milestone"]["total"], 0)
        self.write("A", "add", name="New scope")
        before = self.store.read("A").events
        groups = json.loads(command("show", "A", "--json"))["milestones"]
        self.assertEqual(
            [(g["id"], g["done"], g["total"]) for g in groups],
            [("profile", 1, 1), ("pilot", 0, 1), (None, 0, 1)],
        )
        from dailies import web

        self.assertEqual(groups, web.view(self.path, "key=A", None, True)[2]["issue"]["milestones"])
        lines = command("show", "A").splitlines()
        links = [shlex.split(line)[1:] for line in lines if "dailies milestones show" in line]
        self.assertEqual(len(links), 3)
        text = command(*links[0])
        self.assertIn("W #2", text)
        self.assertIn("A #1", text)
        self.assertNotIn("A #2", text)
        self.assertIn("New scope", command(*links[2]))
        result = json.loads(command(*select, "profile", "--json"))
        self.assertEqual(set(result), {"project", "approved", "base", "at", "milestone"})
        self.assertEqual(result["milestone"]["total"], 2)
        with self.assertRaisesRegex(Error, "Unknown milestone"):
            command(*select, "missing")
        self.assertEqual(before, self.store.read("A").events)

    def test_whole_issue_draft_is_frozen_at_review(self):
        doc = plan()
        doc["milestones"][0]["tasks"] = {"A": "all"}
        self.run_action("draft", document=doc)
        self.assertEqual(doc["milestones"][0]["tasks"], {"A": "all"})
        self.assertEqual(self.run_action("export", draft="v1")["milestones"][0]["tasks"], {"A": [1, 2]})
        self.run_action("apply", draft="v1")
        self.write("A", "add", name="Follow up")
        self.assertEqual(self.run_action()["milestones"][0]["total"], 2)

    def apply(self):
        self.run_action("draft", document=plan())
        return self.run_action("apply", draft="v1")

    def test_proposal_never_edits_features_and_can_be_reviewed(self):
        self.assertEqual(self.run_action()["unassigned"]["total"], 3)
        before = self.store.latest_sequence()
        preview = self.run_action("draft", document=plan())
        self.assertEqual(preview["draft"], "v1")
        self.assertEqual(self.run_action()["milestones"], [])
        self.assertEqual(self.run_action("diff"), preview)
        applied = self.run_action("apply", draft="v1")
        self.assertEqual(applied["milestones"][0]["total"], 2)
        self.assertIsNone(applied["milestones"][1]["percent"])
        self.assertEqual(applied["unassigned"]["total"], 1)
        self.assertEqual(self.store.latest_sequence(), before)
        row = self.run_action("history")["history"][0]
        self.assertEqual((row["approver"], row["agent"], row["approved"]), ("Riley", "planner", NOW))
        with self.assertRaisesRegex(Error, "already applied"):
            self.run_action("apply", draft="v1")
        self.assertEqual(self.run_action("export", draft="v1")["milestones"], plan()["milestones"])

    def test_rename_and_move_once(self):
        self.apply()
        self.write("W", "done", id=2)
        doc = self.run_action("export")
        profile, pilot = doc["milestones"]
        profile["name"] = "Release candidate"
        pilot["tasks"]["W"] = profile["tasks"].pop("W")
        delta = self.run_action("draft", document=doc)["changes"]
        self.assertEqual(delta["edited"][0]["before"]["name"], "Profile")
        self.assertEqual(delta["moves"], [{"feature": "W", "task": 2, "from": "profile", "to": "pilot"}])
        current = self.run_action("apply", draft="v2")
        self.assertEqual([g["percent"] for g in current["milestones"]], [0, 100])
        self.assertEqual(current["totals"]["done"], 1)
        self.assertEqual(current["totals"]["total"], 3)
        with self.assertRaisesRegex(Error, "stale base"):
            self.run_action("draft", document=doc)

    def test_bad_references_never_mutate_the_plan(self):
        for mapping in (
            {"A": [True]},
            {"A": [1, 1]},
            {"W": [1]},
            {"A": [99]},
            {"X": [1]},
            {"A": []},
            {"A": [0]},
        ):
            doc = plan()
            doc["milestones"][0]["tasks"] = mapping
            with self.subTest(mapping=mapping), self.assertRaises(Error):
                self.run_action("draft", document=doc)
        for bad in (
            goal("profile", {}),
            goal("unassigned", {}),
            goal("again", {"A": [1]}),
            goal("no spaces", {}),
        ):
            doc = plan()
            doc["milestones"].append(bad)
            with self.assertRaises(Error):
                self.run_action("draft", document=doc)
        self.assertFalse(self.run_action("history")["history"])

    def test_check_ins_keep_review_but_refresh_live_work(self):
        self.run_action("draft", document=plan())
        self.run_action("apply", draft="v1")
        proposal = self.run_action("export")
        self.write("W", "note", detail="No change", check_in=True)
        self.run_action("draft", document=proposal)
        self.write("X", "done", id=1)
        self.write("A", "note", detail="Routine task", id=2, check_in=True)
        self.write("W", "note", detail="**Still on track**", check_in=True, markdown=True)
        with self.assertRaisesRegex(Error, "Selected work changed"):
            self.project.verify_capture("v1", {"W"})
        self.assertFalse(self.run_action("diff", draft="v2")["stale_draft"])
        self.assertEqual(self.run_action("export"), proposal)
        self.assertEqual(self.store.read("W").events[-1]["detail"], "**Still on track**")
        self.assertEqual(
            self.project.scope.revision,
            self.store.db.execute("SELECT max(revision) FROM summaries WHERE project='Portal'").fetchone()[
                0
            ],
        )
        fresh = Project(self.store, "Portal")
        self.assertEqual(fresh.run("export"), proposal)
        self.assertEqual(fresh.run("apply", draft="v2", user="Riley")["approved"], "v2")

    def test_check_ins_cannot_hide_intervening_changes(self):
        for action, data in (
            ("note", dict(detail="New context")),
            ("describe", dict(description="Scope changed")),
            ("done", dict(id=2)),
        ):
            with self.subTest(action=action):
                draft = self.run_action("draft", document=plan())["draft"]
                self.write("W", action, **data)
                self.write("W", "note", detail="Routine", check_in=True)
                self.write("A", "note", detail="Routine", check_in=True)
                self.assertTrue(self.run_action("diff", draft=draft)["stale_draft"])
                with self.assertRaisesRegex(Error, "Stale"):
                    Project(self.store, "Portal").run("apply", draft=draft)

    def test_legacy_description_check_in_makes_draft_stale(self):
        for label, detail, key in (
            ("legacy description", "Issue context · Scope changed", "W"),
            ("issue check-in", "Still on track", "W"),
            ("task check-in", "Issue context · Task detail", "A"),
        ):
            with self.subTest(label):
                draft = self.run_action("draft", document=plan())["draft"]
                data = dict(detail=detail, check_in=True)
                if key == "A":
                    data["id"] = 2
                self.write(key, "note", **data)
                self.write("W", "note", detail="Routine", check_in=True)
                changed = label == "legacy description"
                if changed:
                    self.assertEqual(description(self.store.read("W")), "Scope changed")
                for reader in (self.project, Project(self.store, "Portal")):
                    self.assertEqual(reader.run("diff", now=NOW, draft=draft)["stale_draft"], changed)
                if changed:
                    for reader in (self.project, Project(self.store, "Portal")):
                        with self.assertRaisesRegex(Error, "Stale"):
                            reader.run("apply", now=NOW, user="Riley", draft=draft)

    def test_stale_or_superseded_proposal(self):
        self.run_action("draft", document=plan())
        other = Store(self.path)
        self.addCleanup(other.db.close)
        other.write("W", "note", "Sam", now=NOW, detail="New context")
        self.assertTrue(self.run_action("diff")["stale_draft"])
        with self.assertRaisesRegex(Error, "Stale"):
            self.run_action("apply", draft="v1")
        for _ in range(2):
            self.run_action("draft", document=plan())
        with self.assertRaisesRegex(Error, "superseded"):
            self.run_action("apply", draft="v2")
        self.write("X", "done", id=1)
        self.assertEqual(self.run_action("apply", draft="v3")["approved"], "v3")

    def test_split_dropped_reopened_and_unassigned(self):
        self.apply()
        self.write("W", "add", parent=2, name="New child")
        self.write("A", "drop", id=1, detail="Deferred")
        # The new child takes the place of its parent. Only the dropped task needs a review.
        self.assertEqual([ref["feature"] for ref in self.run_action()["retired"]], ["A"])
        self.assertEqual(self.run_action()["unassigned"]["total"], 1)
        self.assertEqual(self.run_action("export")["milestones"][0]["tasks"], {"W": [3]})
        self.write("A", "reopen", id=1)
        self.assertEqual(self.run_action()["milestones"][0]["total"], 2)
        self.assertEqual(self.run_action()["totals"]["total"], 3)

    def test_parts_of_a_split_task_count_until_the_next_approval(self):
        self.apply()
        self.write("A", "done", id=1)
        self.assertEqual(self.run_action()["milestones"][0]["percent"], 50)
        self.write("W", "add", parent=2, name="Test")
        self.write("W", "add", parent=3, name="Unit")
        self.write("W", "add", parent=2, name="Integration")
        report = self.run_action()
        group = report["milestones"][0]
        self.assertEqual((group["done"], group["total"], group["percent"]), (1, 3, 33))
        self.assertEqual((group["added"], group["scope_changes"], report["retired"]), (2, [], []))
        self.assertEqual(report["totals"]["total"], 4)
        self.assertEqual(report["unassigned"]["total"], 1)
        for width_chars in (50, 114):
            lines, _ = milestone_view.screen(report, width_chars, 20)
            text = ESC.sub("", "\n".join(lines))
            self.assertIn("2 tasks added since approval", text)
            self.assertNotIn("Scope changed", text)
            self.assertNotIn("Tasks done", text)
            self.assertNotIn("100%", text)
        output = io.StringIO()
        with redirect_stdout(output):
            milestone_view.snapshot(report)
        self.assertIn("2 tasks added since approval", output.getvalue())
        # The next plan starts from what counts today, so approving it changes no percentage.
        doc = self.run_action("export")
        self.assertEqual(doc["milestones"][0]["tasks"], {"W": [4, 5], "A": [1]})
        self.run_action("draft", document=doc)
        applied = self.run_action("apply", draft="v2")["milestones"][0]
        self.assertEqual((applied["percent"], applied["added"]), (33, 0))
        # Finished parts that were dropped again leave nothing to count, so that needs a review.
        self.write("W", "add", parent=4, name="Part")
        self.write("W", "drop", id=6, detail="Not needed")
        self.assertIsNone(self.run_action()["milestones"][0]["percent"])

    def test_retired_task_can_be_removed_with_approval(self):
        self.apply()
        self.write("A", "done", id=1)
        self.write("W", "drop", id=2, detail="Removed")
        self.assertEqual(self.run_action()["retired"][0]["reason"], "dropped")
        self.assertIsNone(self.run_action()["milestones"][0]["percent"])
        self.run_action("draft", document=self.run_action("export"))
        self.assertEqual(self.run_action("apply", draft="v2")["milestones"][0]["percent"], 100)

    def test_export_rejects_foreign_and_divergent_task_ids(self):
        other = Store(":memory:")
        self.addCleanup(other.db.close)
        other.write("W", "plan", "Sam", title="Work", project="Portal")
        other.write("W", "add", "Sam", milestone="Form", name="Unrelated")
        other.write("A", "plan", "Sam", title="API", project="Portal")
        other.write("A", "add", "Sam", name="Request")
        # The fixture's last event is in Portal, after two events in Separate.
        other.write("X", "plan", "Sam", title="Elsewhere", project="Separate")
        other.write("X", "add", "Sam", name="Other")
        other.write("A", "add", "Sam", name="Test")
        original = self.run_action("export")
        original["milestones"] = plan()["milestones"]
        destination = Project(other, "Portal")
        self.assertEqual(destination.run()["base"].split("/")[:2], original["base"].split("/")[:2])
        with self.assertRaisesRegex(Error, "different database"):
            destination.run("draft", document=original)
        with self.assertRaisesRegex(Error, "stale base"):
            destination.run("draft", document=dict(original, source=destination.source))
        self.assertEqual(destination.run("history")["history"], [])
        self.run_action("draft", document=original)
        self.assertEqual(self.run_action("export", draft="v1"), original)

    def test_cloned_database_with_divergent_tasks(self):
        clone = Store(":memory:")
        self.addCleanup(clone.db.close)
        self.store.db.backup(clone.db)
        self.write("A", "add", name="Send invitation")
        clone.write("A", "add", "Sam", name="Rewrite billing", now=NOW)
        doc = self.run_action("export")
        doc["milestones"] = [goal("pilot", {"A": [3]})]
        with self.assertRaisesRegex(Error, "stale base"):
            Project(clone, "Portal").run("draft", document=doc)

    def test_wait_pause_active_and_clock_only_expiry(self):
        self.apply()
        self.write("W", "wait", id=2, detail="Test inbox")
        self.write("A", "start", id=1)
        report = self.run_action()
        self.assertEqual(report["milestones"][0]["blocked"], 1)
        self.assertEqual(report["totals"]["active"], 1)
        self.assertEqual(self.project.run(now=NOW + 5500)["totals"]["stale"], 1)
        self.write("A", "suspend")
        self.assertEqual(self.run_action()["totals"]["active"], 0)
        self.write("A", "resume")
        self.assertEqual(self.run_action()["totals"]["active"], 1)
        self.write("A", "done", id=1)
        self.assertEqual(self.run_action()["milestones"][0]["finished_today"], 1)
        tomorrow = self.project.run(now=NOW + 86400)
        self.assertEqual(tomorrow["today"]["opening"], 2)
        self.assertEqual(tomorrow["milestones"][0]["finished_today"], 0)

    def test_upgrade_from_v3_preserves_existing_data(self):
        before = self.store.event_batch(0, 20)
        self.store.db.close()
        with sqlite3.connect(self.path) as db:
            db.execute("DROP TABLE milestone_plans")
            db.execute("PRAGMA user_version=3")
        db.close()
        reopened = Store(self.path)
        self.addCleanup(reopened.db.close)
        self.assertEqual(reopened.event_batch(0, 20), before)
        self.assertEqual(Project(reopened, "Portal").run()["totals"]["total"], 3)

    def test_cli_yaml_roundtrip(self):
        def command(*args):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(cli.main(["milestones", *args]), 0)
            return output.getvalue()

        with patch.dict(os.environ, DAILIES_DB=str(self.path)):
            path = self.path.with_suffix(".yaml")
            doc = yaml.safe_load(command("export", "Portal"))
            doc["milestones"] = plan()["milestones"]
            path.write_text(yaml.safe_dump(doc))
            draft = json.loads(command("draft", "Portal", "--from", str(path), "--json"))
            self.assertIn("unassigned → profile", command("diff", "Portal"))
            command("apply", "Portal", "--draft", draft["draft"])
            self.assertEqual(json.loads(command("show", "Portal", "--json"))["approved"], "v1")
            self.assertIn("approved by", command("history", "Portal"))
            path.write_text("version: 1\nversion: 2")
            with self.assertRaises(policy.ConfigError):
                command("draft", "Portal", "--from", str(path))

    def test_demo_and_screen(self):
        stage = Store(":memory:", clock=lambda: NOW)
        self.addCleanup(stage.db.close)
        name = milestone_demo(stage)
        data = Project(stage, name).run()
        self.assertEqual(data["totals"]["percent"], 60)
        self.assertEqual(data["today"]["opening"], 9)
        self.assertEqual(data["today"]["added"], 1)
        self.assertEqual([g["percent"] for g in data["milestones"]], [100, 60, 0])
        for w, h in [(114, 21), (80, 24), (40, 10), (12, 3)]:
            lines, _ = milestone_view.screen(data, w, h, index=1)
            self.assertEqual(len(lines), h)
            self.assertTrue(all(width(line) == w for line in lines))
            if w == 114:
                text = ESC.sub("", "\n".join(lines))
                self.assertIn("Profile ready", text)
                self.assertIn("Waiting for a test inbox", text)

    def test_real_watch_tracks_another_process_and_tab(self):
        import pty
        import select
        import subprocess
        import sys
        import time

        self.apply()
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        env = {**os.environ, "DAILIES_DB": str(self.path), "NO_COLOR": "1", "COLUMNS": "115", "LINES": "24"}
        proc = subprocess.Popen(
            [sys.executable, "-B", "-m", "dailies", "milestones", "watch", "Portal"],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=env,
        )
        os.close(slave)

        def expect(text):
            end = time.monotonic() + 5
            seen = b""
            while text not in seen and time.monotonic() < end:
                if select.select([master], [], [], 0.2)[0]:
                    seen += os.read(master, 65536)
            self.assertIn(text, seen)

        try:
            expect(b"Confirm profile")
            self.write("A", "done", id=1)
            expect(b"1/3 done")
            os.write(master, b"\t")
            expect(b"Confirm pilot")
            os.write(master, b"q")
            expect(b"\033[?1049l")
            self.assertEqual(proc.wait(timeout=4), 0)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=4)
