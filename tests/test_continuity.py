"""A user returning after three weeks sees one local account in both readers."""

import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, continuity, recovery, web
from dailies.storage import Store
from dailies.tracker import Feature


class ResumeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "work.db"
        self.enterContext(
            patch.dict(
                os.environ,
                DAILIES_DB=str(self.path),
                DAILIES_USER="Riley",
                DAILIES_CONTINUITY="1",
                DAILIES_FEATURE="",
                DAILIES_SESSION="",
            )
        )
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.then = int(time.time()) - 21 * 86400
        self.write("plan", title="Ship")

    def write(self, kind, **opts):
        self.then += 1
        return self.store.write("X", kind, "Codex", now=self.then, user="Dev", **opts)

    def show(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["show", "X", *args])
        return out.getvalue()

    def read(self):
        data = json.loads(self.show("--json"))
        result = web.view(self.path, "key=X", None, False)[2]["issue"]
        self.assertEqual(data["resume"], result["resume"])
        return data["resume"]

    def test_gap(self):
        self.write("add", name="Check", test=True)
        self.write("result", id=1, outcome="fail", detail="Missing fixture")
        self.assertEqual(self.read()["evidence"]["outcome"], "fail")
        self.write("result", id=1, outcome="pass")
        self.write("add", name="Sign off")
        self.write("add", name="Merge")
        self.write("wait", id=3, on="RILEY", detail="Confirm branch")
        self.write("wait", id=2, on="Riley", detail="Confirm time")
        self.write("pr", ref="demo/repo#9", status="draft", head="a" * 40)
        meaningful = self.then
        self.then = int(time.time()) - 5
        self.write("note", detail="No new facts", check_in=True)
        self.assertIn("Recorded head", self.show())
        self.assertIn("Scope   +2", self.show())
        summary = self.read()
        self.assertEqual(summary["changed"], meaningful)
        self.assertEqual(summary["inbox"]["count"], 2)
        self.assertIn("Confirm branch", summary["action"])
        self.assertEqual(summary["inbox"]["reason"], "Confirm branch")
        self.assertEqual(summary["evidence"]["outcome"], "pass")
        self.assertNotIn("No new facts", str(summary))
        _, tag, data = web.view(self.path, "mine=1", None, False)
        self.assertEqual(data["rows"][0]["inbox"], summary["inbox"])
        with patch.dict(os.environ, DAILIES_USER="Sam"):
            self.assertFalse(self.read()["inbox"])
        with patch.dict(os.environ, DAILIES_CONTINUITY="0"):
            self.assertNotIn("resume", json.loads(self.show("--json")))
            old = web.view(self.path, "mine=1", tag, False)[2]
            self.assertNotIn("resume", old["issue"])
            self.assertNotIn("inbox", old["rows"][0])
        restored = self.path.with_name("restored.db")
        recovery.snapshot(self.path, restored, restore=True)
        self.assertEqual(web.view(restored, "key=X", None, False)[2]["issue"]["resume"], summary)

    def test_local_default_and_explicit_handoff_are_distinct(self):
        del os.environ["DAILIES_CONTINUITY"]
        self.enterContext(patch("time.time", return_value=time.time()))
        self.write("add", name="Check draft")
        self.write("wait", id=1, on="Riley", detail="Approve copy")
        changed = self.then
        self.write("note", detail="Background check", check_in=True)
        before = self.store.read("X").events
        summary = self.read()
        self.assertEqual(summary["changed"], changed)
        self.assertIn("Approve copy", summary["action"])
        full = json.loads(self.show("--json"))
        self.assertEqual(full.pop("resume"), summary)
        _, tag, data = web.view(self.path, "mine=1", None, False)
        self.assertEqual(data["rows"][0]["inbox"], summary["inbox"])
        self.assertNotIn("handoffPreview", data["issue"])
        self.assertNotIn("resume", web.view(self.path, "key=X", None, True)[2]["issue"])
        with patch.dict(os.environ, DAILIES_CONTINUITY="1"):
            _, preview, data = web.view(self.path, "mine=1", tag, False)
            self.assertTrue(data["issue"]["handoffPreview"])
            self.assertEqual(data["issue"]["resume"], summary)
        with patch.dict(os.environ, DAILIES_CONTINUITY="0"):
            self.assertEqual(full, json.loads(self.show("--json")))
            self.assertNotIn("resume", web.view(self.path, "mine=1", preview, False)[2]["issue"])
        self.assertEqual(before, self.store.read("X").events)

    def test_work_and_delivery(self):
        self.assertEqual(self.read()["label"], "Planning")
        self.assertIn("No recorded test", self.show())
        self.write("suspend")
        self.assertEqual(self.read()["label"], "Paused")
        self.write("resume")
        self.write("add", name="Build")
        self.assertEqual(self.read()["label"], "Next task")
        self.write("start", id=1)
        self.assertEqual(self.read()["label"], "Confirm before resuming")
        self.write("done", id=1)
        self.assertEqual(self.read()["label"], "Tasks complete")
        self.write("pr", ref="a/b#1", status="draft")
        self.assertEqual(self.read()["label"], "Check pull request")
        self.write("pr", ref="a/b#1", status="merged")
        self.assertEqual(self.read()["label"], "Tasks complete")
        self.write("flow", lane="ci", names=["test"])
        self.assertEqual(self.read()["label"], "Workflow pending")
        self.then = int(time.time()) - 20
        self.write("begin", lane="ci", name="test")
        self.assertEqual(self.read()["label"], "In progress")
        self.write("end", lane="ci", name="test", outcome="ok")
        self.assertEqual(self.read()["evidence"]["subject"], "ci / test")
        self.write("stages", names=["ship"])
        self.write("stage", name="ship")
        self.assertEqual(self.read()["label"], "Delivered")

    def test_last_review_is_bound_to_its_revision(self):
        f = Feature()
        f.events.append(
            dict(
                kind="review",
                ref="org/repo#1",
                head="b" * 40,
                check="docs",
                outcome="pass",
                at=1,
                actor="Dev",
            )
        )
        self.assertEqual(continuity.evidence(f)["head"], "b" * 40)
