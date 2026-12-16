"""Exercise the native handoff fixture with an isolated vault and no system keychain."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing, redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from dailies import cli, vault
from dailies.storage import Store
from dailies.tracker import Error
from tools import installed_progress as progress


def run(workspace: Path, *args: str, input_batch: bytes | None = None) -> str:
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, DAILIES_DB=str(workspace), DAILIES_UPDATE_CHECK="0"))
        text = io.StringIO()
        sending = args[0] == "team-send" and "--pipe" in args
        if sending or input_batch is not None:
            reader, writer = os.pipe()
            source = stack.enter_context(os.fdopen(reader, "rb", buffering=0))
            sink = stack.enter_context(os.fdopen(writer, "wb", buffering=0))
            os.set_blocking(writer, False)
            if input_batch is not None:
                written = sink.write(input_batch)
                assert written == len(input_batch)
                sink.close()
                stack.enter_context(patch("sys.stdin", source))
        stack.enter_context(redirect_stdout(sink if sending else text))
        stack.enter_context(redirect_stderr(io.StringIO()))
        try:
            if cli.main(list(args)):
                raise AssertionError(args[0])
        except Error as exc:
            raise subprocess.CalledProcessError(1, args, output=text.getvalue(), stderr=str(exc)) from exc
        if sending:
            sink.close()
            return source.read().decode("ascii")
        return text.getvalue()


@unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
class NativePlans(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.reader = tmp / "reader"
        self.reader.mkdir()
        self.vector = tmp / "vector"
        self.vault = self.reader / "local.vault"
        ring = self.enterContext(patch.object(vault, "backend")).return_value
        keys = {}
        ring.get_password.side_effect = lambda service, name: keys.get(name)
        ring.set_password.side_effect = lambda service, name, value: keys.update({name: value})
        with tempfile.TemporaryDirectory() as folder:
            publisher = Path(folder)
            public = progress.public_vector(publisher)
            self.assertEqual(progress.public_vector(self.reader), public)
            progress.publish(publisher, publisher / "publisher.db", public, run)
            progress.publish_plan(publisher, run)
            self.vector.mkdir()
            for name in progress.VECTOR_FILES + progress.PLAN_FILES:
                (self.vector / name).write_bytes((publisher / "vector" / name).read_bytes())
        run(self.vault, "vault-create", str(self.vault))

    def history(self):
        with closing(Store(self.vault, read_only=True).db) as db:
            return db.execute("SELECT * FROM events ORDER BY seq").fetchall()

    def verify(self, platform=sys.platform):
        progress.verify_plan(
            self.reader,
            self.vault,
            self.vector,
            run,
            platform,
            lambda: self.assertEqual(self.history(), self.before),
        )

    def test_interrupted_plan_after_publisher_removed(self):
        run(self.vault, "plan", "APP-1", "Receiver owns this", "--project", "Local")
        before = self.history()
        progress.verify_interrupted(self.reader, self.vault, self.vector, run, sys.platform)
        self.assertEqual(self.history(), before)

    def test_mixed_routes_reject_wrong_preview(self):
        run(self.vault, "plan", "APP-1", "Receiver owns this", "--project", "Local")
        before = self.history()
        file = self.vector / "plan-expect.json"
        expected = json.loads(file.read_bytes())
        expected["plan"] = "incorrect"
        file.write_text(json.dumps(expected), encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "Mixed route plan differs"):
            progress.verify_interrupted(self.reader, self.vault, self.vector, run, sys.platform)
        self.assertEqual(self.history(), before)

    def test_reader_checks_plan_after_publisher_removed(self):
        check = progress.verify(self.reader, self.vault, self.vector, run, sys.platform, plans=True)
        progress.verify_plan(self.reader, self.vault, self.vector, run, sys.platform, check)
        self.assertEqual(len(self.history()), 1)

    def test_refuse_wrong_host_and_mismatched_pin(self):
        run(self.vault, "plan", "APP-1", "Receiver owns this", "--project", "Local")
        self.before = self.history()
        with self.assertRaisesRegex(AssertionError, "Wrong plan publisher platform"):
            self.verify("wrong")
        file = self.vector / "plan-expect.json"
        expected = json.loads(file.read_bytes())
        expected["pin"] = "incorrect"
        file.write_text(json.dumps(expected), encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "Plan differs from publisher preview"):
            self.verify()
        self.assertEqual(self.history(), self.before)

    def test_missing_file_blocks_combined_drill(self):
        (self.vector / "plan-2.json").unlink()
        with self.assertRaisesRegex(AssertionError, "Unexpected vector contents"):
            progress.verify(self.reader, self.vault, self.vector, run, sys.platform, plans=True)
