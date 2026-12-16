"""Signed local issue workflows, separate from native delivery and board views."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, policy, rollouts, web, workflow
from dailies.storage import Store
from dailies.tracker import Error

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "schemes.yaml"


class IssueWorkflow(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "db"
        self.enterContext(patch.dict(os.environ, HOME=str(root), DAILIES_DB=str(self.path)))
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.store.write("A", "plan", "Dev", project="Checkout", title="Checkout")
        self.keys = [root / name for name in ("owner", "developer", "other")]
        owner, dev, _ = [rollouts.generate(p)["public_key"] for p in self.keys]
        self.access = dict(
            authority=owner,
            members={
                owner: dict(roles=[], checks=["scope-reviewed", "tests", "delivery-receipt"]),
                dev: dict(roles=["developer", "release"], checks=[]),
            },
        )
        self.grants = root / "grants"
        self.grants.write_text(json.dumps(self.access))
        self.updated = root / "next"
        self.bind = [
            "--bind",
            EXAMPLE,
            "--grants",
            self.grants,
            "--initial",
            "ready",
            "--repo",
            "studio/docs",
        ]

    def output(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(map(str, args)))
        return out.getvalue()

    def view(self):
        return json.loads(self.output("workflow", "A", "--json"))

    def act(self, *args, key=0, expected=None):
        if expected is None:
            expected = self.view()["expected"]
        return self.output("workflow", "A", *args, "--signing-key", self.keys[key], "--expected", expected)

    def approve(self, to="build", check="scope-reviewed", key=0):
        self.act("--approve", to, check, "--reference", "run-73", key=key)

    def test_delivery(self):
        self.assertIn("No workflow", self.output("workflow", "A"))
        self.store.write("A", "stages", "Dev", names=["release"])
        self.store.write("A", "add", "Dev", name="Build")
        self.store.write("A", "done", "Dev", id=1)
        self.act(*self.bind)
        self.assertEqual(self.view()["scheme"], "standard")
        self.approve()
        self.act("--move", "build", key=1)
        self.assertIn("Workflow · Building", self.output("show", "A"))
        row = web.view(self.path, "view=work&key=A", None, False)[2]["issue"]
        self.assertEqual(row["workflow"]["state"], "build")
        self.approve("shipped")
        self.approve("shipped", "tests")
        with self.assertRaisesRegex(Error, "cannot attest"):
            self.approve("shipped", "delivery-receipt")
        with self.assertRaisesRegex(Error, "delivery-receipt"):
            self.act("--move", "shipped", key=1)
        self.store.write("A", "stage", "Dev", name="release")
        self.assertEqual(self.view()["moves"][0]["missing"], ["scope-reviewed", "tests"])
        self.approve("shipped")
        self.approve("shipped", "tests")
        self.act("--move", "shipped", key=1)
        self.assertEqual(self.view()["state"], "shipped")
        self.assertTrue(self.store.read("A").delivery.finished)
        self.assertNotIn(str(self.keys[0]), self.output("timeline", "A", "--json"))

    def test_stale_and_denied(self):
        with self.assertRaisesRegex(policy.ConfigError, "Conflicting"):
            self.act(*self.bind, "--repo", "studio/app")
        with self.assertRaisesRegex(Error, "authority"):
            self.act(*self.bind, key=1)
        self.act(*self.bind)
        n = self.view()["expected"]
        for key, reason in [(2, "not a member"), (0, "no role"), (1, "Missing checks")]:
            with self.assertRaisesRegex(Error, reason):
                self.act("--move", "build", "--user", "owner", key=key)
        with self.assertRaisesRegex(Error, "cannot attest"):
            self.approve(key=1)
        with self.assertRaisesRegex(Error, "not defined"):
            self.act("--move", "shipped", key=1)
        self.assertEqual(n, self.view()["expected"])
        self.approve()
        with self.assertRaisesRegex(Error, "Issue changed"):
            self.act("--move", "build", key=1, expected=n)
        self.store.write("A", "note", "Dev", detail="New commit")
        self.assertEqual(self.view()["moves"][0]["missing"], ["scope-reviewed"])
        with self.assertRaisesRegex(Error, "Reserved workflow"):
            self.store.write("A", "record", "Dev", topic=workflow.TOPIC, payload={})
        with (
            patch("dailies.storage.rollouts.current", return_value={"revision": 2}),
            self.assertRaisesRegex(Error, "Managed project"),
        ):
            self.approve()

    def test_migrate_and_rollback(self):
        self.act(*self.bind)
        self.approve()
        self.act("--move", "build", key=1)
        migrate = ["--migrate", self.updated]
        self.updated.write_text(EXAMPLE.read_text())
        with self.assertRaisesRegex(Error, "pinned authority"):
            self.act(*migrate, key=1)
        with self.assertRaisesRegex(Error, "fresh revision"):
            self.act("--migrate", EXAMPLE)
        self.updated.write_text(
            EXAMPLE.read_text().replace("studio-1", "studio-2").replace("build", "coding")
        )
        with self.assertRaisesRegex(Error, "Map all"):
            self.act(*migrate)
        self.act(*migrate, "--map", "build", "coding")
        self.assertEqual(self.view()["state"], "coding")
        self.updated.write_text(EXAMPLE.read_text().replace("studio-1", "studio-3"))
        self.act(*migrate, "--map", "coding", "build")
        self.assertEqual(self.view()["state"], "build")
        self.assertEqual(self.view()["revision"], "studio-3")

    def test_revoke(self):
        self.act(*self.bind)
        self.approve()
        grants = self.access
        del grants["members"][next(k for k in grants["members"] if k != grants["authority"])]
        self.grants.write_text(json.dumps(grants))
        self.updated.write_text(EXAMPLE.read_text().replace("studio-1", "studio-2"))
        self.act("--migrate", self.updated, "--grants", self.grants)
        self.assertEqual(self.view()["moves"][0]["missing"], ["scope-reviewed"])
        self.approve()
        with self.assertRaisesRegex(Error, "not a member"):
            self.act("--move", "build", key=1)
        with self.assertRaisesRegex(Error, "fresh revision"):
            self.act("--migrate", EXAMPLE)

    def test_corruption(self):
        self.act(*self.bind)
        feature = self.store.read("A")
        event = feature.events[-1]
        event["payload"]["body"]["state"] = "shipped"
        with self.assertRaisesRegex(Error, "signature"):
            workflow.history(feature, "other")
        with self.assertRaisesRegex(Error, "does not match"):
            workflow.history(self.store.read("A"), "other")
        self.grants.write_bytes(b"\xff")
        with self.assertRaises(policy.ConfigError):
            workflow.grants(self.grants)
