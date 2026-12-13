"""Validate release policy without touching a remote or invoking a publisher."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from tools import release


class ReleaseTests(unittest.TestCase):
    def test_release_identity(self):
        project = dict(name="dailies-tracker", version="1.2.3")
        entries = [dict(version=v, status="Released") for v in ("1.2.3", "1.2.1")]
        self.assertEqual(release.validate_version(project, "1.2.3", entries, "v1.2.3"), "1.2.3")
        for tag in ("v1.2.4", "1.2.3", "v01.2.3", "v1.2.3.dev0", "v1.2.3-rc1"):
            with self.assertRaises(ValueError):
                release.validate_version(project, "1.2.3", entries, tag)
        for altered in (entries[::-1], entries * 2, [dict(entries[0], status="Preview")]):
            with self.assertRaises(ValueError):
                release.validate_version(project, "1.2.3", altered)
        with self.assertRaises(ValueError):
            release.validate_version(project, "1.2.4", entries)
        preview = "1.3.0.dev0"
        project["version"] = preview
        entries.insert(0, dict(version=preview, status="Preview"))
        self.assertEqual(release.validate_version(project, preview, entries), preview)
        for tag in ("v1.3.0", "v1.3.0.dev0"):
            with self.assertRaises(ValueError):
                release.validate_version(project, preview, entries, tag)

    def test_annotated_tag_on_main(self):
        with tempfile.TemporaryDirectory() as folder:

            def git(*args):
                return subprocess.check_output(
                    [
                        "git",
                        "-c",
                        "user.name=Test",
                        "-c",
                        "user.email=test@example.invalid",
                        "-c",
                        "commit.gpgsign=false",
                        "-c",
                        "tag.gpgsign=false",
                        "-c",
                        "core.hooksPath=/dev/null",
                        *args,
                    ],
                    cwd=folder,
                    text=True,
                ).strip()

            git("init", "-q", "-b", "main")
            git("commit", "--allow-empty", "-qm", "Test release (Refs #13)")
            git("update-ref", "refs/remotes/origin/main", "HEAD")
            git("tag", "lightweight")
            with self.assertRaisesRegex(ValueError, "annotated"):
                release.check_tag("lightweight", folder)
            git("tag", "-a", "v1.2.3", "-m", "Stable")
            self.assertEqual(release.check_tag("v1.2.3", folder), git("rev-parse", "v1.2.3"))
            git("commit", "--allow-empty", "-qm", "Unmerged (Refs #13)")
            with self.assertRaisesRegex(ValueError, "checkout"):
                release.check_tag("v1.2.3", folder)
            git("tag", "-a", "v1.2.4", "-m", "Unmerged")
            with self.assertRaises(subprocess.CalledProcessError):
                release.check_tag("v1.2.4", folder)

    def test_distribution_mismatches(self):
        good = b"Name: dailies-tracker\nVersion: 1.2.3\n"
        release.verify_metadata(good, "1.2.3")
        for data in (good.replace(b"tracker", b"other"), good.replace(b"1.2.3", b"1.2.4")):
            with self.assertRaises(ValueError):
                release.verify_metadata(data, "1.2.3")
        with tempfile.TemporaryDirectory() as tmp:
            for file in (
                "dailies_tracker-1.2.3.tar.gz",
                "dailies_tracker-1.2.3-py3-none-any.whl",
                "other.whl",
            ):
                Path(tmp, file).touch()
            with self.assertRaisesRegex(ValueError, "exactly one"):
                release.verify_dist(Path(tmp), "1.2.3")
