"""Read pinned documents without activating them."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli
from dailies.tracker import Error


class Kits(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ, HOME=str(self.root), DAILIES_DB=str(self.root / "db"), DAILIES_SESSION=""
            )
        )
        self.cmd("plan", "A", "Release", "--project", "Store")
        self.guide = self.save("guide.md", b"First line\r\nSecond line")
        self.entry = dict(type="guide", revision=self.guide["id"], sha256=self.guide["sha256"])

    def cmd(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(args))
        return out.getvalue()

    def save(self, name, body):
        path = self.root / name
        path.write_bytes(body)
        self.cmd("attach", "A", "--add", str(path))
        item = json.loads(self.cmd("attach", "A", "--json"))[0]
        self.cmd("attach", "A", "--pin", item["id"], "--reason", "Test")
        return item

    def manifest(self, **changes):
        fields = dict(project="Store", expires="2099-01-01", resources=dict(start=self.entry))
        fields.update(changes)
        return self.save(
            "kit.yaml",
            (
                "version: 1\nproject: "
                + fields["project"]
                + "\nexpires: "
                + fields["expires"]
                + "\nresources: "
                + json.dumps(fields["resources"])
            ).encode(),
        )["id"]

    def test_read_only(self):
        uid = self.manifest()
        before = self.cmd("timeline", "A", "--json")
        self.assertNotIn("First line", self.cmd("kit", "A", uid))
        self.assertIn("│ Second line", self.cmd("kit", "A", uid, "--preview", "start"))
        r = json.loads(self.cmd("kit", "A", uid, "--json"))
        self.assertEqual(r["resources"][0]["revision"], self.guide["id"])
        self.assertEqual(before, self.cmd("timeline", "A", "--json"))
        with self.assertRaisesRegex(Error, "Withdrawn"):
            self.cmd("kit", "A", uid, "--withdrawn", self.guide["sha256"])
        self.cmd("backup", str(self.root / "backup.db"))
        with patch.dict(os.environ, DAILIES_DB=str(self.root / "copy.db")):
            self.cmd("restore", str(self.root / "backup.db"))
            with self.assertRaisesRegex(Error, "Publication paused"):
                self.cmd("kit", "A", uid)
        self.assertIn("First line", self.cmd("kit", "A", uid, "--preview", "start"))

    def test_refusals(self):
        for options in [
            dict(project="Other"),
            dict(expires="2001-01-01"),
            dict(resources=dict(one=self.entry, two=self.entry)),
            dict(resources=dict(one=dict(self.entry, type="hook"))),
            dict(resources=dict(one=dict(self.entry, sha256="0" * 64))),
        ]:
            uid = self.manifest(**options)
            with self.assertRaises(Error):
                self.cmd("kit", "A", uid)
        for body in [b"\xff", b"version: [", b"\x00", b"version: 1\nversion: 2"]:
            uid = self.save("kit.yaml", body)["id"]
            with self.assertRaises(Error):
                self.cmd("kit", "A", uid)
