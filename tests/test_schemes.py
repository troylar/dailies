"""A workflow rehearsal cannot grant permission or update a dashboard."""

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dailies import cli, policy, schemes

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "schemes.yaml"


class Schemes(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "candidate.yaml"
        self.db = Path(tmp.name) / "untouched.db"
        self.doc = policy.load_yaml(EXAMPLE.read_text())
        self.doc["revision"] = "studio-2"

    def preview(self, *args, project="Checkout", code=0):
        self.file.write_text(json.dumps(self.doc))
        with patch.dict(os.environ, DAILIES_DB=str(self.db)), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["scheme", str(self.file), project, *args]), code)
        self.assertFalse(self.db.exists())
        if "--json" in args:
            data = json.loads(out.getvalue())
            self.assertTrue(data["simulation"])
            self.assertFalse(data["authorized"])
            return data
        return out.getvalue()

    def test_binding_precedence(self):
        self.assertEqual(self.preview("--json", project="Other")["scheme"], "standard")
        self.assertEqual(self.preview("--json", project="Payments")["scheme"], "reviewed")
        self.assertIn("Peer review", self.preview("--repo", "studio/app"))
        self.assertEqual(self.preview("--repo", "studio/docs", "--json")["scheme"], "standard")
        with self.assertRaisesRegex(policy.ConfigError, "repository schemes"):
            self.preview("--repo", "studio/docs", "--repo", "studio/app")
        self.doc["bindings"].append({"project": "Checkout", "scheme": "standard"})
        with self.assertRaisesRegex(policy.ConfigError, "project schemes"):
            self.preview()

    def test_requirements_and_delivery(self):
        args = ["--move", "review", "shipped", "--role"]
        blocked = self.preview(*args, "guest", "--json", code=1)
        self.assertEqual(len(blocked["problems"]), 5)
        checks = ["--evidence", "approved", "--evidence", "tests", "--evidence", "scope-reviewed"]
        self.assertIn("Missing check: delivery-receipt", self.preview(*args, "release", *checks, code=1))
        success = self.preview(*args, "release", *checks, "--evidence", "delivery-receipt", "--json")
        self.assertTrue(success["requirements_met"])
        self.assertIn(
            "not defined", self.preview("--move", "ready", "shipped", "--role", "release", code=1)
        )
        with self.assertRaises(policy.ConfigError):
            self.preview("--role", "release")

    def test_compare_and_rollback(self):
        prev = ["--previous", str(EXAMPLE)]
        self.assertIn("0 new or changed moves", self.preview(*prev))
        scheme = self.doc["schemes"]["reviewed"]
        scheme["states"]["peer"] = scheme["states"].pop("review")
        for m in scheme["moves"]:
            for k in ("from", "to"):
                if m[k] == "review":
                    m[k] = "peer"
        self.assertIn("Unmapped or recategorized state: review", self.preview(*prev, code=1))
        args = [*prev, "--map", "review", "peer"]
        mapped = self.preview(*args, "--json")["migration"]
        self.assertEqual(mapped["mapped"]["review"], "peer")
        self.assertEqual(mapped["removed_moves"], [])
        with self.assertRaisesRegex(policy.ConfigError, "distinct destination"):
            self.preview(*prev, "--map", "review", "build")
        with self.assertRaises(policy.ConfigError):
            self.preview(*prev, "--map", "review", "absent")
        with self.assertRaises(policy.ConfigError):
            self.preview("--map", "review", "peer")
        scheme["states"]["peer"]["category"] = "done"
        self.assertFalse(self.preview(*args, "--json", code=1)["requirements_met"])
        self.doc["minimum"] = ["replacement"]
        with self.assertRaisesRegex(policy.ConfigError, "minimum"):
            self.preview(*prev)
        self.doc["minimum"] = ["scope-reviewed"]
        self.doc["revision"] = "studio-1"
        with self.assertRaisesRegex(policy.ConfigError, "revision"):
            self.preview(*prev)
        self.doc["revision"] = "studio-3"
        self.file.write_text(json.dumps(self.doc))
        rollback = schemes.read(EXAMPLE)
        rollback.pop("digest")
        rollback["revision"] = "studio-4"
        back = self.file.with_name("back.yaml")
        back.write_text(json.dumps(rollback))
        args = ["scheme", str(back), "Checkout", "--previous", str(self.file), "--map", "peer", "review"]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(args), 1)
            scheme["states"]["peer"]["category"] = "in-progress"
            self.file.write_text(json.dumps(self.doc))
            self.assertEqual(cli.main(args), 0)
        self.assertFalse(self.db.exists())

    def test_changes_show_new_checks_and_removed_moves(self):
        moves = self.doc["schemes"]["reviewed"]["moves"]
        moves[0]["checks"].append("design")
        removed = moves.pop()
        report = self.preview("--previous", str(EXAMPLE), "--json")["migration"]
        self.assertEqual(report["changed_moves"][0]["checks"], ["design", "scope-reviewed"])
        self.assertEqual(report["removed_moves"][0]["from"], removed["from"])
        self.assertEqual(len(report["changed_moves"]), 1)

    def test_reject_invalid_catalog(self):
        for data in (b"\xff", b"version: 1\nversion: 2", b" " * 65537, b"{}"):
            self.file.write_bytes(data)
            with self.assertRaises(policy.ConfigError):
                schemes.read(self.file)
        self.doc["schemes"]["standard"]["states"]["build"]["category"] = "shipping"
        with self.assertRaisesRegex(policy.ConfigError, "reporting"):
            self.preview()
        self.doc["schemes"]["standard"]["states"]["build"]["category"] = "in-progress"
        self.doc["schemes"]["standard"]["moves"] *= 2
        with self.assertRaisesRegex(policy.ConfigError, "repeated"):
            self.preview()
