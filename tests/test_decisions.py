"""Resolve decisions after revision and withdrawal without copying body text into events."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, decisions, handoff, recovery, web
from dailies.storage import Store
from dailies.tracker import Error


class Decisions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "work.db"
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
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        for key in ("A", "B"):
            self.store.write(key, "plan", "Dev", title="Portal", project=key, refs=["demo/site#9"])

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            cli.main(args)
        return output.getvalue()

    def decision(self, *args):
        return json.loads(self.command("decision", "A", *args, "--json"))

    def test_revisions(self):
        self.assertEqual(self.decision()["items"], [])
        self.assertEqual(len(decisions.search(self.store.db, "site#9")["items"]), 2)
        self.assertIn("No matching", self.command("search", "missing"))
        with patch("sys.stdin", io.StringIO("private café\n")):
            first = self.decision("--add", "-")["decision"]
        second = self.decision("--add", "Choose a library", "--supersede", first)["decision"]
        self.assertIn("Replaces " + first, self.command("decision", "A"))
        self.assertIn("Replaced by " + second, self.command("decision", "A", "--show", first))
        self.assertIn("private café", self.command("search", "CAFÉ"))
        self.assertNotIn("private café", self.command("search", "CAFÉ", "--project", "B"))
        self.assertNotIn("private café", self.command("timeline", "A", "--json"))
        self.assertNotIn("private café", str(handoff.preview(self.store, "A")))
        self.assertNotIn("private café", str(self.store.event_batch(0, 100)))
        self.assertNotIn("private café", str(web.view(self.path, "key=A", None, False)[2]))
        seq = self.store.latest_sequence()
        for args in [
            ("decision", "B", "--redact", first),
            ("decision", "A", "--add", "Try", "--supersede", first),
            ("decision", "A", "--show", "other"),
            ("decision", "A", "--supersede", first),
            ("decision", "A", "--add", "Try", "--page", "2"),
            ("search", "test", "--page", "0"),
        ]:
            with self.assertRaises(Error):
                self.command(*args)
        self.assertEqual(self.store.latest_sequence(), seq)
        self.assertIn("redacted", self.command("decision", "A", "--redact", first))
        self.assertIn("Withdrawn", self.command("decision", "A", "--show", first))
        self.assertEqual(self.decision("--show", first)["items"][0]["replacement"], second)
        self.assertEqual(decisions.search(self.store.db, "café")["items"], [])
        self.assertEqual(decisions.search(self.store.db, first)["items"][0]["text"], None)
        restore = self.path.with_name("restored.db")
        recovery.snapshot(self.path, restore, restore=True)
        lookup = web.view(restore, f"view=lookup&key=A&decision={first}", None, False)[2]
        self.assertEqual(lookup, self.decision("--show", first))
        self.assertEqual(web.view(restore, "view=lookup&q=caf%C3%A9", None, False)[2]["items"], [])
        self.assertIn("Choose a library", self.command("search", "library"))

    def test_older_backups(self):
        before = self.path.with_name("before.db")
        recovery.snapshot(self.path, before)
        first = self.decision("--add", "Original text")["decision"]
        current = self.decision("--add", "New text", "--supersede", first)["decision"]
        archive = self.path.with_name("archive.db")
        recovery.snapshot(self.path, archive)
        seq = self.store.latest_sequence()
        with patch("dailies.withdrawals.receipt", side_effect=OSError), self.assertRaises(OSError):
            self.decision("--redact", first)
        self.assertEqual(self.store.latest_sequence(), seq)
        self.assertIn("Original text", self.command("search", "Original"))
        self.decision("--redact", first)
        for i, src in enumerate((before, archive, self.path)):
            dest = self.path.with_name(f"out{i}.db")
            recovery.snapshot(src, dest, restore=True)
            self.assertFalse(web.view(dest, "view=lookup&q=Original", None, False)[2]["items"])
            if src != before:
                row = web.view(dest, f"view=lookup&key=A&decision={first}", None, False)[2]["items"][0]
                self.assertIsNone(row["text"])
                self.assertEqual(row["replacement"], current)
                with patch.dict(os.environ, DAILIES_DB=str(dest)):
                    self.assertIn("New text", self.command("search", "New"))
                    self.assertEqual(self.command("timeline", "A", "--json").count("Decision redacted"), 1)

    def test_order_and_rollback(self):
        with patch.object(self.store, "append", side_effect=Error("stop")), self.assertRaises(Error):
            self.store.write("A", "decision", "dev", add="Never commit")
        self.assertFalse(decisions.available(self.store.db))
        with patch.object(decisions, "PAGE", 1):
            self.decision("--add", "Plan A")
            self.assertIn("Next page", self.command("search", "A"))
            self.assertEqual(json.loads(self.command("search", "A", "--json"))["items"][0]["key"], "A")
            self.assertIn("Plan A", self.command("search", "A", "--page", "2"))
        with self.assertRaises(Error):
            self.decision("--add", "X" * 2001)
        with self.assertRaises(Error):
            self.store.write("unknown", "decision", "dev", add="invalid")
        self.assertNotIn("invalid", self.command("search", "invalid"))
