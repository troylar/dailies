"""Read pinned documents without activating them."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli
from dailies.tracker import Error


class Kits(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ, HOME=str(self.root), DAILIES_DB=str(self.root / "db"), DAILIES_SESSION=""
            )
        )
        self.cmd("plan", "A", "Release", "--project", "Store")
        self.guide = self.save("guide.md", b"First line\r\nSecond line")
        self.entry = dict(type="guide", revision=self.guide["id"], sha256=self.guide["sha256"])

    def cmd(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(args))
        return out.getvalue()

    def save(self, name, body):
        path = self.root / name
        path.write_bytes(body)
        self.cmd("attach", "A", "--add", str(path))
        item = json.loads(self.cmd("attach", "A", "--json"))[0]
        self.cmd("attach", "A", "--pin", item["id"], "--reason", "Test")
        return item

    def manifest(self, **changes):
        fields = dict(project="Store", expires="2099-01-01", resources=dict(start=self.entry))
        fields.update(changes)
        return self.save(
            "kit.yaml",
            (
                "version: 1\nproject: "
                + fields["project"]
                + "\nexpires: "
                + fields["expires"]
                + "\nresources: "
                + json.dumps(fields["resources"])
            ).encode(),
        )["id"]

    def test_read_only(self):
        uid = self.manifest()
        before = self.cmd("timeline", "A", "--json")
        self.assertNotIn("First line", self.cmd("kit", "A", uid))
        self.assertIn("│ Second line", self.cmd("kit", "A", uid, "--preview", "start"))
        r = json.loads(self.cmd("kit", "A", uid, "--json"))
        self.assertEqual(r["resources"][0]["revision"], self.guide["id"])
        self.assertEqual(before, self.cmd("timeline", "A", "--json"))
        with self.assertRaisesRegex(Error, "Withdrawn"):
            self.cmd("kit", "A", uid, "--withdrawn", self.guide["sha256"])
        self.cmd("backup", str(self.root / "backup.db"))
        with patch.dict(os.environ, DAILIES_DB=str(self.root / "copy.db")):
            self.cmd("restore", str(self.root / "backup.db"))
            with self.assertRaisesRegex(Error, "Publication paused"):
                self.cmd("kit", "A", uid)
        self.assertIn("First line", self.cmd("kit", "A", uid, "--preview", "start"))

    def test_refusals(self):
        for options in [
            dict(project="Other"),
            dict(expires="2001-01-01"),
            dict(resources=dict(one=self.entry, two=self.entry)),
            dict(resources=dict(one=dict(self.entry, type="hook"))),
            dict(resources=dict(one=dict(self.entry, sha256="0" * 64))),
        ]:
            uid = self.manifest(**options)
            with self.assertRaises(Error):
                self.cmd("kit", "A", uid)
        for body in [b"\xff", b"version: [", b"\x00", b"version: 1\nversion: 2"]:
            uid = self.save("kit.yaml", body)["id"]
            with self.assertRaises(Error):
                self.cmd("kit", "A", uid)

    def test_portable_bundle_preserves_exact_pinned_bytes_without_workspace(self):
        uid = self.manifest()
        bundle = self.root / "bundle.json"
        receipt = json.loads(self.cmd("kit", "A", uid, "--export", str(bundle), "--json"))
        self.assertEqual(receipt["file"], str(bundle))
        self.assertNotIn("First line", json.dumps(receipt))
        data = json.loads(bundle.read_text())
        self.assertEqual(data["resources"][0]["text"], "First line\r\nSecond line")
        self.assertNotIn(self.guide["id"], bundle.read_text())
        with self.assertRaises(FileExistsError):
            self.cmd("kit", "A", uid, "--export", str(bundle))
        self.assertIn("Saved", self.cmd("kit", "A", uid, "--export", str(self.root / "second.json")))
        fresh = self.root / "fresh.db"
        with patch.dict(os.environ, DAILIES_DB=str(fresh)):
            args = ("kit-review", str(bundle), "--project", "Store", "--expect", receipt["bundle_digest"])
            self.assertNotIn("First line", self.cmd(*args))
            self.assertIn("│ Second line", self.cmd(*args, "--preview", "start"))
            result = json.loads(self.cmd(*args, "--json"))
            self.assertEqual(result["resources"][0]["sha256"], self.guide["sha256"])
            self.assertNotIn("text", result["resources"][0])
        self.assertFalse(fresh.exists())
        with self.assertRaisesRegex(Error, "preview separately"):
            self.cmd("kit", "A", uid, "--export", str(bundle), "--preview", "start")
        with self.assertRaisesRegex(Error, "new .json"):
            self.cmd("kit", "A", uid, "--export", str(self.root / "bundle.txt"))

    def test_review_rejects_mutated_or_withdrawn_bundles(self):
        bundle = self.root / "bundle.json"
        receipt = json.loads(self.cmd("kit", "A", self.manifest(), "--export", str(bundle), "--json"))
        args = ("kit-review", str(bundle), "--project", "Store")
        for digest in (receipt["bundle_digest"], receipt["manifest_sha256"], self.guide["sha256"]):
            with self.assertRaisesRegex(Error, "[Ww]ithdrawn"):
                self.cmd(*args, "--withdrawn", digest)
        with self.assertRaisesRegex(Error, "Unknown"):
            self.cmd(*args, "--preview", "missing")
        data = json.loads(bundle.read_text())
        item = data["resources"][0]
        for changed, message in (
            (dict(data, project="Elsewhere"), "project"),
            (dict(data, expires=12), "expiry"),
            (dict(data, expires="2000-01-01"), "expired"),
            (dict(data, resources=[dict(item, type="hook")]), "guides"),
            (dict(data, resources=[item, item]), "distinct"),
            (dict(data, resources=[dict(item, text="altered")]), "Changed"),
            (dict(data, resources=[dict(item, text="\ud800")]), "UTF-8"),
            (dict(data, resources=[dict(item, text="x" * 32769)]), "32 KiB"),
            (dict(data, resources=[]), "1–16"),
        ):
            bundle.write_text(json.dumps(changed))
            with self.assertRaisesRegex(Error, message):
                self.cmd(*args)
            with self.assertRaisesRegex(Error, "digest mismatch"):
                self.cmd(*args, "--expect", receipt["bundle_digest"])
        for body, message in (
            (b"{", "UTF-8"),
            (b'{"format":1,"format":2}', "UTF-8"),
            (b" " * (2 * 1024 * 1024 + 1), "2 MiB"),
        ):
            bundle.write_bytes(body)
            with self.assertRaisesRegex(Error, message):
                self.cmd(*args)

    def signing_fixture(self):
        from dailies import rollouts

        key = self.root / "publisher.key"
        public = rollouts.generate(key)["public_key"]
        bundle = self.root / "signed.json"
        receipt = json.loads(
            self.cmd(
                "kit", "A", self.manifest(), "--export", str(bundle), "--signing-key", str(key), "--json"
            )
        )
        return key, public, bundle, receipt

    def test_signed_kit_verification_and_tampering(self):
        from dailies import rollouts

        _, public, bundle, receipt = self.signing_fixture()
        args = ("kit-review", str(bundle), "--project", "Store")
        with self.assertRaisesRegex(Error, "trusted Ed25519"):
            self.cmd(*args)
        other = rollouts.generate(self.root / "other.key")["public_key"]
        with self.assertRaisesRegex(Error, "verification failed"):
            self.cmd(*args, "--trust", other)
        result = json.loads(
            self.cmd(*args, "--trust", public, "--expect", receipt["bundle_digest"], "--json")
        )
        self.assertEqual(result["signer_digest"], receipt["signer_digest"])
        self.assertIn("Signing key SHA-256", self.cmd(*args, "--trust", public))
        with self.assertRaisesRegex(Error, "Withdrawn kit signing"):
            self.cmd(*args, "--trust", public, "--withdrawn", receipt["signer_digest"])
        data = json.loads(bundle.read_text())
        bundle.write_text(json.dumps(data["bundle"]))
        with self.assertRaisesRegex(Error, "requires a signed kit"):
            self.cmd(*args, "--trust", public)
        data["bundle"]["project"] = "Elsewhere"
        bundle.write_text(json.dumps(data))
        with self.assertRaisesRegex(Error, "verification failed"):
            self.cmd(*args, "--trust", public)
        data["signature"] = "wrong"
        bundle.write_text(json.dumps(data))
        with self.assertRaisesRegex(Error, "signature envelope"):
            self.cmd(*args, "--trust", public)

    def test_key_file_must_be_private_and_exact(self):
        from dailies import kits

        key = self.root / "key"
        key.touch(mode=0o600)
        args = ("kit", "A", self.manifest(), "--signing-key", str(key))
        with self.assertRaisesRegex(Error, "with --export"):
            self.cmd(*args)
        with self.assertRaisesRegex(Error, "Invalid Ed25519"):
            kits.sealing_key(key)
        with patch.object(kits.os, "getuid", None), self.assertRaisesRegex(Error, "POSIX"):
            kits.sealing_key(key)
        key.chmod(0o644)
        with self.assertRaisesRegex(Error, "owner-only"):
            kits.sealing_key(key)
        key.chmod(0o600)
        stranger = self.root / "replacement"
        stranger.touch(mode=0o600)
        replacement = stranger.stat()
        with (
            patch.object(kits.os, "fstat", return_value=replacement),
            self.assertRaisesRegex(Error, "owner-only"),
        ):
            kits.sealing_key(key)

    def test_same_revision_roster_pin(self):
        from hashlib import sha256

        from dailies import rollouts

        _, publisher, bundle, receipt = self.signing_fixture()
        authority = self.root / "authority.key"
        public = rollouts.generate(authority)["public_key"]
        source = self.root / "team.yaml"
        first, other = self.root / "first.json", self.root / "other.json"
        spec = dict(project="Store", revision=2, expires="2090-10-21", publishers=[publisher], withdrawn=[])
        sign = ("kit-roster", str(source), "--signing-key", str(authority), "--output")
        review = (
            "kit-review",
            str(bundle),
            "--project",
            "Store",
            "--trust",
            publisher,
            "--expect",
            receipt["bundle_digest"],
            "--preview",
            "start",
        )
        options = ("--authority", public, "--checkpoint", "2", "--roster")
        store = self.root / "absent.db"
        with patch.dict(os.environ, DAILIES_DB=str(store)):
            source.write_text(json.dumps(spec))
            signed = json.loads(self.cmd(*sign, str(first), "--json"))
            digest = sha256(first.read_bytes()).hexdigest()
            self.assertEqual(signed["roster_sha256"], digest)
            pin = ("--expect-roster", digest)
            args = (*review, *options, str(first))
            checked = json.loads(self.cmd(*args, *pin, "--json"))
            self.assertIs(checked["roster_pinned"], True)
            self.assertEqual(checked["roster_sha256"], digest)
            self.assertIn("First line", checked["text"])
            self.assertIn("Roster SHA-256 " + digest + " (matched)", self.cmd(*args, *pin))
            spec["publishers"].append(rollouts.generate(self.root / "additional.key")["public_key"])
            source.write_text(json.dumps(spec))
            other_hash = self.cmd(*sign, str(other))
            self.assertIn(sha256(other.read_bytes()).hexdigest(), other_hash)
            alternative = (*review, *options, str(other))
            self.assertIs(json.loads(self.cmd(*alternative, "--json"))["roster_pinned"], False)
            self.assertIn("(not pinned)", self.cmd(*alternative))
            for command, message in (
                ((*alternative, *pin), "roster digest mismatch"),
                ((*review, *pin), "with --roster"),
                ((*args, "--expect-roster", ""), "roster digest mismatch"),
                ((*args, "--expect-roster", "bad"), "roster digest mismatch"),
                ((*args, *pin, "--withdrawn", receipt["bundle_digest"]), "Withdrawn kit bundle"),
                ((*args, *pin, "--checkpoint", "3"), "checkpoint"),
                ((*args, *pin, "--authority", publisher), "verification failed"),
            ):
                with self.subTest(message=message), redirect_stdout(io.StringIO()) as output:
                    with self.assertRaisesRegex(Error, message):
                        cli.main(list(command))
                    self.assertEqual(output.getvalue(), "")
            self.assertFalse(store.exists())

    def test_publisher_roster_offline_review(self):
        from dailies import rollouts

        _, publisher, bundle, receipt = self.signing_fixture()
        authority = self.root / "authority.key"
        authority_public = rollouts.generate(authority)["public_key"]
        source = self.root / "roster.yaml"
        roster = self.root / "roster.json"
        spec = dict(project="Store", revision=2, expires="2090-10-21", publishers=[publisher], withdrawn=[])
        issue = ("kit-roster", str(source), "--signing-key", str(authority))
        review = ("kit-review", str(bundle), "--project", "Store", "--trust", publisher)
        options = ("--roster", str(roster), "--authority", authority_public, "--checkpoint", "2")
        store = self.root / "empty.db"
        source.write_text(json.dumps(spec))
        with patch.dict(os.environ, DAILIES_DB=str(store)):
            summary = json.loads(self.cmd(*issue, "--output", str(roster), "--json"))
            self.assertEqual(summary["revision"], 2)
            result = json.loads(self.cmd(*review, *options, "--json"))
            self.assertEqual(result["roster_revision"], 2)
            self.assertIn("Kit roster revision 2", self.cmd(*review, *options))
            self.assertFalse(store.exists())
        with self.assertRaises(FileExistsError):
            self.cmd(*issue, "--output", str(roster))
        for args, message in (
            (options[:-2], "Supply --authority"),
            (options[-2:], "with --roster"),
            ((*options[:-1], "3"), "checkpoint"),
            ((*options, "--project", "Other"), "project mismatch"),
            ((*options, "--trust", authority_public), "outside"),
            ((*options, "--authority", publisher), "verification failed"),
            ((*options, "--withdrawn", receipt["bundle_digest"]), "Withdrawn kit bundle"),
        ):
            with self.subTest(args=args), self.assertRaisesRegex(Error, message):
                self.cmd(*review, *args)
        data = json.loads(roster.read_text())
        for changed, message in (
            (b"x", "JSON"),
            (b'{"roster":{},"roster":{}}', "JSON"),
            (b" " * 65537, "64 KiB"),
            (json.dumps(dict(data, signature=0)).encode(), "signature envelope"),
            (
                json.dumps(dict(data, roster=dict(data["roster"], revision=3))).encode(),
                "verification failed",
            ),
        ):
            roster.write_bytes(changed)
            with self.assertRaisesRegex(Error, message):
                self.cmd(*review, *options)
        for withdrawn, message in (
            ([receipt["signer_digest"]], "Withdrawn kit signing key"),
            ([self.guide["sha256"]], "withdrawn kit resource"),
        ):
            source.write_text(json.dumps(dict(spec, withdrawn=withdrawn)))
            roster.unlink()
            self.cmd(*issue, "--output", str(roster))
            with self.assertRaisesRegex(Error, message):
                self.cmd(*review, *options)
        source.write_text(json.dumps(dict(spec, publishers=[])))
        roster.unlink()
        self.cmd(*issue, "--output", str(roster))
        with self.assertRaisesRegex(Error, "outside"):
            self.cmd(*review, *options)

    def test_invalid_rosters_never_write_output(self):
        from dailies import rollouts

        authority = self.root / "authority.key"
        public = rollouts.generate(authority)["public_key"]
        source = self.root / "roster.yaml"
        roster = self.root / "roster.json"
        args = ("kit-roster", str(source), "--signing-key", str(authority))
        spec = dict(project="Store", revision=1, expires="2090-10-21", publishers=[], withdrawn=[])
        for changed, message in (
            (b"x: [", "YAML"),
            (b"[]", "mapping"),
            (json.dumps(dict(spec, format="x")).encode(), "mapping"),
            (json.dumps(dict(spec, revision=True)).encode(), "fields"),
            (json.dumps(dict(spec, publishers=["a" * 64] * 2)).encode(), "fields"),
            (json.dumps(dict(spec, withdrawn=["wrong"])).encode(), "fields"),
            (json.dumps(dict(spec, expires="2001-01-01")).encode(), "expired"),
            (json.dumps(dict(spec, expires="future")).encode(), "expiry"),
            (json.dumps(dict(spec, publishers=[public])).encode(), "separate"),
        ):
            source.write_bytes(changed)
            with self.assertRaisesRegex(Error, message):
                self.cmd(*args, "--output", str(roster))
            self.assertFalse(roster.exists())
        source.write_text(
            "project: Store\nrevision: 1\nexpires: 2090-10-21\npublishers: []\nwithdrawn: []\n"
        )
        with self.assertRaisesRegex(Error, "new .json"):
            self.cmd(*args, "--output", str(self.root / "roster.txt"))
        self.assertIn("Saved kit roster 1", self.cmd(*args, "--output", str(roster)))
