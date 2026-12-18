"""Local file comparison must not turn input into a command, a link or terminal controls."""

import io
import json
import os
import runpy
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dailies import artifacts, text_preview


class TextPreview(unittest.TestCase):
    def test_native_process(self):
        payload = "Manila 東京".encode()
        expected = "--- left\n+++ right\n@@ -1 +1 @@\n-old\n+Manila 東京"
        self.assertEqual(artifacts.text_diff("left", "right", b"old", payload), expected)
        self.assertEqual(artifacts.text_diff("left", "right", payload, payload), "")
        self.assertEqual(
            artifacts.text_diff("left", "right", payload, payload + b"\n"), "Line endings differ."
        )
        self.assertIsNone(artifacts.text_diff("left", "right", payload, b"\x1b[31m"))

    def test_limits(self):
        for body in (b"a" * 16385, b"\xff", b"\0", b"x\n" * 301, "\u202e".encode()):
            with self.subTest(body_length=len(body)):
                self.assertIsNone(text_preview.render(body, b"x"))
                self.assertIsNone(text_preview.render(b"x", body))
        self.assertIn(b"+a", text_preview.render(b"x", b"a" * 16384))
        self.assertIn(b"+x", text_preview.render(b"a", b"x\n" * 300))

    def test_isolated_invocation(self):
        with (
            patch.dict(os.environ, DAILIES_DB="must not cross", PYTHONPATH="private"),
            patch("subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=b"=same")) as launch,
        ):
            self.assertEqual(artifacts.text_diff("left", "right", b"secret", b"secret"), "")
        args, opts = launch.call_args
        self.assertEqual(args[0][1:4], ["-I", "-B", "-S"])
        self.assertNotIn("secret", str(args))
        self.assertNotIn("left", str(args))
        self.assertFalse(opts.get("shell"))
        self.assertTrue(opts["close_fds"])
        self.assertLessEqual(opts["timeout"], 5)
        self.assertLessEqual(set(opts["env"]), {"SystemRoot"})
        self.assertIn(b"secret", opts["input"])
        self.assertEqual(opts["stderr"], subprocess.DEVNULL)

    def test_no_fallback_rendering(self):
        for problem in [OSError(), subprocess.TimeoutExpired("preview", 5)]:
            with patch("subprocess.run", side_effect=problem):
                self.assertIsNone(artifacts.text_diff("a", "b", b"old", b"new"))
        for code, out in [
            (1, b"=same"),
            (0, b""),
            (0, b"not a diff"),
            (0, b"@@ bad\n+\xff"),
            (0, b"@@ bad\n+\x1b"),
            (0, b"@@ " + b"x" * 65536),
        ]:
            with patch("subprocess.run", return_value=SimpleNamespace(returncode=code, stdout=out)):
                self.assertIsNone(artifacts.text_diff("a", "b", b"old", b"new"))
        with patch("subprocess.run") as launch:
            self.assertIsNone(artifacts.text_diff("a", "b", b"a" * 16385, b"x"))
            launch.assert_not_called()

    def test_worker_frame(self):
        for frame, expected in [
            (b"", b""),
            (b"\x00\x05abc", b""),
            (b"\0\1a\0", b""),
            (b"\0\1aa", b"=same"),
        ]:
            with (
                patch("sys.stdin", SimpleNamespace(buffer=io.BytesIO(frame))),
                patch("sys.stdout", SimpleNamespace(buffer=io.BytesIO())) as output,
            ):
                runpy.run_path(str(Path(text_preview.__file__)), run_name="__main__")
                self.assertEqual(output.buffer.getvalue(), expected)

    def test_protected_metadata_only(self):
        items = [dict(file="file", id=name, bytes=1, name=name, sha256="d") for name in ["left", "right"]]
        with (
            patch.object(artifacts, "listing", return_value=items),
            patch.object(artifacts, "verified") as read,
            patch("subprocess.run") as launch,
            redirect_stdout(io.StringIO()) as out,
        ):
            artifacts.compare(None, "ISSUE", ["left", "right"], True, metadata_only=True)
            self.assertIsNone(json.loads(out.getvalue())["diff"])
            read.assert_not_called()
            launch.assert_not_called()
