"""Policy simulation never grants access or treats duplicate identities as a quorum."""

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from dailies import cli, permissions, policy

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "permissions.yaml"


class Permissions(unittest.TestCase):
    def setUp(self):
        self.doc = policy.load_yaml(EXAMPLE.read_text())

    def check(self, project, *reviewers, proposer="maya", change="skill.publish"):
        result = permissions.simulate(self.doc, project, change, proposer, reviewers)
        self.assertFalse(result["authorized"])
        return result["requirements_met"]

    def test_scopes(self):
        self.assertTrue(self.check("Studio", "jo"))
        self.assertFalse(self.check("Studio", "sam"))
        self.assertFalse(self.check("Payments", "jo", "jo", "maya"))
        self.assertTrue(self.check("Payments", "jo", "ren"))
        self.assertTrue(self.check("Payments", "sam", change="checklist.publish"))
        self.assertFalse(self.check("Studio", "jo", proposer="jo"))
        self.assertFalse(self.check("Studio", "jo", proposer="unknown"))
        with self.assertRaises(policy.ConfigError):
            self.check("Studio", "jo", change="global.activate")
        self.doc["projects"]["Studio"]["rules"]["skill.publish"]["minimum"] = True
        with self.assertRaises(policy.ConfigError):
            self.check("Studio", "jo")

    def test_cli(self):
        args = [
            "permissions",
            str(EXAMPLE),
            "Payments",
            "skill.publish",
            "--proposer",
            "maya",
            "--reviewer",
            "jo",
        ]
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(args), 1)
        self.assertIn("1/2", out.getvalue())
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main([*args, "--reviewer", "ren", "--json"]), 0)
        self.assertFalse(json.loads(out.getvalue())["authorized"])

    def test_invalid_file(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "rules.yaml"
            for body in (b"\xff", b"x" * 65537):
                path.write_bytes(body)
                with self.assertRaises(policy.ConfigError):
                    permissions.show(path, False)

    def test_impossible(self):
        self.doc["projects"]["Payments"]["rules"]["skill.publish"]["minimum"] = 3
        report = permissions.simulate(self.doc, "Payments", "skill.publish", "maya", ["jo", "ren"])
        self.assertFalse(report["checks"][1]["possible"])
        self.assertFalse(report["requirements_met"])
