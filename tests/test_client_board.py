"""Offline board export should include only the curated input."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, client_board
from dailies.policy import ConfigError
from dailies.tracker import Error

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "client-board.yaml"


class ClientBoard(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.input = self.root / "input.yaml"
        self.output = self.root / "board.html"
        self.document = client_board.read(EXAMPLE)
        self.db = self.root / "absent.db"

    def run_export(self, *options):
        self.input.write_text(json.dumps(self.document))
        with patch.dict(os.environ, DAILIES_DB=str(self.db)), redirect_stdout(io.StringIO()) as out:
            cli.main(["client-board", str(self.input), "-o", str(self.output), *options])
        self.assertFalse(self.db.exists())
        return out.getvalue()

    def test_export_escapes_script_boundary_and_labels_revision(self):
        self.document["stories"][0]["title"] = '</script><img src="https://example.invalid">'
        report = json.loads(self.run_export("--json"))
        self.assertEqual((report["revision"], report["stories"]), (12, 3))
        body = self.output.read_text()
        self.assertNotIn("</script><img", body)
        self.assertIn(r"\u003c/script>", body)
        self.assertEqual(body.count("</script>"), 1)
        self.assertIn("Offline client board", self.run_export())

    def test_output_must_be_separate_html(self):
        for dest in (self.input, self.root / "out.md"):
            with self.assertRaises(Error):
                client_board.export(str(self.input), str(dest), False)
        same = self.root / "same.html"
        same.write_text("original")
        with self.assertRaisesRegex(Error, "separate"):
            client_board.export(str(same), str(same), False)
        self.assertEqual(same.read_text(), "original")

    def test_invalid_inputs_are_rejected_before_writing(self):
        for payload, error in ((b" " * 65_537, Error), (b"\xff", ConfigError), (b"{}", Error)):
            self.input.write_bytes(payload)
            with self.assertRaises(error):
                client_board.export(str(self.input), str(self.output), False)
        self.document["revision"] = True
        with self.assertRaises(Error):
            self.run_export()
        self.document["revision"] = 1
        saved = self.document["stories"]
        self.document["stories"] = []
        with self.assertRaises(Error):
            self.run_export()
        self.document["stories"] = saved
        story = saved[0]
        story["private"] = "exclude"
        with self.assertRaises(Error):
            self.run_export()
        story.pop("private")
        story["id"] = saved[1]["id"]
        with self.assertRaises(Error):
            self.run_export()
        story["id"] = "Custom"
        story["title"] = "x" * 121
        with self.assertRaises(Error):
            self.run_export()
        self.assertFalse(self.output.exists())

    def test_optional_blank_fields(self):
        self.document["stories"][0].update(note="", update="")
        self.assertIn("Offline client board", self.run_export())
