"""Exercise private onboarding and explicitly formatted notes in a disposable workspace."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import changelog, cli
from dailies.storage import Store
from dailies.tracker import Error


class FirstSession(unittest.TestCase):
    def test_notes(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(
                os.environ,
                DAILIES_DB=str(Path(root) / "local.db"),
                DAILIES_USER="Sam",
                NO_COLOR="1",
                DAILIES_FEATURE="",
                DAILIES_SESSION="",
            ),
            redirect_stdout(io.StringIO()) as output,
        ):
            cli.main(["plan", "APP-42", "Invite a user", "--project", "Portal"])
            cli.main(["add", "APP-42", "Draft invitation"])
            cli.main(["start", "APP-42", "1"])
            cli.main(["note", "APP-42", "**literal**"])
            cli.main(["note", "APP-42", "**Next** Review", "--markdown"])
            body = "## Results\n- [x] **Draft**\n- `check` <img>\n"
            with patch("sys.stdin", io.StringIO(body)):
                cli.main(["note", "APP-42", "-", "--markdown", "--check-in", "--task", "1"])
            for invalid in [" ", "a" * 8193, "a\n" * 128, "\x1b[1m"]:
                with patch("sys.stdin", io.StringIO(invalid)), self.assertRaises(Error):
                    cli.main(["note", "APP-42", "-", "--markdown"])
            cli.main(["changelog", "APP-42"])
            self.assertNotIn("\x1b", output.getvalue())
            store = Store(Path(root) / "local.db")
            try:
                feature = store.read("APP-42")
                self.assertEqual(feature.tasks[1].status, "active")
                latest, earlier, literal = changelog.history(feature, 3, dashboard=True)["entries"]
                self.assertTrue(latest["markdown"])
                self.assertEqual(latest["detail"], body)
                self.assertEqual(latest["label"], "Check-in")
                self.assertTrue(earlier["markdown"])
                self.assertNotIn("markdown", literal)
                self.assertEqual(literal["text"], "**literal**")
            finally:
                store.db.close()
