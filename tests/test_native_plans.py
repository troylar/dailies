"""Exercise the native handoff fixture with an isolated vault and no system keychain."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from dailies import cli, vault
from dailies.storage import Store
from tools import installed_progress as progress


def run(workspace: Path, *args: str) -> str:
    with (
        patch.dict(os.environ, DAILIES_DB=str(workspace), DAILIES_UPDATE_CHECK="0"),
        redirect_stdout(io.StringIO()) as out,
    ):
        if cli.main(list(args)):
            raise AssertionError(args[0])
        return out.getvalue()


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
