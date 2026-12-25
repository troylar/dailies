"""Validate release policy without touching a remote or invoking a publisher."""

import io
import runpy
import subprocess
import tarfile
import tempfile
import tomllib
import unittest
import warnings
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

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

    def test_preview_history(self):
        project = dict(name="dailies-tracker", version="1.2.3.dev10")
        current = dict(version=project["version"], status="Preview")
        older = dict(version="1.2.3.dev2", status="Preview")
        self.assertEqual(
            release.validate_version(project, current["version"], [current, older]), current["version"]
        )
        for invalid in (
            current,
            dict(older, version="1.2.3.dev11"),
            dict(older, version="1.2.3.dev02"),
            dict(older, status="Released"),
            dict(older, version="1.2.3", status="Tagged"),
        ):
            with self.assertRaises(ValueError):
                release.validate_version(project, current["version"], [current, invalid])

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

    def test_a_tag_needs_a_finished_checkpoint(self):
        with tempfile.TemporaryDirectory() as folder:

            def git(*args):
                return subprocess.check_output(
                    ["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args],
                    cwd=folder,
                    text=True,
                ).strip()

            git("init", "-q", "-b", "main")
            Path(folder, "pyproject.toml").write_text('[project]\nversion = "1.2.3"\n')
            git("add", "-A")
            git("commit", "-qm", "Checkpoint (Refs #1)")
            release.check_completed(folder)
            Path(folder, "changes").mkdir()
            Path(folder, "changes/9.toml").write_text("x")
            with self.assertRaisesRegex(ValueError, "pending fragment"):
                release.check_completed(folder)
            Path(folder, "changes/9.toml").unlink()
            git("commit", "-q", "--allow-empty", "-m", "Feature (Refs #7)")
            with self.assertRaisesRegex(ValueError, "#7"):
                release.check_completed(folder)
            git("checkout", "-q", "-b", "checkpoint")
            Path(folder, "pyproject.toml").write_text('[project]\nversion = "1.2.4"\n')
            git("commit", "-qam", "Checkpoint (Refs #7)")
            git("checkout", "-q", "main")
            git("merge", "-q", "--no-ff", "checkpoint", "-m", "Merge checkpoint (Refs #7)")
            release.check_completed(folder)
            git("commit", "-q", "--allow-empty", "-m", "Later (Refs #8)")
            with self.assertRaisesRegex(ValueError, "released: #8$"):
                release.check_completed(folder)

    def test_distribution_mismatches(self):
        good = b"Name: dailies-tracker\nVersion: 1.2.3\nRequires-Python: >=3.11\n"
        release.verify_metadata(good, "1.2.3", ">=3.11")
        for data in (
            good.split(b"Requires-")[0],
            good.replace(b"3.11", b"3.12"),
            good + b"Requires-Python: >=3.11\n",
        ):
            with self.assertRaisesRegex(ValueError, "Requires-Python"):
                release.verify_metadata(data, "1.2.3", ">=3.11")
        for data in (good.replace(b"tracker", b"other"), good.replace(b"1.2.3", b"1.2.4")):
            with self.assertRaises(ValueError):
                release.verify_metadata(data, "1.2.3", ">=3.11")
        with tempfile.TemporaryDirectory() as tmp:
            for file in (
                "dailies_tracker-1.2.3.tar.gz",
                "dailies_tracker-1.2.3-py3-none-any.whl",
                "other.whl",
            ):
                Path(tmp, file).touch()
            with self.assertRaisesRegex(ValueError, "exactly one"):
                release.verify_dist(Path(tmp), "1.2.3", ">=3.11")

    def test_verify_exact_distribution_contents(self):
        stem = "dailies_tracker-1.2.3"
        metadata = b"Name: dailies-tracker\nVersion: 1.2.3\nRequires-Python: >=3.11\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dist = root / "dist"
            dist.mkdir()
            (root / "dailies").mkdir()
            member = ("dailies/__init__.py", b"original")
            (root / member[0]).write_bytes(member[1])

            def build(wheel_files, source_files, tar_format=tarfile.PAX_FORMAT):
                with zipfile.ZipFile(dist / (stem + "-py3-none-any.whl"), "w") as whl:
                    for name in ("WHEEL", "RECORD", "METADATA", "entry_points.txt", "licenses/LICENSE"):
                        whl.writestr(stem + ".dist-info/" + name, metadata)
                    with warnings.catch_warnings():
                        warnings.filterwarnings("ignore", "Duplicate name", UserWarning)
                        for name, data in wheel_files:
                            whl.writestr(name, data)
                with tarfile.open(dist / (stem + ".tar.gz"), "w:gz", format=tar_format) as archive:
                    files = [
                        (name, metadata)
                        for name in (
                            "PKG-INFO",
                            "pyproject.toml",
                            "pyproject.toml.orig",
                            "LICENSE",
                            "PYPI.md",
                        )
                    ]
                    for name, data in files + source_files:
                        entry = tarfile.TarInfo(stem + "/" + name)
                        entry.size = len(data)
                        archive.addfile(entry, io.BytesIO(data))

            build([member], [member])
            self.assertEqual(len(release.verify_dist(dist, "1.2.3", ">=3.11", root=root).splitlines()), 2)
            for bad in (
                [],
                [member, member],
                [member, ("dailies/obsolete.py", b"extra")],
                [(member[0], b"altered")],
            ):
                for pair in ((bad, [member]), ([member], bad)):
                    with self.subTest(pair=pair), self.assertRaises(ValueError):
                        build(*pair)
                        release.verify_dist(dist, "1.2.3", ">=3.11", root=root)

            build([member], [member], tarfile.GNU_FORMAT)
            with self.assertRaisesRegex(
                ValueError, "not in pax tar format: dailies_tracker-1.2.3/PKG-INFO"
            ):
                release.verify_dist(dist, "1.2.3", ">=3.11", root=root)

    def test_guide_tracks_current_release(self):

        from tools import reference, updates

        for version, status in [("0.3.0.dev0", "Preview"), ("0.3.0", "Released")]:
            with patch.dict(release.RELEASES[0], version=version, status=status):
                marker = "**Guide build · old** Keep this text."
                expected = f"**Guide build · {version} ({status.lower()})** Keep this text."
                self.assertEqual(reference.feature_guide(marker), expected)
                self.assertEqual(reference.feature_guide(expected), expected)
                for invalid in ("", marker + "\n" + marker):
                    with self.assertRaisesRegex(ValueError, "one guide build marker"):
                        reference.feature_guide(invalid)
                commands = reference.reference()
                self.assertIn(f"{version} ({status.lower()})", commands)
                for handbook in (False, True):
                    notes = updates.updates(handbook)
                    self.assertIn("back up your database", notes)
                    self.assertIn(f"## {version} · {status}", notes)
                    self.assertEqual("Before trying the preview" in notes, status == "Preview")
                    if status == "Released":
                        self.assertNotIn("preview", commands.split("## Get started")[0].lower())
                        self.assertIn("Before upgrading", notes)

    def test_invalid_project(self):
        for name, version in (("other", "1.2.3"), ("dailies-tracker", "01.2.3")):
            with (
                self.subTest(name=name, version=version),
                self.assertRaisesRegex(ValueError, "Expected dailies-tracker"),
            ):
                release.validate_version(dict(name=name, version=version), version, [])

    def test_command_verifies_checkout_and_appends_manifest_outputs(self):
        with patch("sys.argv", ["release"]), redirect_stdout(io.StringIO()) as output:
            runpy.run_path(release.__file__, run_name="__main__")
        self.assertIn(f"Verified dailies-tracker {release.__version__}", output.getvalue())
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp)
            actions = dist / "outputs"
            actions.write_text("earlier=value\n", encoding="utf-8")
            checksums = "a" * 64 + "  demo.whl\n"
            with (
                patch("sys.argv", ["release", "--dist", tmp, "--output", str(actions)]),
                patch.object(release, "verify_dist", return_value=checksums) as verify,
                redirect_stdout(io.StringIO()) as output,
            ):
                release.main()
            project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
            verify.assert_called_once_with(dist, release.__version__, project["requires-python"])
            self.assertEqual((dist / "SHA256SUMS").read_text(encoding="ascii"), checksums)
            self.assertTrue(output.getvalue().startswith(checksums))
            self.assertEqual(
                actions.read_text(encoding="utf-8"),
                f"earlier=value\nversion={release.__version__}\ntag_object=\n",
            )

    def test_command_checks_the_tag_and_the_finished_checkpoint(self):
        version = release.__version__
        with (
            patch("sys.argv", ["release", "--tag", "v" + version]),
            patch.object(release, "validate_version", return_value=version),
            patch.object(release, "check_tag", return_value="object") as tag,
            patch.object(release, "check_completed") as completed,
            redirect_stdout(io.StringIO()),
        ):
            release.main()
        tag.assert_called_once_with("v" + version)
        completed.assert_called_once_with()
