"""Local issue file evidence."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli, web
from dailies.storage import Store
from dailies.tracker import Error


class Attachments(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "db"
        self.enterContext(
            patch.dict(
                os.environ, HOME=str(self.path.parent), DAILIES_DB=str(self.path), DAILIES_SESSION=""
            )
        )

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(args))
        return out.getvalue()

    def test_incomplete_export_and_racing_edit(self):
        self.command("plan", "A", "Example")
        source = self.path.parent / "source.bin"
        source.write_bytes(b"complete")
        self.command("attach", "A", "--add", str(source))
        (item,) = json.loads(self.command("attach", "A", "--json"))
        target = self.path.parent / "review.bin"
        args = ("attach", "A", "--get", item["id"], "--output", str(target))
        with self.assertRaises(Error):
            self.command(*args[:-1], str(target) + os.sep)
        link = os.link

        def race(staged, output):
            self.assertFalse(target.exists())
            self.assertEqual(Path(staged).read_bytes(), b"complete")
            target.write_bytes(b"local edit")
            link(staged, output)

        with patch("os.link", side_effect=OSError("unsupported")), self.assertRaises(OSError):
            self.command(*args)
        self.assertFalse(target.exists())
        before = set(self.path.parent.iterdir())
        with patch("os.link", side_effect=race), self.assertRaises(FileExistsError):
            self.command(*args)
        self.assertEqual(target.read_bytes(), b"local edit")
        self.assertEqual(set(self.path.parent.iterdir()), before | {target})

    def test_files(self):
        self.command("plan", "A", "Example")
        self.command("plan", "B", "Other")
        sample = self.path.parent / "screen.png"
        sample.write_bytes(b"example image")
        self.command("attach", "A", "--add", str(sample))
        self.assertIn("screen.png", self.command("show", "A"))
        self.assertIn("screen.png", self.command("attach", "A"))
        (item,) = json.loads(self.command("attach", "A", "--json"))
        uid = item["id"]
        self.assertEqual(
            web.view(self.path, "view=work&key=A", None, True)[2]["issue"]["attachments"], [item]
        )
        self.assertNotIn(sample.name, self.command("timeline", "A", "--json"))
        copy = self.path.parent / "copy.png"
        args = ("--get", uid, "--output", str(copy))
        with self.assertRaises(Error):
            self.command("attach", "B", *args)
        self.command("attach", "A", *args)
        self.assertEqual(copy.read_bytes(), sample.read_bytes())
        with self.assertRaises(FileExistsError):
            self.command("attach", "A", *args)
        store = Store(self.path)
        self.addCleanup(store.db.close)
        self.assertIn("1 revision checked", self.command("attach", "A", "--verify"))
        with store.db:
            store.db.execute("UPDATE attachments SET digest='changed'")
        self.assertIn("Unavailable", self.command("show", "A"))
        self.assertIn("Unavailable", self.command("attach", "A"))
        self.assertIn("Check backup", self.command("attach", "A", "--verify"))
        report = json.loads(self.command("attach", "A", "--verify", "--json"))
        self.assertEqual(report["unavailable_or_changed"], [uid])
        self.assertEqual(report["unreferenced_payloads"], 1)
        with self.assertRaises(Error):
            self.command("attach", "A", *args)
        with self.assertRaises(Error):
            self.command("attach", "B", "--remove", uid)
        self.command("attach", "A", "--remove", uid)
        self.assertEqual(json.loads(self.command("attach", "A", "--json")), [])

    def test_invalid(self):
        self.command("plan", "A", "Example")
        sample = self.path.parent / "zero"
        sample.touch()
        for options in [
            ("--add", str(sample)),
            ("--add", str(sample.parent)),
            ("--get", "id"),
            ("--remove", "bad", "--output", "file"),
        ]:
            with self.assertRaises(Error):
                self.command("attach", "A", *options)

    def revision(self, body, *opts):
        sample = self.path.parent / "report.txt"
        sample.write_bytes(body)
        return json.loads(self.command("attach", "A", "--add", str(sample), *opts, "--json"))["payload"][
            "attachment"
        ]

    def test_history(self):
        self.command("plan", "A", "Example")
        first = self.revision(b"one")
        self.command("attach", "A", "--pin", first, "--reason", "Initial review")
        current = self.revision(b"two", "--base", first)
        peer = self.revision(b"three", "--base", first)
        self.assertIn("candidate", self.command("attach", "A"))
        self.assertIn("pinned", self.command("show", "A"))
        diff = json.loads(self.command("attach", "A", "--compare", current, peer, "--json"))
        self.assertIn("+three", diff["diff"])
        self.assertIn("-two", self.command("attach", "A", "--compare", current, peer))
        head = self.revision(
            b"combined", "--base", current, "--resolve", peer, "--reason", "Accepted both edits"
        )
        for opts in [
            ("--remove", first),
            ("--remove", head),
            ("--restore", first, "--base", current, "--reason", "stale"),
            ("--restore", first),
            ("--pin", first, "--reason", "again"),
            ("--restore", first, "--base", head, "--resolve", peer, "--reason", "again"),
        ]:
            with self.assertRaises(Error):
                self.command("attach", "A", *opts)
        self.command("attach", "A", "--restore", first, "--base", head, "--reason", "Revert change")
        restored, merged, resolved, prior, original = json.loads(self.command("attach", "A", "--json"))
        self.assertEqual(restored["status"], "current")
        self.assertEqual(restored["copied_from"], first)
        self.assertNotIn("pin", restored)
        self.assertEqual(original["pin"]["reason"], "Initial review")
        self.assertEqual(merged["parents"], [current, peer])
        self.assertEqual(merged["status"], "previous")
        self.assertEqual(resolved["status"], "resolved")
        self.assertEqual(prior["status"], "previous")
        self.assertEqual(original["sha256"], restored["sha256"])
        self.assertNotEqual(original["id"], restored["id"])

    def test_legacy_and_comparison(self):
        self.command("plan", "A", "Example")
        first = self.revision(b"same")
        store = Store(self.path)
        self.addCleanup(store.db.close)
        with store.db:
            store.db.execute("DROP TABLE file_versions")
        self.assertIn(first, self.command("attach", "A"))
        other = self.revision(b"same", "--base", first)

        def compare(i, j):
            return self.command("attach", "A", "--compare", i, j)

        self.assertIn("Identical content", compare(first, other))
        eol = self.revision(b"same\n", "--base", other)
        self.assertIn("Line endings differ", compare(first, eol))
        binary = self.revision(b"\x00\xff", "--base", eol)
        self.assertIn("Metadata only", compare(first, binary))
        large = self.revision(b"a" * 17000, "--base", binary)
        self.assertIn("Metadata only", compare(first, large))
        alien = self.revision(b"unrelated")
        with self.assertRaises(Error):
            compare(first, alien)
        with self.assertRaises(Error):
            self.command("attach", "A", "--restore", alien, "--base", large, "--reason", "Wrong file")
        self.assertIn("current", self.command("attach", "A"))

    def test_competing_revisions(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing

        self.command("plan", "A", "Example")
        base = self.revision(b"v1")

        def submit(author):
            file = self.path.parent / author
            file.write_text(author)
            store = Store(self.path)
            with closing(store.db):
                return store.write("A", "attach", author, add=str(file), base=base)[0]["payload"]["action"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(submit, ["Sam", "Maya"]), ["candidate", "revised"])
        entries = json.loads(self.command("attach", "A", "--json"))
        self.assertEqual(sum(i["status"] == "current" for i in entries), 1)
        candidate, head, _ = entries
        self.command(
            "attach",
            "A",
            "--restore",
            candidate["id"],
            "--resolve",
            candidate["id"],
            "--base",
            head["id"],
            "--reason",
            "Keep other copy",
        )
        self.assertEqual(
            json.loads(self.command("attach", "A", "--json"))[0]["sha256"], candidate["sha256"]
        )

    def test_space_failure_rolls_back_history(self):
        self.command("plan", "A", "Example")
        base = self.revision(b"reviewed")
        current = self.revision(b"changed", "--base", base)
        candidate = self.revision(b"sibling", "--base", base)
        before = self.command("attach", "A", "--json")
        events = self.command("timeline", "A", "--json")
        with patch("dailies.file_limits.shutil.disk_usage") as disk:
            disk.return_value.free = 2 * 1024**2
            with self.assertRaisesRegex(Error, "Insufficient"):
                self.command(
                    "attach",
                    "A",
                    "--restore",
                    candidate,
                    "--base",
                    current,
                    "--resolve",
                    candidate,
                    "--reason",
                    "Retry later",
                    "--reserve-mib",
                    "5",
                )
        self.assertEqual(before, self.command("attach", "A", "--json"))
        self.assertEqual(events, self.command("timeline", "A", "--json"))
        with self.assertRaises(Error):
            self.revision(b"invalid", "--reserve-mib", "-1")

    def test_memory_store(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        store.write("A", "plan", "Sam", title="Test")
        sample = self.path.parent / "sample.txt"
        sample.write_text("demo")
        store.write("A", "attach", "Sam", add=str(sample))

    def test_reuse_and_last_reference(self):
        self.command("plan", "A", "Example")
        self.command("plan", "B", "Independent")
        left = self.revision(b"identical")
        right = self.revision(b"identical")
        self.assertNotEqual(left, right)
        self.assertIn("9 saved", self.command("attach", "A", "--usage"))
        self.command("attach", "B", "--add", str(self.path.parent / "report.txt"))
        store = Store(self.path)
        self.addCleanup(store.db.close)

        def count():
            return store.db.execute("SELECT count(*) FROM file_blobs").fetchone()[0]

        self.assertEqual(count(), 2)
        self.command("attach", "A", "--remove", left)
        output = self.path.parent / "copy"
        self.command("attach", "A", "--get", right, "--output", str(output))
        self.assertEqual(output.read_bytes(), b"identical")
        self.assertEqual(count(), 2)
        self.command("attach", "A", "--remove", right)
        self.assertEqual(count(), 1)
        self.assertEqual(json.loads(self.command("attach", "B", "--usage", "--json"))["stored_bytes"], 9)
        with store.db:
            store.db.execute("UPDATE file_blobs SET content=?", (b"damaged",))
        with self.assertRaisesRegex(Error, "changed"):
            self.command("attach", "B", "--add", str(self.path.parent / "report.txt"))

    def test_old_inline_and_restore_savings(self):
        self.command("plan", "A", "Example")
        store = Store(self.path)
        self.addCleanup(store.db.close)
        import hashlib

        from dailies import artifacts

        with store.db:
            artifacts.ensure_table(store.db)
            store.db.execute(
                "INSERT INTO attachments VALUES('old','A','old.txt',?,?)",
                (hashlib.sha256(b"old").hexdigest(), b"old"),
            )
        output = self.path.parent / "copy"
        self.command("attach", "A", "--get", "old", "--output", str(output))
        self.assertEqual(output.read_bytes(), b"old")
        self.assertIn("1 revision checked", self.command("attach", "A", "--verify"))
        original = self.revision(b"latest", "--base", "old")
        updated = self.revision(b"new", "--base", original)
        self.command("attach", "A", "--restore", original, "--base", updated, "--reason", "Restore")
        report = json.loads(self.command("attach", "A", "--usage", "--json"))
        self.assertEqual(report, dict(logical_bytes=18, stored_bytes=12, saved_bytes=6, revisions=4))

    def test_limits_and_dry_run(self):
        config = self.path.parent / "limits.yaml"
        config.write_text("""version: 1
teams:
  web:
    revision: '1'
    stages: [review]
    attachments: {max_file_mib: 1, max_issue_mib: 1, max_revisions: 3, warn_percent: 60}
""")
        self.command("plan", "A", "Test", "--config", str(config), "--team", "web")
        file = self.path.parent / "item"
        file.write_bytes(b"x" * (1024**2))
        before = self.command("timeline", "A", "--json")
        self.assertIn("Would add 1,048,576", self.command("attach", "A", "--check", str(file)))
        self.assertEqual(before, self.command("timeline", "A", "--json"))
        self.command("attach", "A", "--add", str(file))
        self.assertIn("Near limit", self.command("attach", "A", "--limits"))
        self.assertEqual(
            json.loads(self.command("attach", "A", "--check", str(file), "--json"))["estimate"][
                "additional_bytes"
            ],
            0,
        )
        info = web.view(self.path, "view=work&key=A", None, True)[2]["issue"]["file_limits"]
        self.assertTrue(info["warning"])
        self.assertEqual(info["source"], "Plan")
        self.assertEqual(info["max_revisions"], 3)
        file.write_bytes(b"extra")
        with self.assertRaisesRegex(Error, "Issue storage"):
            self.command("attach", "A", "--add", str(file))
        file.write_bytes(b"z" * (1024**2 + 1))
        with self.assertRaisesRegex(Error, "size limit"):
            self.command("attach", "A", "--check", str(file))

    def test_two_writers_last_slot(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing

        store = Store(self.path)
        self.addCleanup(store.db.close)
        store.write(
            "A",
            "plan",
            "Sam",
            title="Final slot",
            profile={"stages": ["test"], "attachments": {"max_revisions": 1}},
        )
        sample = self.path.parent / "sample"
        sample.write_text("Evidence")

        def submit(name):
            s = Store(self.path)
            with closing(s.db):
                try:
                    s.write("A", "attach", name, add=str(sample))
                except Error as e:
                    self.assertIn("Revision limit", str(e))
                    return False
                return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(submit, ["Sam", "Maya"])), 1)
