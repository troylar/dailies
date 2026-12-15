"""Bounded delivery contracts with no external consumer."""

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from dailies import cli, hooks, sharing
from dailies.storage import Store
from dailies.tracker import Error


class HookReceipts(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.enterContext(
            patch.dict(os.environ, HOME=str(path.parent), DAILIES_DB=str(path), DAILIES_SESSION="")
        )
        self.store = Store(path)
        self.addCleanup(self.store.db.close)
        self.store.write("A", "plan", "Sam", title="Private title")
        self.store.write("B", "plan", "Sam", title="Other")
        self.failed = subprocess.CompletedProcess([], 1)

    def receipt(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["receipt", "build", *args])
        return out.getvalue()

    def send(self, run, sleep, attempts=3):
        hooks.dispatch(
            self.store,
            ["example"],
            feature="A",
            name="build",
            kind=["plan"],
            run=run,
            sleep=sleep,
            attempts=attempts,
        )

    def test_scanned_scope(self):
        with self.assertRaises(Error):
            self.receipt()
        run = Mock(
            side_effect=[self.failed, subprocess.TimeoutExpired([], 30), subprocess.CompletedProcess([], 0)]
        )
        sleep = Mock()
        self.send(run, sleep)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2])
        payloads = [c.kwargs["input"] for c in run.call_args_list]
        self.assertEqual(len(set(payloads)), 1)
        self.assertEqual(json.loads(payloads[0])["feature"], "A")
        self.assertIn("scanned through 2", self.receipt())
        self.assertEqual(
            json.loads(self.receipt("--json")),
            dict(
                schema="dailies.hook-receipt.v1",
                name="build",
                scanned_through=2,
                project=None,
                feature="A",
                kinds=["plan"],
            ),
        )
        self.send(run, sleep)
        self.assertEqual(run.call_count, 3)

    def test_bounded(self):
        run = Mock(return_value=self.failed)
        with self.assertRaises(Error):
            self.send(run, Mock(), 6)
        with self.assertRaisesRegex(Error, "unchanged"):
            self.send(run, Mock(), 5)
        self.assertEqual(run.call_count, 5)
        self.assertEqual(json.loads(self.receipt("--json"))["scanned_through"], 0)

    def test_pause(self):
        def pause(_):
            with self.store.db:
                sharing.pause(self.store, "incident", "Sam")

        run = Mock(return_value=self.failed)
        with self.assertRaisesRegex(Error, "Publication paused"):
            self.send(run, pause)
        self.assertEqual(run.call_count, 1)

    def test_cursor_change(self):
        with self.assertRaisesRegex(Error, "checkpoint changed"):
            self.send(Mock(return_value=self.failed), lambda _: self.store.acknowledge("build", 0, 1))

    def test_page_change(self):
        def change(_):
            with self.store.db:
                self.store.db.execute(
                    "UPDATE events SET event=json_set(event,'$.title','Updated') WHERE seq=1"
                )

        run = Mock(return_value=self.failed)
        with self.assertRaisesRegex(Error, "page changed"):
            self.send(run, change)
        self.assertEqual(run.call_count, 1)
