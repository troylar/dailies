"""Synthetic markers only. Rejected data must stay out of storage and diagnostics."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from dailies import cli, hooks, live_tools, privacy, publishing, team, web
from dailies.storage import Store
from dailies.tracker import Error


class Screening(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "local.db"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.store.write("A", "plan", "dev", title="Review password reset", refs=[])
        self.marker = "synthetic" * 4
        self.note = "password=" + self.marker

    def test_shapes(self):
        data = [{"api_key": None, "password": "", 5: "Update password field"}]
        data.append(data)
        privacy.screen(data, "data")
        for item in (
            "-----BEGIN " + "RSA PRIVATE KEY-----",
            ' "API-key": "' + self.marker + '"',
            "Bearer " + self.marker,
            "Authorization: Basic " + self.marker,
            "ghp_" + self.marker,
            "https://user:" + self.marker + "@example.org",
            {"nested": [{"client_secret": self.marker}]},
            {self.note: 1},
        ):
            with self.assertRaisesRegex(Error, "Blocked data") as raised:
                privacy.screen(item, "data")
            self.assertNotIn(self.marker, str(raised.exception))

    def test_atomic(self):
        seq = self.store.latest_sequence()
        for action, data in (
            ("record", dict(topic="example", payload={"API_KEY": self.marker})),
            ("decision", dict(detail=self.note)),
            ("roadmap", dict(field=[self.note])),
            ("note", dict(detail=self.note)),
        ):
            with self.assertRaisesRegex(Error, "Blocked"):
                self.store.write("A", action, "dev", **data)
        with (
            patch.dict(os.environ, DAILIES_DB=str(self.path), DAILIES_FEATURE="", DAILIES_SESSION=""),
            patch("sys.stdin", io.StringIO(self.note)),
            self.assertRaisesRegex(Error, "Blocked note"),
        ):
            cli.main(["note", "A", "-", "--markdown"])
        with self.assertRaisesRegex(Error, "Blocked link"):
            web.edit_task(
                self.path,
                dict(key="A", action="link", revision=seq, url="https://example.org/?" + self.note),
            )
        with (
            patch.object(live_tools, "branch_refs", return_value=[self.note]),
            self.assertRaisesRegex(Error, "Blocked assistant"),
        ):
            live_tools.record(self.store.db, {"outcome": "running"}, ".", "scope", "Codex", 1)
        self.assertEqual(self.store.latest_sequence(), seq)
        self.assertFalse(self.store.db.in_transaction)
        self.assertNotIn(self.marker, "\n".join(self.store.db.iterdump()))

    def test_outbound(self):
        run = Mock()
        with patch.object(privacy, "screen"):
            self.store.write("A", "note", "dev", detail=self.note)
        with redirect_stdout(io.StringIO()) as out, self.assertRaisesRegex(Error, "Blocked outbound"):
            hooks.dispatch(self.store, ["example"], name="example", run=run)
        self.assertEqual(out.getvalue(), "")
        run.assert_not_called()
        self.assertEqual(self.store.db.execute("SELECT * FROM hook_cursors").fetchone()[-1], 0)
        with self.assertRaisesRegex(Error, "Blocked team"):
            team.publish(self.store, self.root, ["Personal"], self.note)
        self.assertFalse(list(self.root.glob("*.json")))
        self.assertIsNone(
            self.store.db.execute("SELECT value FROM metadata WHERE key='team_revision'").fetchone()
        )
        target = self.root / "output.md"
        target.write_text("prior")
        template = self.root / "template.md"
        template.write_text(self.note)
        with self.assertRaisesRegex(Error, "Blocked report"):
            publishing.publish(self.store, "A", target, template)
        self.assertEqual(target.read_text(), "prior")
