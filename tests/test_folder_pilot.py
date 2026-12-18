"""Offline two-folder pilot with real SQLCipher and disposable, simulated key custody."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

import yaml

from dailies import cli, team_batches, team_crypto, vault
from dailies.tracker import Error
from tools import installed_progress as progress


class MemoryProvider:
    """One simulated machine. Only the optional archive service can span machines."""

    def __init__(self, archives: dict[str, str] | None = None):
        self.services = {vault.SERVICE: {}, vault.SERVICE + ".backup": {} if archives is None else archives}

    def get_password(self, service: str, name: str) -> str | None:
        return self.services[service].get(name)

    def set_password(self, service: str, name: str, value: str) -> None:
        self.services[service][name] = value

    def delete_password(self, service: str, name: str) -> None:
        del self.services[service][name]


def invoke(workspace: Path, *args: str) -> str:
    """Match installed_progress.invoke's interface without invoking live hooks or the OS keyring."""
    home = str(workspace.parent)
    with (
        patch.dict(
            os.environ, HOME=home, USERPROFILE=home, DAILIES_DB=str(workspace), DAILIES_UPDATE_CHECK="0"
        ),
        redirect_stdout(io.StringIO()) as output,
    ):
        try:
            code = cli.main(list(args))
        except Error as exc:
            raise subprocess.CalledProcessError(
                1, args[0], output=output.getvalue(), stderr=str(exc)
            ) from exc
        if code:
            raise AssertionError(f"{args[0]} returned {code}")
        return output.getvalue()


@unittest.skipUnless(find_spec("sqlcipher3"), "Install the SQLCipher test provider on CPython 3.13")
class FolderPilot(unittest.TestCase):
    def test_handoff_and_replacement(self):
        self.assertTrue(__debug__, "The exchange fixture needs Python assertions enabled")
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(chdir(root))
        self.enterContext(patch.dict(os.environ, {"DAILIES_USER": "Sam"}, clear=True))
        sender, reader = root / "sender", root / "reader"
        sender.mkdir(mode=0o700)
        reader.mkdir(mode=0o700)
        archives = {}
        workspace = reader / "local.vault"
        with patch.object(vault, "backend", return_value=MemoryProvider(archives)):
            invoke(workspace, "vault-create", str(workspace))
            public = json.loads(invoke(workspace, "team-keygen", str(reader / "reader.key"), "--json"))[
                "public_key"
            ]
            with patch.object(vault, "backend", return_value=MemoryProvider()):
                progress.publish(sender, sender / "sender.db", public, invoke)
                progress.publish_plan(sender, invoke, folder_only=True)

            # Only fixed synthetic batches, grant files and expected results cross the boundary.
            inbox = reader / "inbox"
            inbox.mkdir()
            for name in progress.VECTOR_FILES + progress.PLAN_FILES:
                shutil.copyfile(sender / "vector" / name, inbox / name)
            self.assertFalse((sender / "reader.key").exists())
            self.assertFalse((reader / "publisher.key").exists())
            unchanged = progress.verify(reader, workspace, inbox, invoke, sys.platform, plans=True)
            progress.verify_plan(reader, workspace, inbox, invoke, sys.platform, unchanged)
            checkpoint = json.loads(invoke(workspace, "grant-checkpoint", "--include-streams", "--json"))[
                "checkpoint"
            ]
            backup = reader / "latest.backup.vault"
            identity = json.loads(invoke(workspace, "backup", str(backup), "--json"))["backup_id"]

        replacement = root / "replacement"
        replacement.mkdir(mode=0o700)
        saved = replacement / "copy.backup.vault"
        shutil.copytree(backup, saved)
        fresh = replacement / "restored.vault"
        restore = (
            "restore",
            str(saved),
            "--backup-id",
            identity,
            "--grant-checkpoint",
            checkpoint,
            "--json",
        )
        with patch.object(vault, "backend", return_value=MemoryProvider()):
            for target, command in ((workspace, ("show", "APP-1", "--json")), (fresh, restore)):
                with self.assertRaises(subprocess.CalledProcessError) as refused:
                    invoke(target, *command)
                self.assertFalse(refused.exception.stdout)
                self.assertIn(
                    "locked" if target == workspace else "Encrypted copy failed", refused.exception.stderr
                )
                self.assertFalse(fresh.exists())

        # Remove the original synthetic files before trying with independent archive custody.
        shutil.rmtree(sender)
        shutil.rmtree(reader)
        with patch.object(vault, "backend", return_value=MemoryProvider(archives)):
            self.assertEqual(json.loads(invoke(fresh, *restore))["backup_id"], identity)
            self.assertEqual(
                json.loads(invoke(fresh, "grant-checkpoint", "--include-streams", "--json"))["checkpoint"],
                checkpoint,
            )
            self.assertEqual(
                json.loads(invoke(fresh, "show", "APP-1", "--json"))["title"], "Receiver owns this"
            )
            self.assertEqual(
                json.loads(invoke(fresh, "sharing", "status", "--json"))["publication"], "disabled"
            )

    def test_resume_on_replacement_recipient(self):
        """The publisher survives. Only the replacement should receive the next update."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(chdir(root))
        self.enterContext(patch.dict(os.environ, {"DAILIES_USER": "Sam"}, clear=True))
        archives = {}
        publisher = MemoryProvider()

        def custody(role):
            provider = publisher if role == "publisher" else MemoryProvider(archives)
            return patch.object(vault, "backend", return_value=provider)

        self.exercise_replacement(root, invoke, custody)

    def exercise_replacement(self, root, invoke, custody):
        sender, lost, replacement = (root / name for name in ("sender", "lost", "replacement"))
        for folder in (sender, lost, replacement):
            folder.mkdir(mode=0o700)
        db = sender / "publisher.db"
        original = lost / "original.vault"
        restored = replacement / "restored.vault"
        old_key = lost / "reader.key"
        new_key = replacement / "reader.key"

        def read(workspace, *args):
            return json.loads(invoke(workspace, *map(str, args), "--json"))

        with custody("original"):
            invoke(original, "vault-create", str(original))
            public = read(original, "team-keygen", old_key)["public_key"]
            with custody("publisher"):
                progress.publish(sender, db, public, invoke)
            invoke(original, "plan", "APP-1", "Receiver owns this", "--project", "Local")
            incoming = lost / "incoming"
            incoming.mkdir()
            old_reviewed = lost / "reviewed.yaml"
            shutil.copyfile(sender / "grant.yaml", old_reviewed)
            receive_old = [
                "team-receive",
                "--grant",
                old_reviewed,
                "--recipient-key",
                old_key,
                "--folder",
                incoming,
            ]
            streams = ["grant-checkpoint", "--include-streams"]
            incomplete = lost / "incomplete.backup.vault"
            for number, expected in ((3, [[1, 2]]), (1, [[2, 2]]), (2, [])):
                shutil.copyfile(
                    sender / "vector" / f"batch-{number}.json", incoming / f"progress-{number}.json"
                )
                receipt = read(original, *receive_old)
                if expected:
                    self.assertEqual(receipt["status"], "gap")
                    self.assertEqual(receipt["missing_ranges"], expected)
                    self.assertFalse(receipt["rescan_first"])
                    if number == 1:
                        self.assertEqual(receipt["cursor"], 1)
                        gap_checkpoint = read(original, *streams)["checkpoint"]
                        gap_counts = read(
                            original, "team-progress", "--grant", old_reviewed, "--recipient-key", old_key
                        )["counts"]
                        incomplete_id = read(original, "backup", incomplete)["backup_id"]
                else:
                    self.assertEqual((receipt["status"], receipt["cursor"]), ("current", 3))
                    self.assertNotIn("missing_ranges", receipt)
            # The grant is still current even though the older copy lacks batch 2.
            grants = read(original, "grant-checkpoint")["checkpoint"]
            identity = ["--backup-id", incomplete_id, "--grant-checkpoint"]
            control = read(incomplete, "storage-check", *identity, grants)
            self.assertTrue(control["backup_id_matches"] and control["grant_checkpoint_matches"])
            checkpoint = read(original, *streams)["checkpoint"]
            self.assertNotEqual(gap_checkpoint, checkpoint)
            with self.assertRaises(subprocess.CalledProcessError) as stale:
                read(incomplete, "storage-check", *identity, checkpoint)
            self.assertFalse(stale.exception.stdout)
            self.assertIn("independent grant checkpoint", stale.exception.stderr)
            rejected = replacement / "incomplete.vault"
            with self.assertRaises(subprocess.CalledProcessError) as stale:
                read(rejected, "restore", incomplete, *identity, checkpoint)
            self.assertFalse(stale.exception.stdout)
            self.assertIn("Encrypted copy failed", stale.exception.stderr)
            # Failed validation may leave private staging files, never a usable workspace.
            self.assertFalse(list(rejected.glob("*.cipher")))
            with self.assertRaises(subprocess.CalledProcessError) as locked:
                read(rejected, "show", "APP-1")
            self.assertFalse(locked.exception.stdout)
            self.assertIn("locked", locked.exception.stderr)
            # Positive control only. Never fall back to an older checkpoint in recovery.
            baseline = lost / "gap-control.vault"
            read(baseline, "restore", incomplete, *identity, gap_checkpoint)
            self.assertEqual(read(baseline, *streams)["checkpoint"], gap_checkpoint)
            gap_progress = read(
                baseline, "team-progress", "--grant", old_reviewed, "--recipient-key", old_key
            )
            self.assertEqual(
                (gap_progress["status"], gap_progress["cursor"], gap_progress["missing"]), ("gap", 1, 2)
            )
            self.assertEqual(gap_progress["missing_ranges"], [[2, 2]])
            self.assertFalse(gap_progress["rescan_first"])
            self.assertEqual(gap_progress["counts"], gap_counts)
            archive = lost / "snapshot.backup.vault"
            backup = read(original, "backup", archive)["backup_id"]
            copy = replacement / "snapshot.backup.vault"
            shutil.copytree(archive, copy)

        old_grant = sender / "grant.yaml"
        prior = yaml.safe_load(old_grant.read_bytes())
        disabled = sender / "disabled.yaml"
        disabled.write_text(
            yaml.safe_dump(dict(prior, enabled=False, epoch=prior["epoch"] + 1)), encoding="utf-8"
        )
        signer = sender / "publisher.key"
        out = sender / "fresh"
        out.mkdir()
        with custody("publisher"):
            inventory = ["team-grant", "inventory", "--recipient-id", prior["recipient"]]
            active = read(db, *inventory, "--grant", old_grant)
            self.assertEqual(active["status"], "accounted")
            self.assertEqual(
                [(row["stream"], row["state"]) for row in active["items"]], [(prior["stream"], "enabled")]
            )
            before_loss = sender / "before-loss.db"
            read(db, "backup", before_loss)
            suspend = ["team-suspend", "--previous", old_grant, "--grant", disabled]
            token = read(db, *suspend)["confirmation"]
            self.assertTrue(read(db, *suspend, "--confirm", token)["changed"])
            outdated = read(db, *inventory, "--grant", old_grant)
            self.assertEqual(
                (outdated["status"], outdated["unaccounted"], outdated["items"]), ("review", 1, [])
            )
            stale = [
                "team-send",
                "--grant",
                old_grant,
                "--signing-key",
                signer,
                "--recipients",
                sender / "recipients.yaml",
                "--folder",
                out,
            ]
            for args in [("--issue", "APP-1"), ("--replay", "1")]:
                with self.assertRaises(subprocess.CalledProcessError) as error:
                    read(db, *stale, *args)
                self.assertIn("Stale", error.exception.stderr)
                self.assertFalse(error.exception.stdout)
            deny = ["team-grant", "block-recipient", "--recipient-id", prior["recipient"]]
            confirmation = read(db, *deny)["confirmation"]
            self.assertTrue(read(db, *deny, "--confirm", confirmation)["changed"])
            self.assertTrue(read(db, *inventory, "--grant", disabled)["recipient_blocked"])
            records = sender / "blocks.txt"
            pin = read(db, "grant-checkpoint", "--include-outbox", "--save-blocks", records)["checkpoint"]
            recovered = sender / "recovered.db"
            repair = ["restore", before_loss, "--grant-checkpoint", pin, "--disabled-grant", disabled]
            with self.assertRaises(subprocess.CalledProcessError):
                read(recovered, *repair)
            self.assertFalse(recovered.exists())
            read(recovered, *repair, "--recipient-blocks", records)
            self.assertTrue(read(recovered, "sharing", "status")["pauses"])
            decisions = read(recovered, *inventory, "--grant", disabled)
            self.assertTrue(decisions["recipient_blocked"])
            self.assertEqual(decisions["items"], read(db, *inventory, "--grant", disabled)["items"])
            later = sender / "later.yaml"
            later.write_text(yaml.safe_dump(dict(prior, epoch=prior["epoch"] + 2)), encoding="utf-8")
            with self.assertRaises(subprocess.CalledProcessError) as error:
                read(db, "team-send", "--grant", later, *stale[3:], "--issue", "APP-1")
            self.assertIn("key blocked", error.exception.stderr)
            self.assertFalse(error.exception.stdout)
            self.assertEqual(list(out.iterdir()), [])

        with custody("replacement"):
            with self.assertRaises(subprocess.CalledProcessError) as locked:
                read(original, "show", "APP-1")
            self.assertFalse(locked.exception.stdout)
            self.assertIn("Protected workspace locked", locked.exception.stderr)
            read(restored, "restore", copy, "--backup-id", backup, "--grant-checkpoint", checkpoint)
            self.assertEqual(read(restored, *streams)["checkpoint"], checkpoint)
            self.assertFalse(new_key.exists())
            public = read(restored, "team-keygen", new_key)["public_key"]
            with custody("publisher"):
                audience = sender / "replacement.yaml"
                audience.write_text(json.dumps([public]), encoding="utf-8")
                grant = sender / "fresh.yaml"
                keys = ["--signing-key", signer, "--recipients", audience]
                expiry = (datetime.now(timezone.utc) + timedelta(days=2)).date().isoformat()
                prepared = read(
                    db,
                    "team-grant",
                    "prepare",
                    "--project",
                    "Portal",
                    "--exchange",
                    "pilot",
                    *keys,
                    "--expires",
                    expiry,
                    "--output",
                    grant,
                )
            reviewed = replacement / "reviewed.yaml"
            shutil.copyfile(grant, reviewed)
            receive = ["--grant", reviewed, "--recipient-key", new_key]
            checked = read(restored, "team-grant", "check", *receive, "--expect", prepared["digest"])
            self.assertEqual(checked["status"], "matched")
            with custody("publisher"):
                invoke(db, "add", "APP-1", "Fresh work")
                sent = read(db, "team-send", "--grant", grant, *keys, "--folder", out, "--issue", "APP-1")
                partial = read(db, *inventory, "--grant", disabled)
                self.assertEqual((partial["status"], partial["unaccounted"]), ("review", 1))
                complete = read(db, *inventory, "--grant", disabled, "--grant", grant)
                self.assertEqual(
                    (complete["status"], complete["recorded"], complete["other_streams"]),
                    ("accounted", 2, 1),
                )
                self.assertEqual(
                    [(row["stream"], row["state"]) for row in complete["items"]],
                    [(prior["stream"], "suspended")],
                )
                with self.assertRaises(subprocess.CalledProcessError) as replay:
                    read(db, *stale, "--replay", "1")
                self.assertIn("key blocked", replay.exception.stderr)
                self.assertFalse(replay.exception.stdout)
                self.assertEqual(list(out.iterdir()), [Path(sent["file"])])
            inbox = replacement / "inbox"
            inbox.mkdir()
            fresh = inbox / "progress-1.json"
            shutil.copyfile(sent["file"], fresh)
            for expected in (1, 0):
                receipt = read(restored, "team-receive", *receive, "--folder", inbox)
                self.assertEqual(
                    (receipt["status"], receipt["cursor"], receipt["advanced"]), ("current", 1, expected)
                )
                counts = read(restored, "team-progress", *receive)["counts"]
                self.assertEqual((counts["done"], counts["total"]), (1, 2))
            self.assertEqual(read(restored, "show", "APP-1")["title"], "Receiver owns this")
            self.assertEqual(read(restored, "sharing", "status")["publication"], "disabled")
            self.assertNotEqual(read(restored, "grant-checkpoint")["checkpoint"], grants)
            self.assertNotEqual(read(restored, *streams)["checkpoint"], checkpoint)

        # Inspect both synthetic envelopes independently. Neither device receives the other's key.
        for path, authority, excluded in (
            (fresh, yaml.safe_load(reviewed.read_bytes()), old_key),
            (sender / "vector" / "batch-1.json", prior, new_key),
        ):
            envelope, header = team_batches.verified_envelope(path.read_bytes(), authority)
            self.assertIsNone(
                team_crypto.open_bundle(
                    envelope, header, team_crypto.recipient_key(excluded), team_batches.MAX_BATCH
                )
            )
