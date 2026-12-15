"""Revision checked title corrections."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import changelog, cli, handoff, web
from dailies.storage import Store
from dailies.tracker import Error


class Corrections(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.enterContext(
            patch.dict(
                os.environ, HOME=str(self.path.parent), DAILIES_DB=str(self.path), DAILIES_SESSION=""
            )
        )

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(args))
        return out.getvalue()

    def test_correct(self):
        self.command("plan", "A", "Old")
        self.command("add", "A", "Step")
        self.command("done", "A", "1")
        store = Store(self.path)
        self.addCleanup(store.db.close)
        pin = handoff.preview(store, "A")["pin"]
        before = store.read("A")
        data = json.loads(self.command("show", "A", "--json"))
        self.assertEqual(data["event_count"], 3)
        self.assertIsNone(data["revision"])
        self.command("correct", "A", "--title", "New", "--reason", "Typo", "--revision", "3")
        edit = dict(key="A", action="correct", task=1, revision=4, title="Check", reason="Clarify")
        web.edit_task(self.path, edit)
        with self.assertRaises(Error):
            web.edit_task(self.path, edit)
        issue = store.read("A")
        self.assertEqual((issue.title, issue.task(1).name), ("New", "Check"))
        self.assertEqual(issue.events[:3], before.events)
        self.assertEqual(issue.counts(), before.counts())
        self.assertEqual(issue.task(1).since, before.task(1).since)
        self.assertEqual(issue.events[-1]["origin"], "Web")
        for event, expected in zip(
            issue.events[3:], ["Old → New · Typo", "Step → Check · Clarify"], strict=True
        ):
            self.assertIn(expected, changelog.entry(issue, event)["text"])
        report = handoff.preview(store, "A", pin)
        self.assertEqual(report["draft"]["title"], "Old")
        self.assertIn("title corrected", handoff.comparison(report))
        self.assertEqual(web.view(self.path, "view=work&key=A", None, True)[2]["issue"]["title"], "New")

    def test_invalid(self):
        store = Store(self.path)
        self.addCleanup(store.db.close)
        store.write("A", "plan", "me", title="Old")
        for patchdata in [
            dict(id=True),
            dict(id=11),
            dict(title=" Old "),
            dict(reason=" "),
            dict(title="x" * 301),
            dict(expected_events=None),
            dict(expected_events=True),
        ]:
            with self.assertRaises(Error):
                store.write(
                    "A",
                    "correct",
                    "me",
                    **(dict(title="New", reason="Wrong", expected_events=1) | patchdata),
                )
        self.assertEqual(len(store.read("A").events), 1)
