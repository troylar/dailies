"""Handoff drafts must survive local restore and omit unselected information."""

import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, handoff, web
from dailies.storage import Store
from dailies.tracker import Error


class Shift(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "demo.db"
        self.enterContext(
            patch.dict(
                os.environ,
                DAILIES_DB=str(self.path),
                DAILIES_CONTINUITY="1",
                DAILIES_SESSION="",
                DAILIES_FEATURE="",
            )
        )
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.write("plan", title="Portal", project="Site")

    def write(self, action, **opts):
        self.store.write("A", action, "Codex", user="Sam", **opts)

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["shift", "A", *args])
        return out.getvalue()

    def pin(self):
        return handoff.preview(self.store, "A")["pin"]

    def step(self, op, user, prev=None, *args):
        flags = ["--receipt", prev["receipt"]] if prev else []
        return json.loads(self.command(op, "--user", user, "--json", *flags, *args))["current"]

    def request(self, mode="verify", previous=None):
        return self.step(
            "request",
            "Sam",
            previous,
            "--mode",
            mode,
            "--to",
            "Maya",
            "--message",
            "Check cart",
            "--pin",
            self.pin(),
        )

    def test_handoff_clocks(self):
        now = time.time() + 60
        with patch("time.time", return_value=now) as clock:
            first = self.request()
            self.assertEqual(self.alerts("Maya")[0]["action_seconds"], 0)
            clock.return_value -= 1
            self.assertIsNone(self.alerts("Maya")[0]["action_seconds"])
            self.assertIn("Action open unknown", self.command())
            clock.return_value = now + 3600
            seen = self.step("receive", "Maya", first)
            clock.return_value += 900
            status = json.loads(self.command("--json"))
            self.assertEqual(status, web.view(self.path, "view=handoff&key=A", None, False)[2]["shift"])
            self.assertEqual(status["elapsed_seconds"], 4500)
            self.assertEqual(status["action_seconds"], 900)
            self.assertEqual(status["next_actor"], "Maya")
            self.assertEqual(self.alerts("Maya")[0]["action_seconds"], 900)
            with patch.dict(os.environ, DAILIES_USER="Maya"), redirect_stdout(io.StringIO()) as out:
                cli.main(["inbox"])
            self.assertIn("Action open 15m", out.getvalue())
            clock.return_value += 900
            self.step("decline", "Maya", seen)
            clock.return_value += 86400
            closed = json.loads(self.command("--json"))
            self.assertEqual(closed["elapsed_seconds"], 5400)
            self.assertIsNone(closed["next_actor"])
            self.assertIsNone(closed["action_seconds"])
            self.assertNotIn("Action open", self.command())
            self.assertNotIn("elapsed_seconds", closed["current"])

    def alerts(self, viewer):
        with patch("time.time", return_value=time.time()):
            return self.read_alerts(viewer)

    def read_alerts(self, viewer):
        with patch.dict(os.environ, DAILIES_USER=viewer), redirect_stdout(io.StringIO()) as output:
            cli.main(["inbox", "--filter", "needs-you", "--json"])
            items = json.loads(output.getvalue())["items"]
            self.assertEqual(
                items, web.view(self.path, "view=inbox&filter=needs-you", None, False)[2]["items"]
            )
            return items

    def test_inbox_routes_current_action_only(self):
        from dailies import inbox

        first = self.request()
        (request,) = self.alerts("Maya")
        self.assertEqual(request["link"], "#view=work&issue=A&shift=1")
        self.assertIn("verification", request["subject"])
        self.assertEqual(request["author"], "Sam")
        self.assertIsNone(request["task"])
        for hidden in ("Check cart", first["pin"], first["receipt"]):
            self.assertNotIn(hidden, str(request))
        self.assertFalse(self.alerts("Sam"))
        self.assertFalse(self.alerts("maya"))
        read = dict(op="read", id=request["id"])
        inbox.update(self.store.db, "Maya", 10, read)
        self.assertTrue(self.alerts("Maya")[0]["read"])
        seen = self.step("receive", "Maya", first)
        self.assertFalse(self.alerts("Maya")[0]["read"])
        with self.assertRaisesRegex(Error, "no longer current"):
            inbox.update(self.store.db, "Maya", 11, read)
        question = self.step("clarify", "Maya", seen, "--message", "Which commit?")
        self.assertFalse(self.alerts("Maya"))
        self.assertIn("question", self.alerts("Sam")[0]["subject"])
        other = self.step(
            "reassign",
            "Sam",
            question,
            "--to",
            "Ren",
            "--pin",
            self.pin(),
            "--message",
            "Check the release",
        )
        self.assertFalse(self.alerts("Sam"))
        self.assertEqual(self.alerts("Ren")[0]["author"], "Sam")
        seen = self.step("receive", "Ren", other)
        accepted = self.step("accept", "Ren", seen, "--pin", self.pin())
        self.assertIn("Return", self.alerts("Ren")[0]["subject"])
        self.write("add", name="Release notes")
        back = self.step("return", "Ren", accepted, "--pin", self.pin(), "--message", "Review complete")
        self.assertFalse(self.alerts("Ren"))
        report = web.view(self.path, "view=handoff&key=A&shift=1", None, False)[2]
        self.assertEqual(report["pin"], back["return_pin"])
        self.assertEqual(report["shift_next"], "Sam")
        self.assertEqual(self.alerts("Sam")[0]["author"], "Ren")
        self.step("ack", "Sam", back, "--pin", self.pin())
        self.assertFalse(self.alerts("Sam"))
        self.assertFalse(self.alerts("Ren"))

    def test_snooze_does_not_receive_or_hide_an_unrelated_wait(self):
        from dailies import inbox

        self.write("add", name="Review")
        self.write("wait", id=1, on="Maya", detail="Read the docs")
        first = self.request()
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["inbox", "--user", "Maya", "--filter", "needs-you"])
        self.assertIn("dailies shift A", out.getvalue())
        items = self.alerts("Maya")
        self.assertEqual(len(items), 2)
        uid = next(item["id"] for item in items if item.get("shift"))
        inbox.update(self.store.db, "Maya", 10, dict(op="snooze", id=uid))
        self.assertEqual(inbox.query(self.store.db, "Maya", 11, "snoozed")["items"][0]["id"], uid)
        self.step("decline", "Maya", first)
        (wait,) = self.alerts("Maya")
        self.assertEqual(wait["task"], 1)
        self.assertIsNone(web.view(self.path, "view=handoff&key=A&shift=1", None, False)[2]["shift_next"])

    def test_transfer_alert_and_review_drift(self):
        first = self.request("transfer")
        self.store.db.execute("DROP INDEX IF EXISTS shift_events")
        self.assertIn("transfer", self.alerts("Maya")[0]["subject"])
        self.write("add", name="New work")
        report = web.view(self.path, "view=handoff&key=A&shift=1", None, False)[2]
        self.assertTrue(report["outdated"])
        self.assertEqual(report["pin"], first["pin"])
        self.step("cancel", "Sam", first)
        self.assertFalse(self.alerts("Maya"))
        self.assertFalse(web.view(self.path, "view=handoff&key=A&shift=1", None, False)[2]["outdated"])

    def test_verification(self):
        self.assertIn("No shift", self.command())
        first = self.request()
        self.assertNotIn("Check cart", str(self.store.event_batch(0, 10)))
        seen = self.step("receive", "Maya", first)
        self.assertIn(
            "accountable owner Sam",
            self.command("accept", "--user", "Maya", "--receipt", seen["receipt"], "--pin", first["pin"]),
        )
        status = json.loads(self.command("--json"))["current"]
        back = self.step("return", "Maya", status, "--message", "Checked", "--pin", self.pin())
        self.write("describe", description="Changed goals")
        report = handoff.preview(self.store, "A", back["pin"])
        self.assertIn("Description changed", str(handoff.comparison(report)))
        with self.assertRaises(Error):
            self.step("ack", "Sam", back, "--pin", self.pin())
        revised = self.step("return", "Maya", back, "--message", "Checked again", "--pin", self.pin())
        end = self.step("ack", "Sam", revised, "--pin", revised["pin"])
        self.assertEqual(end["owner"], "Sam")
        self.assertIn("Checked again", self.command())
        data = web.view(self.path, "view=handoff&key=A", None, False)[2]
        self.assertEqual(data["shift"]["current"], end)
        self.assertNotIn("Checked again", data["text"])

    def test_dependency_pin_encoding(self):
        edges = {"local:API": "Confirm response"}
        event = dict(dependency=True, payload=edges)
        doc = dict(events=4, milestone_revision=0)
        legacy = handoff.token("A", doc, edges)
        self.assertEqual(handoff.token("A", doc, handoff.plan_requirements([event])), legacy)
        pins = {legacy}
        for task in (1, 2):
            scoped = dict(event, dependency_tasks={"local:API": [task]})
            pins.add(handoff.token("A", doc, handoff.plan_requirements([scoped])))
        self.assertEqual(len(pins), 3)

    def test_task_selection_invalidates_shift(self):
        ref = "owner/repo#1"
        self.write("add", name="Sign in")
        self.write("add", name="Sign out")
        self.write("depends", add=ref, condition="Private requirement", tasks=[1])
        first = self.request()
        seen = self.step("receive", "Maya", first)
        self.write("depends", set_tasks=ref, tasks=[2])
        pin = first["pin"]
        report = web.view(self.path, "view=handoff&key=A&pin=" + pin, None, False)[2]
        self.assertIn("Dependencies changed", str(report["comparison"]))
        self.assertNotIn("Private requirement", str(report))
        seq = self.store.latest_sequence()
        for candidate in (pin, self.pin()):
            with self.assertRaises(Error):
                self.step("accept", "Maya", seen, "--pin", candidate)
        self.assertEqual(self.store.latest_sequence(), seq)
        cancelled = self.step("cancel", "Sam", seen)
        renewed = self.request(previous=cancelled)
        receipt = self.step("receive", "Maya", renewed)
        accepted = self.step("accept", "Maya", receipt, "--pin", renewed["pin"])
        back = self.step("return", "Maya", accepted, "--message", "Verified", "--pin", self.pin())
        self.write("depends", set_tasks=ref, whole_issue=True)
        for candidate in (back["pin"], self.pin()):
            with self.assertRaises(Error):
                self.step("ack", "Sam", back, "--pin", candidate)
        revised = self.step("return", "Maya", back, "--message", "Verified both", "--pin", self.pin())
        self.step("ack", "Sam", revised, "--pin", revised["pin"])

    def test_drift(self):
        first = self.request("transfer")
        seen = self.step("receive", "Maya", first)
        self.write("depends", add="owner/repo#1", condition="Check this")
        report = handoff.preview(self.store, "A", first["pin"])
        self.assertIn("Dependencies changed", str(handoff.comparison(report)))
        for pin in (first["pin"], self.pin()):
            with self.assertRaises(Error):
                self.step("accept", "Maya", seen, "--pin", pin)
        question = self.step("clarify", "Maya", seen, "--message", "Which build?")
        changed = self.step(
            "reassign", "Sam", question, "--to", "Ren", "--message", "Latest build", "--pin", self.pin()
        )
        with self.assertRaises(Error):
            self.step("receive", "Maya", changed)
        next_state = self.step("receive", "Ren", changed)
        accepted = self.step("accept", "Ren", next_state, "--pin", self.pin())
        self.assertEqual(accepted["owner"], "Ren")

    def test_competing(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing

        first = self.request("transfer")
        seen = self.step("receive", "Maya", first)

        def accept(_):
            store = Store(self.path)
            with closing(store.db):
                try:
                    store.write(
                        "A",
                        "shift",
                        "Test",
                        user="Maya",
                        operation="accept",
                        receipt=seen["receipt"],
                        pin=first["pin"],
                    )
                    return True
                except Error as exc:
                    self.assertIn("Shift changed", str(exc))
                    return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(accept, range(2))), 1)
