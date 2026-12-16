"""Publication pauses are independent workspace decisions, outside issue recency."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from dailies import cli, hooks, publishing, web
from dailies.storage import Store
from dailies.tracker import Error


class Sharing(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "work.db"
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(self.root),
                DAILIES_DB=str(self.path),
                DAILIES_USER="operator",
                DAILIES_SESSION="",
                DAILIES_FEATURE="",
                DAILIES_AGENT="",
            )
        )
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.store.write("A", "plan", "Dev", title="Example", project="Work")

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as output:
            cli.main(list(args))
        return output.getvalue()

    def sharing(self, *args):
        return json.loads(self.command("sharing", *args, "--json"))

    def pause(self):
        return self.sharing("pause")["reference"]

    def test_independent(self):
        self.assertEqual(self.sharing("status")["publication"], "available")
        tag = web.view(self.path, "key=A", None, False)[1]
        first = self.pause()
        second = self.pause()
        self.assertNotEqual(first, second)
        status, paused_tag, body = web.view(self.path, "key=A", tag, False)
        self.assertEqual((status, body["publicationPauses"]), (200, 2))
        self.assertEqual(self.sharing("resume", first)["active"], 1)
        for args in [("resume", first), ("resume",), ("status", second), ("resume", "unknown")]:
            with self.assertRaises(Error):
                self.sharing(*args)
        self.assertEqual(self.sharing("status")["pauses"][0]["id"], second)
        self.assertEqual(self.sharing("resume", second)["publication"], "available")
        self.assertIn("Released", self.command("sharing", "history"))
        self.assertEqual(self.store.latest_sequence(), 1)
        self.assertNotIn("publicationPauses", web.view(self.path, "key=A", paused_tag, False)[2])
        with (
            patch.dict(os.environ, DAILIES_SESSION="abc", DAILIES_FEATURE="A"),
            self.assertRaisesRegex(Error, "assistant"),
        ):
            self.pause()
        missing = self.root / "missing.db"
        with patch.dict(os.environ, DAILIES_DB=str(missing)):
            with self.assertRaises(Error):
                self.sharing("status")
            self.assertFalse(missing.exists())

    def test_outputs(self):
        report = self.root / "prior.md"
        report.write_text("before")
        uid = self.pause()
        for args in [
            ("events",),
            ("hook", "receiver", "--", "unused"),
            ("publish", "A", "--output", str(report)),
            ("milestones", "export", "Work"),
            ("share", "--folder", str(self.root), "--project", "Work", "--as", "Demo"),
        ]:
            with self.subTest(args=args), self.assertRaisesRegex(Error, "Publication paused"):
                self.command(*args)
        self.assertEqual(report.read_text(), "before")
        self.assertFalse(list(self.root.glob("*.json")))
        self.assertIsNone(self.store.db.execute("SELECT * FROM hook_cursors").fetchone())
        self.assertIsNone(
            self.store.db.execute("SELECT * FROM metadata WHERE key='team_revision'").fetchone()
        )
        note = json.loads(self.command("note", "A", "Private", "--json"))
        self.command("withdraw", "A", "--note", note["note"])
        self.assertIn("Note withdrawn", self.command("timeline", "A"))
        backup = self.root / "snapshot.db"
        self.command("backup", str(backup))
        with patch.dict(os.environ, DAILIES_DB=str(self.root / "restored.db")):
            self.assertIn("paused", self.command("restore", str(backup)))
            self.assertEqual(self.sharing("resume", uid)["active"], 1)
            with self.assertRaisesRegex(Error, "Publication paused"):
                self.command("events")
        self.sharing("resume", uid)
        self.assertIn("Note withdrawn", self.command("events"))

    def test_named_hook_holds_preserve_filters_and_cursor(self):
        def receipt(name):
            return json.loads(self.command("receipt", name, "--json"))

        def send(name):
            hooks.dispatch(self.store, ["trusted"], name=name, feature="A", run=consumer)

        consumer = Mock(return_value=Mock(returncode=0))
        with self.assertRaisesRegex(Error, "Unknown hook"):
            self.sharing("pause", "--hook", "missing")
        with self.assertRaisesRegex(Error, "Unknown hook"):
            receipt("missing")
        send("one")
        send("two")
        self.assertEqual(self.sharing("status", "--hook", "one")["publication"], "available")
        before = receipt("one")
        a = self.sharing("pause", "--hook", "one")["reference"]
        b = self.sharing("pause", "--hook", "one")["reference"]
        with self.assertRaisesRegex(Error, "Unknown"):
            self.sharing("resume", a, "--hook", "two")
        self.assertEqual(self.sharing("resume", a, "--hook", "one")["active"], 1)
        self.assertEqual(self.sharing("status")["active"], 0)
        self.store.write("A", "note", "Dev", detail="More work")
        with self.assertRaisesRegex(Error, "Hook paused"):
            send("one")
        self.assertEqual(receipt("one"), before)
        self.assertEqual(consumer.call_count, 2)
        send("two")
        self.assertEqual(receipt("two")["scanned_through"], 2)
        global_id = self.pause()
        status = self.sharing("resume", b, "--hook", "one")
        self.assertEqual(
            (status["active"], status["workspace_pauses"], status["publication"]), (0, 1, "paused")
        )
        with self.assertRaisesRegex(Error, "Publication paused"):
            send("one")
        self.sharing("resume", global_id)
        send("one")
        self.assertEqual(receipt("one")["scanned_through"], 2)
        self.assertEqual(json.loads(consumer.call_args.kwargs["input"])["seq"], 2)
        history = self.command("sharing", "history", "--hook", "one")
        self.assertIn("Released", history)
        self.assertNotIn("More work", history)
        with patch.dict(os.environ, DAILIES_SESSION="worker", DAILIES_FEATURE="A"):
            with self.assertRaisesRegex(Error, "assistant session"):
                self.sharing("pause", "--hook", "one")

    def test_pause_during_filtered_scan_preserves_checkpoint(self):
        original = self.store.event_batch
        consumer = Mock()

        def read_page(*args):
            page = original(*args)
            self.sharing("pause", "--hook", "other")
            return page

        with (
            patch.object(self.store, "event_batch", side_effect=read_page),
            self.assertRaisesRegex(Error, "Hook paused"),
        ):
            hooks.dispatch(self.store, ["trusted"], name="other", feature="B", run=consumer)
        consumer.assert_not_called()
        self.assertEqual(json.loads(self.command("receipt", "other", "--json"))["scanned_through"], 0)

    def test_hook_pause_while_waiting_or_retrying(self):
        def interrupt(_):
            uid = self.sharing("pause", "--hook", "one")["reference"]
            self.sharing("resume", uid, "--hook", "one")

        failed = Mock(return_value=Mock(returncode=1))
        with self.assertRaisesRegex(Error, "Hook settings changed"):
            hooks.dispatch(self.store, ["trusted"], name="one", run=failed, sleep=interrupt, attempts=2)
        self.assertEqual(failed.call_count, 1)
        with self.assertRaisesRegex(Error, "Hook settings changed"):
            hooks.dispatch(
                self.store,
                ["trusted"],
                name="one",
                run=Mock(return_value=Mock(returncode=0)),
                sleep=interrupt,
                follow=True,
            )
        self.store.write("A", "note", "Dev", detail="Retry later")
        with (
            patch.object(
                hooks.hook_scope, "prepare", side_effect=lambda *_: self.sharing("pause", "--hook", "one")
            ),
            self.assertRaisesRegex(Error, "Hook paused"),
        ):
            hooks.dispatch(self.store, ["trusted"], name="one", run=failed)
        self.assertEqual(failed.call_count, 1)
        self.assertIn("hook pauses", self.command("sharing", "status", "--hook", "one"))
        self.assertEqual(json.loads(self.command("receipt", "one", "--json"))["scanned_through"], 1)

    def test_workers(self):
        def quick_pause(_):
            self.sharing("resume", self.pause())

        with self.assertRaisesRegex(Error, "settings changed"):
            hooks.dispatch(self.store, ["cmd"], name="worker", kind=["add"], follow=True, sleep=quick_pause)
        import yaml

        original = yaml.safe_dump

        def interrupt(*args, **kwargs):
            quick_pause(None)
            return original(*args, **kwargs)

        with patch.object(yaml, "safe_dump", interrupt), self.assertRaisesRegex(Error, "settings changed"):
            self.command("milestones", "export", "Work")
        self.assertTrue(json.loads(self.command("milestones", "export", "Work", "--json")))
        target = self.root / "report.md"
        with (
            patch.object(publishing.time, "sleep", quick_pause),
            redirect_stdout(io.StringIO()),
            self.assertRaisesRegex(Error, "settings changed"),
        ):
            publishing.publish(self.store, "A", target, watch=True)
        self.assertTrue(target.exists())
        run = Mock()
        with (
            patch.object(hooks.hook_scope, "prepare", side_effect=lambda *_: self.pause()),
            self.assertRaisesRegex(Error, "Publication paused"),
        ):
            hooks.dispatch(self.store, ["cmd"], name="blocked", run=run)
        run.assert_not_called()
        self.assertEqual(
            self.store.db.execute("SELECT seq FROM hook_cursors WHERE name='blocked'").fetchone(), (0,)
        )
