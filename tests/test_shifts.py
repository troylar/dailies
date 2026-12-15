"""Handoff drafts must survive local restore and omit unselected information."""

import io
import json
import os
import tempfile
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

    def request(self, mode="verify"):
        return self.step(
            "request",
            "Sam",
            None,
            "--mode",
            mode,
            "--to",
            "Maya",
            "--message",
            "Check cart",
            "--pin",
            self.pin(),
        )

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
