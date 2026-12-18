"""Encrypted progress streams use isolated, synthetic publisher and recipient data."""

import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from dailies import (
    cli,
    kits,
    recovery,
    rollouts,
    team,
    team_batches,
    team_checkpoints,
    team_crypto,
    team_progress,
    vault,
)
from dailies.storage import Store
from dailies.tracker import Error


class Batches(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(Store(self.root / "testing.db").db))
        self.private = self.root / "reader.key"
        identity = team_crypto.keygen(self.private)
        self.receiver = team_crypto.recipient_key(self.private)
        keys = self.root / "recipients.yaml"
        keys.write_text(json.dumps([identity["public_key"]]))
        self.keys = team_crypto.recipient_list(keys)
        signing = self.root / "publisher.key"
        public = rollouts.generate(signing)["public_key"]
        self.publisher = kits.sealing_key(signing)
        self.grant = dict(
            format=team_batches.FORMAT,
            exchange="pilot",
            source="a" * 8 + "-1111-2222-3333-444444444444",
            stream="b" * 8 + "-1111-2222-3333-444444444444",
            project="Portal",
            epoch=1,
            recipient=identity["recipient"],
            public_key=public,
            expires=2000000000,
            enabled=True,
        )
        self.one = self.batch(1, None)
        self.two = self.batch(2, self.one)
        self.three = self.batch(3, self.two)

    def batch(self, position, previous, **changes):
        row = dict(seq=position, project="Portal", key="P-9", done=position, total=10, at=1780000000)
        return dict(
            source=self.grant["source"],
            grant=team.digest(self.grant),
            revision=position,
            previous=team.digest(previous) if previous else None,
            events=[dict(row, **changes)],
        )

    def seal(self, doc):
        body = dict(format=team_batches.FORMAT, exchange="pilot", snapshot=doc)
        return team.encoded(team_crypto.seal(body, self.publisher, self.keys))

    def accept(self, doc):
        return team_batches.receive(self.db, self.grant, self.receiver, self.seal(doc))

    def test_backup_checkpoints_follow_the_copy_even_if_the_receiver_moves(self):
        source = self.root / "testing.db"
        backup = self.root / "saved.db"
        self.accept(self.one)
        expected = team_checkpoints.grant_checkpoint(self.db, include_streams=True)["checkpoint"]
        capture = recovery.backup_checkpoints

        def advance(staged):
            self.accept(self.two)
            return capture(staged)

        with patch.object(recovery, "backup_checkpoints", advance):
            saved = recovery.snapshot(source, backup, include_checkpoints=True)
        self.assertEqual(saved["grant_checkpoint"], expected)
        current = team_checkpoints.grant_checkpoint(self.db, include_streams=True)["checkpoint"]
        self.assertNotEqual(expected, current)
        with self.assertRaisesRegex(Error, "checkpoint mismatch"):
            recovery.snapshot(backup, self.root / "wrong.db", restore=True, grant_checkpoint=current)
        options = {key: value for key, value in saved.items() if key.endswith("_checkpoint")}
        self.assertEqual(
            set(options), {"grant_checkpoint", "retirement_checkpoint", "withdrawal_checkpoint"}
        )
        restored = self.root / "verified.db"
        recovery.snapshot(backup, restored, restore=True, **options)
        with closing(Store(restored).db) as db:
            self.assertEqual(team_progress.snapshot(db, self.grant, self.receiver[2], None)["cursor"], 1)

    def test_backup_checkpoint_failure_does_not_publish(self):
        source = self.root / "testing.db"
        backup = self.root / "failed.db"
        with patch.object(recovery.withdrawals, "receipts", side_effect=Error("receipt unavailable")):
            with self.assertRaisesRegex(Error, "receipt unavailable"):
                recovery.snapshot(source, backup, include_checkpoints=True)
            self.assertFalse(backup.exists())
            self.assertEqual(set(recovery.snapshot(source, backup)), {"file", "result"})
        with self.assertRaisesRegex(Error, "only during backup"):
            recovery.snapshot(backup, self.root / "unused.db", restore=True, include_checkpoints=True)

    def test_scan_rechecks_repaired_files_and_counts_every_copy(self):
        folder = self.root / "incoming"
        folder.mkdir()
        raw = self.seal(self.one)
        paths = [folder / f"progress-{i}.json" for i in range(4)]
        for path, data in zip(paths, (raw, raw, raw[:32], raw[:32]), strict=True):
            path.write_bytes(data)
        with patch.object(team_batches, "open_batch", wraps=team_batches.open_batch) as opened:
            self.assertEqual(team_batches.scan(folder, self.grant, self.receiver), ([self.one] * 2, 2))
            self.assertEqual(opened.call_count, 2)
            other = self.batch(1, None, done=0)
            paths[2].write_bytes(self.seal(other))
            paths[3].write_bytes(raw)
            docs, skipped = team_batches.scan(folder, self.grant, self.receiver)
            self.assertEqual(opened.call_count, 4)
            self.assertEqual(skipped, 0)
            self.assertCountEqual(docs, [self.one] * 3 + [other])
        with patch.object(team_batches, "MAX_SCAN_BYTES", len(raw) * 2):
            with self.assertRaisesRegex(Error, "Folder exceeds"):
                team_batches.scan(folder, self.grant, self.receiver)

    def test_dependency_lookup_is_bounded(self):
        self.accept(self.one)
        scope = team_batches.contract(self.grant)
        self.db.execute(
            "INSERT INTO events(feature,event) VALUES (?,?)",
            ("A", json.dumps(dict(dependency=True, payload={"dailies:api": "Review"}))),
        )
        self.db.executemany("INSERT INTO events(feature,event) VALUES ('A','{}')", [()] * 4000)
        self.db.executemany(
            "INSERT INTO progress_events VALUES(?,?,1,?)",
            ((scope, i, json.dumps({"key": f"other-{i}"})) for i in range(2, 4002)),
        )
        # A scan of either unrelated history exceeds this SQLite instruction budget.
        self.db.set_progress_handler(lambda: 1, 5000)
        try:
            result = team_progress.snapshot(
                self.db,
                self.grant,
                self.receiver[2],
                dependency=["A", "dailies:api", self.grant["stream"], "P-9"],
            )
        finally:
            self.db.set_progress_handler(None, 0)
        self.assertEqual(result["observation"]["seq"], 1)

    def test_dependency_reads_recorded_facts(self):
        store = Store(self.root / "testing.db")
        self.addCleanup(store.db.close)
        store.write("WEB-1", "plan", "Riley", title="Screen", project="Mobile", refs=[])
        store.write("WEB-1", "depends", "Riley", add="dailies:contract", condition="Confirm review")
        self.accept(self.one)
        self.accept(self.two)

        def compare(ref="dailies:contract"):
            return team_progress.snapshot(
                self.db,
                self.grant,
                self.receiver[2],
                dependency=["WEB-1", ref, self.grant["stream"], "P-9"],
            )

        self.db.execute("DROP INDEX progress_by_issue")
        self.db.execute("DROP INDEX dependency_events")
        with self.assertRaisesRegex(Error, "Run team-receive"):
            compare()
        self.db.commit()
        team_batches.receive(self.db, self.grant, self.receiver)
        self.db.execute("UPDATE progress_heads SET seq=1")
        self.assertEqual(compare()["observation"]["done"], 2)
        self.db.execute(
            "UPDATE summaries SET body=json_set(body,'$.dependencies',json(?)) WHERE feature='WEB-1'",
            (json.dumps({"dailies:other": "Invented"}),),
        )
        self.assertEqual(compare()["condition"], "Confirm review")
        with self.assertRaisesRegex(Error, "qualified dependency"):
            compare("dailies:other")
        self.db.commit()
        store.write("WEB-1", "depends", "Riley", remove="dailies:contract")
        with self.assertRaisesRegex(Error, "qualified dependency"):
            compare()

    def test_compare_dependency(self):
        store = Store(self.root / "testing.db")
        self.addCleanup(store.db.close)
        store.write("WEB-1", "plan", "Riley", title="Screen", project="Mobile", refs=[])
        store.write("WEB-1", "depends", "Riley", add="Demo/API#42", condition="Confirm contract")
        doc = self.batch(1, None, done=3, total=3)
        doc["events"] += [dict(doc["events"][0], seq=i, key=f"Other-{i}") for i in range(2, 62)]
        self.accept(doc)
        self.accept(doc)

        def compare(key="P-9", reference="demo/api#42", now=1780000000, stream=None):
            with patch("dailies.team_progress.time.time", return_value=now):
                return team_progress.snapshot(
                    self.db,
                    self.grant,
                    self.receiver[2],
                    dependency=["WEB-1", reference, stream or self.grant["stream"], key],
                )

        before = self.db.total_changes
        result = compare()
        self.assertEqual(result["schema"], "dailies.team-dependency.v1")
        self.assertEqual(result["association"], "operator")
        self.assertEqual(result["status"], "reported")
        self.assertEqual(result["target"], "https://github.com/demo/api/issues/42")
        self.assertEqual(result["condition"], "Confirm contract")
        self.assertEqual(result["observation"], dict(seq=1, at=1780000000, done=3, total=3))
        self.assertNotIn("Other-", json.dumps(result))
        self.assertNotIn("counts", result)
        self.assertEqual(compare(now=1780086400), result)
        self.assertEqual(compare(now=1780086401)["status"], "stale")
        self.assertEqual(compare(now=1779999999)["status"], "future")
        missing = compare("P-90")
        self.assertEqual(missing["status"], "missing")
        self.assertNotIn("observation", missing)
        with self.assertRaisesRegex(Error, "expected publisher"):
            compare(stream="another")
        for ref in ["local:WEB-1", "API-42", "demo/api#43"]:
            with self.assertRaisesRegex(Error, "qualified dependency"):
                compare(reference=ref)
        self.assertEqual(self.db.total_changes, before)
        second = self.batch(2, doc, seq=62, done=0, total=0)
        self.accept(second)
        empty = compare()
        self.assertEqual(empty["status"], "unplanned")
        self.assertEqual(empty["observation"]["seq"], 62)
        self.accept(self.batch(4, self.batch(3, second), seq=64))
        gap = compare()
        self.assertEqual(gap, dict(schema=team_progress.DEPENDENCY, status="gap", batch=3))
        self.accept(self.batch(2, doc, seq=63))
        self.assertEqual(compare(), dict(schema=team_progress.DEPENDENCY, status="conflict", batch=2))
        for item, expected in [
            (gap, "Review batch 3"),
            (missing, "No observation"),
            (empty, "No planned tasks"),
            (result, "3/3 tasks"),
        ]:
            with redirect_stdout(io.StringIO()) as output:
                team_progress.display(item, False)
            self.assertIn(expected, output.getvalue())
        self.grant["enabled"] = False
        self.assertEqual(compare(), dict(schema=team_progress.DEPENDENCY, status="suspended"))

    def test_progress_pages_and_prefix(self):
        def page(after=None):
            return team_progress.snapshot(self.db, self.grant, self.receiver[2], after)

        with self.assertRaisesRegex(Error, "team-receive"):
            page()
        self.accept(self.three)
        self.assertEqual(page()["missing"], 1)
        self.assertEqual(page()["items"], [])
        with redirect_stdout(io.StringIO()) as text:
            team_progress.display(page(), False)
        self.assertIn("Request batches 1–2", text.getvalue())
        self.accept(self.one)
        self.assertEqual(page()["counts"]["done"], 1)
        self.accept(self.two)
        self.assertEqual(page()["counts"], dict(issues=1, unplanned=0, done=3, total=10, left=7))
        self.accept(self.three)
        self.assertEqual(page()["counts"]["issues"], 1)
        self.accept(self.batch(2, self.one, done=0))
        result = page()
        self.assertEqual((result["cursor"], result["dispute"], result["counts"]["done"]), (1, 2, 1))
        with redirect_stdout(io.StringIO()) as text:
            team_progress.display(result, False)
        self.assertIn("Review batch 2", text.getvalue())
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0], 0)

    def test_latest_issue_and_stale_token(self):
        def page(after=None):
            return team_progress.snapshot(self.db, self.grant, self.receiver[2], after)

        doc = self.batch(1, None)
        doc["events"] = [
            dict(seq=i + 10, key=f"K{i}", project="Portal", at=1780000000, done=1, total=3)
            for i in range(60)
        ]
        doc["events"].append(dict(doc["events"][0], seq=80, key="Long" * 200, done=0, total=0))
        self.accept(doc)
        first = page()
        token = first["next_after"]
        second = page(token)
        self.assertEqual([len(first["items"]), len(second["items"])], [50, 11])
        self.assertIsNone(second["next_after"])
        self.assertEqual(
            [item["seq"] for item in first["items"] + second["items"]], [80, *range(69, 9, -1)]
        )
        self.assertEqual(second["counts"], dict(issues=61, unplanned=1, done=60, total=180, left=120))
        with redirect_stdout(io.StringIO()) as text:
            team_progress.display(first, False)
        self.assertIn("Continue with --after " + token, text.getvalue())
        self.accept(self.batch(2, doc, seq=1, key="K0", done=0))
        with self.assertRaisesRegex(Error, "Start again"):
            page(token)
        self.assertEqual(page()["counts"], first["counts"])
        self.assertEqual(page()["items"][0]["seq"], 80)
        self.db.execute("DROP TABLE progress_counts")
        self.db.execute("DROP TABLE progress_heads")
        with self.assertRaisesRegex(Error, "team-receive"):
            page()
        team_batches.receive(self.db, self.grant, self.receiver)
        self.assertEqual(page()["counts"], first["counts"])
        self.assertEqual(len(page()["items"]), 50)

    def test_repair_missing_heads(self):
        def read():
            return team_progress.snapshot(self.db, self.grant, self.receiver[2])

        self.accept(self.one)
        for statement in ("DROP TABLE progress_heads", "DELETE FROM progress_heads"):
            with self.db:
                self.db.execute(statement)
            with self.assertRaisesRegex(Error, "team-receive"):
                read()
            team_batches.receive(self.db, self.grant, self.receiver)
            self.assertEqual(read()["items"][0]["done"], 1)
        self.accept(self.two)
        self.assertEqual(read()["counts"], dict(issues=1, unplanned=0, done=2, total=10, left=8))

    def test_folder_gap_ranges_and_repair(self):
        folder = self.root / "incoming"
        folder.mkdir()
        batches = [None, self.one, self.two, self.three]
        for i in range(4, 8):
            batches.append(self.batch(i, batches[-1]))

        def scan(*positions):
            for i in positions:
                (folder / f"progress-{i}.json").write_bytes(self.seal(batches[i]))
            return team_batches.receive(self.db, self.grant, self.receiver, folder=folder)

        receipt = scan(7, 2, 5)
        self.assertEqual(receipt["missing_ranges"], [[1, 1], [3, 4], [6, 6]])
        self.assertFalse(receipt["rescan_first"])
        self.assertIn("Request batches 1, 3–4, 6", team_progress.gap_message(receipt))
        with (
            patch.object(team_batches, "command", return_value=receipt),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(
                cli.main(
                    ["team-receive", "--grant", "local", "--recipient-key", "key", "--folder", str(folder)]
                ),
                0,
            )
        self.assertIn("Request batches 1, 3–4, 6", out.getvalue())
        self.assertNotIn("[[1", out.getvalue())
        read = team_progress.snapshot(self.db, self.grant, self.receiver[2])
        self.assertEqual(read["missing_ranges"], receipt["missing_ranges"])
        self.assertEqual(read["items"], [])
        (folder / "progress-bad.json").write_bytes(b"bad")
        partial = scan(1)
        self.assertEqual(partial["cursor"], 2)
        self.assertEqual(partial["missing_ranges"], [[3, 4], [6, 6]])
        self.assertTrue(partial["rescan_first"])
        self.assertIn("rescan", team_progress.gap_message(partial))
        (folder / "progress-bad.json").unlink()
        self.assertEqual(scan(4)["missing_ranges"], [[3, 3], [6, 6]])
        self.assertIn("Request batch 6 ", team_progress.gap_message(scan(3)))
        complete = scan(6)
        self.assertEqual((complete["status"], complete["cursor"]), ("current", 7))
        self.assertNotIn("missing_ranges", complete)
        (folder / "progress-other.json").write_bytes(self.seal(self.batch(2, self.one, done=0)))
        conflict = scan()
        self.assertEqual(conflict["status"], "conflict")
        self.assertNotIn("missing_ranges", conflict)

    def test_held_watermark_stops_rescan_advice(self):
        folder = self.root / "incoming"
        folder.mkdir()
        batches = [None, self.one, self.two]
        for i in range(3, 67):
            batches.append(self.batch(i, batches[-1], done=min(i, 10)))

        def scan():
            return team_batches.receive(self.db, self.grant, self.receiver, folder=folder)

        def read():
            return team_progress.snapshot(self.db, self.grant, self.receiver[2])

        def put(i):
            (folder / f"progress-{i}.json").write_bytes(self.seal(batches[i]))

        put(66)
        first = scan()
        self.assertEqual((first["deferred"], first["missing"]), (1, 1))
        self.assertEqual(first["missing_ranges"], [])
        self.assertTrue(first["rescan_first"])
        with redirect_stdout(io.StringIO()) as text:
            team_progress.display(read(), False)
        self.assertIn("Next batch needed: 1", text.getvalue())
        self.assertIn("rescan", text.getvalue())
        self.assertNotIn("Request batch", text.getvalue())
        self.assertNotIn("66", text.getvalue())
        self.assertEqual(read()["missing"], 1)
        self.assertEqual(read()["missing_ranges"], [])
        put(1)
        put(2)
        for _ in range(2):
            held = scan()
            self.assertEqual((held["cursor"], held["skipped"], held["deferred"]), (2, 0, 0))
            self.assertEqual(held["missing_ranges"], [[3, 65]])
            self.assertTrue(held["rescan_first"])
            stored = read()
            self.assertEqual(stored["missing_ranges"], [[3, 65]])
            self.assertTrue(stored["rescan_first"])
            self.assertIn("rescan the original folders", team_progress.gap_message(stored))
            self.assertIn("Known gaps 3–65", team_progress.gap_message(stored))

    def test_held_watermark_cannot_rule_out_earlier_deferred_file(self):
        original = self.root / "original"
        other = self.root / "other"
        original.mkdir()
        other.mkdir()
        batches = [None, self.one, self.two]
        for i in range(3, 67):
            batches.append(self.batch(i, batches[-1], done=min(i, 10)))

        def put(folder, *positions):
            for i in positions:
                (folder / f"progress-{i}.json").write_bytes(self.seal(batches[i]))

        def scan(folder):
            return team_batches.receive(self.db, self.grant, self.receiver, folder=folder)

        def read():
            return team_progress.snapshot(self.db, self.grant, self.receiver[2])

        put(original, 65, 66)
        self.assertEqual(scan(original)["deferred"], 2)
        put(other, 1, 2, 66)
        for _ in range(2):
            receipt = scan(other)
            self.assertEqual((receipt["cursor"], receipt["deferred"]), (2, 0))
            for result in (receipt, read()):
                self.assertEqual(result["missing_ranges"], [[3, 65]])
                self.assertTrue(result["rescan_first"])
                self.assertIn("rescan the original folders", team_progress.gap_message(result))
        self.assertEqual(read()["counts"]["done"], 2)
        rescanned = scan(original)
        self.assertEqual(rescanned["missing_ranges"], [[3, 64]])
        self.assertTrue(rescanned["rescan_first"])
        self.assertEqual(read()["missing_ranges"], [[3, 64]])
        self.assertTrue(read()["rescan_first"])
        put(original, *range(3, 65))
        complete = scan(original)
        self.assertEqual((complete["status"], complete["cursor"]), ("current", 66))
        self.assertNotIn("rescan_first", complete)
        self.assertNotIn("rescan_first", read())
        self.assertEqual(scan(original)["cursor"], 66)

    def test_individual_receipts_keep_rescan_advice(self):
        batches = [None, self.one, self.two]
        for i in range(3, 67):
            batches.append(self.batch(i, batches[-1], done=min(i, 10)))
        folder = self.root / "incoming"
        folder.mkdir()
        for i in (65, 66):
            (folder / f"progress-{i}.json").write_bytes(self.seal(batches[i]))
        team_batches.receive(self.db, self.grant, self.receiver, folder=folder)
        for i in (1, 2, 66):
            self.accept(batches[i])
        stored = team_progress.snapshot(self.db, self.grant, self.receiver[2])
        self.assertEqual(stored["missing_ranges"], [[3, 65]])
        self.assertTrue(stored["rescan_first"])

    def test_unreceived_watermark_still_recommends_rescan(self):
        folder = self.root / "incoming"
        folder.mkdir()
        batches = [None, self.one, self.two]
        for i in range(3, 67):
            batches.append(self.batch(i, batches[-1], done=min(i, 10)))
        (folder / "progress-66.json").write_bytes(self.seal(batches[66]))
        team_batches.receive(self.db, self.grant, self.receiver, folder=folder)
        (folder / "progress-66.json").unlink()
        for i in (1, 2):
            (folder / f"progress-{i}.json").write_bytes(self.seal(batches[i]))
        result = team_batches.receive(self.db, self.grant, self.receiver, folder=folder)
        self.assertEqual((result["status"], result["cursor"]), ("gap", 2))
        self.assertTrue(result["rescan_first"])
        self.assertTrue(team_progress.snapshot(self.db, self.grant, self.receiver[2])["rescan_first"])

    def test_deferred_horizon(self):
        def read():
            return team_progress.snapshot(self.db, self.grant, self.receiver[2])

        folder = self.root / "incoming"
        folder.mkdir()
        self.accept(self.one)
        (folder / "progress-3.json").write_bytes(self.seal(self.three))
        with patch.object(team_batches, "MAX_PENDING", 1):
            team_batches.receive(self.db, self.grant, self.receiver, folder=folder)
        self.assertEqual(read()["missing"], 2)
        self.assertEqual(read()["missing_ranges"], [])
        self.assertTrue(read()["rescan_first"])
        self.assertIn("rescan", team_progress.gap_message(read()))
        self.assertEqual(self.accept(self.two)["status"], "gap")
        self.assertEqual(read()["missing"], 3)
        self.accept(self.three)
        self.assertEqual(read()["status"], "current")

    def test_progress_access(self):
        self.accept(self.one)

        def snapshot(**changes):
            return team_progress.snapshot(self.db, dict(self.grant, **changes), self.receiver[2])

        with self.assertRaisesRegex(Error, "recipient"):
            team_progress.snapshot(self.db, self.grant, "other")
        with self.assertRaisesRegex(Error, "team-receive"):
            snapshot(epoch=2)
        self.assertEqual(snapshot()["cursor"], 1)
        for result in [snapshot(enabled=False), snapshot(expires=1)]:
            self.assertEqual(result, dict(schema=team_progress.SCHEMA, status="suspended"))
            with redirect_stdout(io.StringIO()) as text:
                team_progress.display(result, False)
            self.assertNotIn("Portal", text.getvalue())
        team_batches.receive(self.db, dict(self.grant, epoch=2, enabled=False), self.receiver)
        self.assertEqual(self.db.execute("SELECT count(*) FROM progress_heads").fetchone()[0], 0)
        with self.assertRaisesRegex(Error, "team-receive"):
            snapshot()
        args = (self.root / "testing.db", "pilot", self.grant["public_key"])
        confirm = team_checkpoints.retire(*args, None)["confirmation"]
        team_checkpoints.retire(*args, confirm)
        self.assertEqual(snapshot(), dict(schema=team_progress.SCHEMA, status="retired"))

    def test_retired_during_scan_preserves_projection_and_blocks_new_epoch(self):
        self.assertEqual(self.accept(self.one)["cursor"], 1)
        with self.assertRaises(FileNotFoundError):
            team_batches.receive(
                self.db, dict(self.grant, epoch=2), self.receiver, file=self.root / "missing"
            )
        folder = self.root / "incoming"
        folder.mkdir()
        grant = self.grant
        db_path = self.root / "testing.db"
        key = grant["public_key"]
        token = team_checkpoints.retire(db_path, "pilot", key, None)["confirmation"]

        def retire(*args):
            team_checkpoints.retire(db_path, "pilot", key, token)
            return [self.two], 0

        with patch.object(team_batches, "scan", side_effect=retire):
            result = team_batches.receive(self.db, grant, self.receiver, folder=folder)
        self.assertEqual(result, {"status": "retired"})
        for attempt in (
            grant,
            dict(grant, epoch=12),
            dict(grant, source=grant["stream"], stream=grant["source"]),
        ):
            self.assertEqual(team_batches.receive(self.db, attempt, self.receiver, b"unread"), result)
        self.assertEqual(self.db.execute("SELECT epoch,cursor FROM progress_streams").fetchall(), [(1, 1)])
        self.assertEqual(self.db.execute("SELECT count(*) FROM progress_events").fetchone(), (1,))
        other = dict(grant, exchange="other")
        self.assertEqual(team_batches.receive(self.db, other, self.receiver)["status"], "current")
        replacement = self.root / "replacement.key"
        self.grant = dict(grant, epoch=2, public_key=rollouts.generate(replacement)["public_key"])
        self.publisher = kits.sealing_key(replacement)
        self.assertEqual(self.accept(self.batch(1, None, done=5))["recent"][0]["done"], 5)
        self.db.execute("UPDATE metadata SET value='?' WHERE key LIKE 'team-retired-%'")
        self.db.commit()
        with self.assertRaisesRegex(Error, "retirement"):
            team_batches.receive(self.db, grant, self.receiver)

    @unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
    def test_retirement_stops_unchanged_and_offline_watch_and_survives_restore(self):
        workspace = self.root / "receiver.vault"
        grant = self.root / "grant.yaml"
        grant.write_text(json.dumps(self.grant))
        folder = self.root / "incoming"
        folder.mkdir()
        file = folder / "progress-1.json"
        file.write_bytes(self.seal(self.one))
        ring = self.enterContext(patch.object(vault, "backend")).return_value
        keys = {}
        ring.get_password.side_effect = lambda service, name: keys.get(name)
        ring.set_password.side_effect = lambda service, name, value: keys.update({name: value})
        with patch.dict(os.environ, DAILIES_DB=str(workspace)), redirect_stdout(io.StringIO()):
            vault.create(workspace)
            args = ["team-receive", "--grant", str(grant), "--recipient-key", str(self.private)]

            def run(*extra):
                with redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(cli.main([*args, *extra, "--json"]), 0)
                return json.loads(out.getvalue())

            self.assertEqual(run("--folder", str(folder))["observations"], 1)
            watch = team_batches.follow(workspace, grant, self.private, folder, 1)
            offline = team_batches.follow(workspace, grant, self.private, self.root / "missing", 1)
            self.assertEqual(next(watch)["status"], "current")
            self.assertEqual(next(offline)["status"], "offline")
            key = self.grant["public_key"]
            token = team_checkpoints.retire(workspace, "pilot", key, None)["confirmation"]
            team_checkpoints.retire(workspace, "pilot", key, token)
            with patch("time.sleep", side_effect=[None, None]):
                for stream in (watch, offline):
                    self.assertEqual(list(stream), [{"status": "retired"}])
            for extra in ((), ("--file", str(file)), ("--folder", str(folder))):
                self.assertEqual(run(*extra), {"status": "retired"})
            with redirect_stdout(io.StringIO()) as out:
                cli.main(args)
            self.assertIn("retired", out.getvalue())
            self.assertNotIn("P-9", out.getvalue())
            archive = self.root / "old.backup.vault"
            restored = self.root / "restored.vault"
            recovery.snapshot(workspace, archive)
            recovery.snapshot(archive, restored, restore=True)
            with patch.dict(os.environ, DAILIES_DB=str(restored)):
                self.assertEqual(run(), {"status": "retired"})

    def test_restarts_gap_replay_and_conflict(self):
        for doc, cursor, status in [
            (self.three, 0, "gap"),
            (self.one, 1, "gap"),
            (self.two, 3, "current"),
            (self.two, 3, "current"),
        ]:
            self.db.close()
            self.db = self.enterContext(closing(Store(self.root / "testing.db").db))
            result = self.accept(doc)
            self.assertEqual(
                (result["cursor"], result["observations"], result["status"]), (cursor, cursor, status)
            )
        self.assertEqual([r["seq"] for r in result["recent"]], [3, 2, 1])
        duplicate = self.batch(4, self.three)
        duplicate["events"] = self.one["events"]
        self.assertEqual(self.accept(duplicate)["observations"], 3)
        self.assertEqual(self.accept(self.batch(2, self.one, done=0))["dispute"], 2)
        self.assertEqual(self.accept(self.three)["observations"], 1)
        self.assertEqual(self.accept(self.batch(1, None, done=0))["cursor"], 0)

    def test_failed_transaction_and_disputed_event(self):
        self.accept(self.one)
        self.db.execute("""CREATE TRIGGER interrupt BEFORE UPDATE ON progress_streams
                         BEGIN SELECT RAISE(ABORT, 'interrupted'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.accept(self.two)
        self.assertEqual(self.db.execute("SELECT count(*) FROM progress_events").fetchone()[0], 1)
        self.db.execute("DROP TRIGGER interrupt")
        self.assertEqual(self.accept(self.two)["cursor"], 2)
        self.three["events"].append(dict(self.one["events"][0], done=0))
        self.assertEqual(self.accept(self.three)["dispute"], 3)
        self.assertEqual(self.db.execute("SELECT count(*) FROM progress_events").fetchone()[0], 2)

    def test_replaced_membership_does_not_discard_history(self):
        self.accept(self.one)
        self.accept(self.three)
        path = self.root / "grant.yaml"
        path.write_text(json.dumps(self.grant))

        def state():
            return {
                name: self.db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in (
                    "progress_streams",
                    "progress_events",
                    "progress_batches",
                    "progress_counts",
                    "progress_heads",
                )
            }

        before = state()
        for enabled in (False, True):
            replacement = dict(self.grant, epoch=2, enabled=enabled)
            raw = json.dumps(replacement).encode()
            with self.assertRaisesRegex(Error, "grant changed"):
                team_batches.receive(self.db, replacement, self.receiver, authority=(path, raw))
            self.assertEqual(state(), before)
        self.assertEqual(self.accept(self.two)["cursor"], 3)

    def test_changed_grant_during_scan_keeps_only_confirmed_membership(self):
        self.accept(self.one)
        replacement = dict(self.grant, epoch=2)
        path = self.root / "grant.yaml"
        raw = json.dumps(replacement).encode()
        path.write_bytes(raw)

        def replace_during_scan(*args):
            path.write_text(json.dumps(dict(replacement, epoch=3, enabled=False)))
            return [], 0

        with (
            patch.object(team_batches, "scan", side_effect=replace_during_scan),
            self.assertRaisesRegex(Error, "grant changed"),
        ):
            team_batches.receive(
                self.db, replacement, self.receiver, folder=self.root, authority=(path, raw)
            )
        self.assertEqual(self.db.execute("SELECT epoch,cursor FROM progress_streams").fetchall(), [(2, 0)])
        self.assertEqual(self.db.execute("SELECT * FROM progress_counts").fetchall(), [])
        with self.assertRaisesRegex(Error, "Stale"):
            self.accept(self.two)

    def test_grant_changes_while_finalizing_cursor(self):
        self.accept(self.one)
        path = self.root / "grant.yaml"
        raw = json.dumps(self.grant).encode()
        path.write_bytes(raw)

        def suspend():
            path.write_text(json.dumps(dict(self.grant, epoch=2, enabled=False)))

        self.db.create_function("suspend", 0, suspend)
        self.db.execute("""CREATE TEMP TRIGGER replace_grant AFTER UPDATE OF cursor
                        ON progress_streams BEGIN SELECT suspend(); END""")
        with self.assertRaisesRegex(Error, "grant changed"):
            team_batches.receive(
                self.db, self.grant, self.receiver, self.seal(self.two), authority=(path, raw)
            )
        self.assertEqual(self.db.execute("SELECT cursor FROM progress_streams").fetchall(), [(1,)])
        self.assertEqual(self.db.execute("SELECT position FROM progress_batches").fetchall(), [(1,)])

    def test_scope_sequence_and_membership(self):
        with self.assertRaisesRegex(Error, "Unreadable"):
            team_batches.receive(self.db, self.grant, self.receiver, b"{")
        with self.assertRaisesRegex(Error, "receive window"):
            self.accept(self.batch(66, self.one, done=1))
        with self.assertRaisesRegex(Error, "observation"):
            self.accept(self.batch(1, None, project="Other"))
        self.accept(self.one)
        self.assertEqual(self.accept(self.batch(2, self.three))["status"], "conflict")
        removed = dict(self.grant, enabled=False, epoch=2)
        self.assertEqual(
            team_batches.receive(self.db, removed, self.receiver, self.seal(self.two))["status"],
            "suspended",
        )
        with self.assertRaisesRegex(Error, "Stale"):
            self.accept(self.three)
        with self.assertRaisesRegex(Error, "Stale"):
            team_batches.receive(self.db, dict(removed, enabled=True), self.receiver)
        self.assertEqual(
            team_batches.receive(self.db, dict(self.grant, epoch=3, expires=1), self.receiver)["status"],
            "suspended",
        )

    def test_folder_retries_ordering_gaps_and_disputes(self):
        folder = self.root / "exchange"
        folder.mkdir()

        def scan():
            return team_batches.receive(self.db, self.grant, self.receiver, folder=folder)

        (folder / "progress-3.json").write_bytes(self.seal(self.three))
        (folder / "progress-1.json").write_bytes(self.seal(self.one))
        (folder / "progress-2.part").write_bytes(self.seal(self.two))
        (folder / "progress-unavailable.json").mkdir()
        (folder / "progress-incomplete.json").write_bytes(b"{")
        (folder / "progress-other.json").write_bytes(self.seal(dict(self.two, grant="0" * 64)))
        result = scan()
        self.assertEqual((result["cursor"], result["missing"], result["skipped"]), (1, 2, 3))
        (folder / "progress-2.part").rename(folder / "progress-2.json")
        result = scan()
        self.assertEqual((result["status"], result["advanced"], result["observations"]), ("review", 2, 3))
        self.assertEqual(scan()["advanced"], 0)
        (folder / "progress-fork.json").write_bytes(self.seal(self.batch(2, self.one, done=0)))
        result = scan()
        self.assertEqual((result["dispute"], result["cursor"], result["observations"]), (2, 1, 1))

    def test_combined_folders_share_limits_and_reconcile_once(self):
        first, second = self.root / "first", self.root / "second"
        first.mkdir()
        left, right = (folder / "progress-copy.json" for folder in (first, second))
        left.write_bytes(self.seal(self.two))

        def scan():
            return team_batches.receive(self.db, self.grant, self.receiver, folder=(first, second))

        with self.assertRaises(team_batches.FolderMissing):
            scan()
        self.assertEqual(team_batches.receive(self.db, self.grant, self.receiver)["cursor"], 0)
        second.mkdir()
        right.write_bytes(self.seal(self.one))
        (second / "progress-mirror.json").write_bytes(left.read_bytes())
        self.assertEqual(len(team_batches.signature([first, second])), 3)
        with (
            patch.object(team_batches, "MAX_SCAN_BYTES", max(left.stat().st_size, right.stat().st_size)),
            self.assertRaisesRegex(Error, "64 MiB"),
        ):
            scan()
        with (
            patch.object(team_batches, "MAX_BATCHES", 1),
            self.assertRaisesRegex(Error, "directory entries"),
        ):
            scan()
        result = scan()
        self.assertEqual((result["verified"], result["advanced"], result["observations"]), (3, 2, 2))
        self.assertEqual(scan()["advanced"], 0)
        left.write_bytes(self.seal(self.batch(2, self.one, done=0)))
        result = scan()
        self.assertEqual((result["dispute"], result["cursor"]), (2, 1))
        with self.assertRaisesRegex(Error, "distinct"):
            team_batches.signature([first, first])
        with self.assertRaisesRegex(Error, "eight"):
            team_batches.signature([first] * 9)

    def test_folder_lost_or_replaced_mid_scan_keeps_cursor(self):
        first, second = self.root / "east", self.root / "west"
        for folder, batch in ((first, self.one), (second, self.two)):
            folder.mkdir()
            (folder / "progress-copy.json").write_bytes(self.seal(batch))
        read = team_batches.team.read_regular
        for replace in (False, True):
            hidden = self.root / "hidden"

            def interrupt(path, limit, hidden=hidden, replace=replace):
                if path.parent == second:
                    second.rename(hidden)
                    if replace:
                        second.mkdir()
                return read(path, limit)

            with (
                patch.object(team_batches.team, "read_regular", side_effect=interrupt),
                self.assertRaises(team_batches.FolderMissing),
            ):
                team_batches.receive(self.db, self.grant, self.receiver, folder=(first, second))
            self.assertEqual(team_batches.receive(self.db, self.grant, self.receiver)["cursor"], 0)
            if replace:
                second.rmdir()
            hidden.rename(second)
        result = team_batches.receive(self.db, self.grant, self.receiver, folder=(first, second))
        self.assertEqual(result["advanced"], 2)

    def test_folder_bounds_and_changed_grant_rollback(self):
        folder = self.root / "exchange"
        folder.mkdir()
        (folder / "progress-1.json").write_bytes(self.seal(self.one))
        (folder / "progress-99.json").write_bytes(self.seal(self.batch(99, self.one, done=1)))
        with patch.object(team_batches, "MAX_SCAN_BYTES", 1), self.assertRaisesRegex(Error, "64 MiB"):
            team_batches.receive(self.db, self.grant, self.receiver, folder=folder)
        grant_path = self.root / "grant.yaml"
        original = json.dumps(self.grant).encode()
        grant_path.write_text(json.dumps(dict(self.grant, enabled=False, epoch=2)))
        with self.assertRaisesRegex(Error, "grant changed"):
            team_batches.receive(
                self.db, self.grant, self.receiver, folder=folder, authority=(grant_path, original)
            )
        self.assertEqual(team_batches.receive(self.db, self.grant, self.receiver)["cursor"], 0)
        result = team_batches.receive(self.db, self.grant, self.receiver, folder=folder)
        self.assertEqual((result["deferred"], result["missing"]), (1, 2))

    @unittest.skipUnless(find_spec("sqlcipher3"), "Requires SQLCipher")
    def test_cli_vault(self):
        workspace = self.root / "receiver.vault"
        grant = self.root / "grant.yaml"
        grant.write_text(json.dumps(self.grant))
        folder = self.root / "incoming"
        folder.mkdir()
        file = folder / "batch.json"
        file.write_bytes(self.seal(self.one))
        ring = self.enterContext(patch.object(vault, "backend")).return_value
        keys = {}
        ring.get_password.side_effect = lambda service, name: keys.get(name)
        ring.set_password.side_effect = lambda service, name, value: keys.update({name: value})
        with patch.dict(os.environ, DAILIES_DB=str(workspace)), redirect_stdout(io.StringIO()):
            vault.create(workspace)
            args = ["team-receive", "--grant", str(grant), "--recipient-key", str(self.private), "--json"]
            self.assertEqual(cli.main([*args, "--file", str(file)]), 0)
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.main(args), 0)
            self.assertEqual(json.loads(output.getvalue())["observations"], 1)
            with redirect_stdout(io.StringIO()) as human:
                self.assertEqual(cli.main(args[:-1]), 0)
            self.assertIn("Portal · P-9 · 1/10 done", human.getvalue())
            local = Store(workspace)
            with closing(local.db):
                local.write("WEB-1", "plan", "Riley", title="Screen", project="Mobile", refs=[])
                local.write("WEB-1", "depends", "Riley", add="dailies:contract", condition="Confirm review")
            inspect = ["team-progress", *args[1:]]
            pair = [*inspect, "--dependency", "WEB-1", "dailies:contract", self.grant["stream"], "P-9"]
            with redirect_stdout(io.StringIO()) as compared:
                cli.main(pair)
            comparison = json.loads(compared.getvalue())
            self.assertEqual(comparison["condition"], "Confirm review")
            self.assertEqual(comparison["observation"]["done"], 1)
            with (
                patch.object(team, "read_regular", side_effect=[grant.read_bytes(), b"changed"]),
                self.assertRaisesRegex(Error, "Grant changed"),
            ):
                cli.main(pair)
            with redirect_stdout(io.StringIO()) as page:
                cli.main(inspect)
            self.assertEqual(json.loads(page.getvalue())["counts"]["left"], 9)
            with redirect_stdout(io.StringIO()) as text:
                cli.main(inspect[:-1])
            self.assertIn("1 of 10 tasks done · 9 left · Delivery unknown", text.getvalue())
            with (
                patch.dict(os.environ, DAILIES_DB=str(self.root / "testing.db")),
                self.assertRaisesRegex(Error, "protected"),
            ):
                cli.main(inspect)
            grant.write_text(json.dumps(dict(self.grant, enabled=False)))
            with redirect_stdout(io.StringIO()) as restricted:
                cli.main(inspect)
            self.assertEqual(
                json.loads(restricted.getvalue()), dict(schema=team_progress.SCHEMA, status="suspended")
            )
            grant.write_text(json.dumps(self.grant))
            original = team.read_regular

            def changed(path, limit):
                result = original(path, limit)
                if path == grant:
                    grant.write_text(result.decode() + " ")
                return result

            with (
                patch.object(team, "read_regular", side_effect=changed),
                self.assertRaisesRegex(Error, "Grant changed"),
            ):
                cli.main(inspect)
            grant.write_text(json.dumps(self.grant))
            (folder / "progress-next.json").write_bytes(self.seal(self.two))
            with redirect_stdout(io.StringIO()) as result:
                self.assertEqual(cli.main([*args, "--folder", str(folder)]), 0)
            receipt = json.loads(result.getvalue())
            self.assertEqual((receipt["verified"], receipt["advanced"], receipt["cursor"]), (1, 1, 2))

            other = self.root / "mirror"
            other.mkdir()
            (other / "progress-next.json").write_bytes(self.seal(self.two))
            combined = [*args, "--folder", str(other), "--folder", str(folder)]
            with redirect_stdout(io.StringIO()) as result:
                self.assertEqual(cli.main(combined), 0)
            receipt = json.loads(result.getvalue())
            self.assertEqual((receipt["verified"], receipt["advanced"]), (2, 0))
            with self.assertRaisesRegex(Error, "receiver state"):
                cli.main([*combined, "--folder", str(self.root)])
            watch = [*combined, "--follow"]
            with self.assertRaisesRegex(Error, "requires --folder"):
                cli.main([*args, "--follow"])
            with self.assertRaisesRegex(Error, "requires --follow"):
                cli.main([*args, "--interval", "1"])
            with self.assertRaisesRegex(Error, "interval"):
                cli.main([*watch, "--interval", "0"])
            hidden = self.root / "hidden"
            folder.rename(hidden)

            def tick(seconds):
                self.assertEqual(seconds, 10)
                if sleep.call_count == 2:
                    hidden.rename(folder)
                if sleep.call_count == 4:
                    grant.write_text(json.dumps(dict(self.grant, enabled=False, epoch=2)))
                self.assertLessEqual(sleep.call_count, 4)

            with patch("time.sleep", side_effect=tick) as sleep, redirect_stdout(io.StringIO()) as lines:
                with self.assertRaisesRegex(Error, "Grant changed"):
                    cli.main(watch)
            self.assertEqual(
                [json.loads(line)["status"] for line in lines.getvalue().splitlines()],
                ["offline", "current"],
            )
            self.assertEqual(cli.main([*watch, "--interval", "1"]), 0)

    def test_follow_metadata_and_expiry(self):
        folder = self.root / "incoming"
        folder.mkdir()
        grant = self.root / "grant.yaml"
        grant.write_text(json.dumps(self.grant))
        watcher = team_batches.follow(self.root / "testing.db", grant, self.private, folder, 1)
        (folder / "progress-3.json").write_bytes(self.seal(self.three))
        (folder / "progress-1.json").write_bytes(self.seal(self.one))

        def deliver(*args, **kw):
            return team_batches.receive(self.db, self.grant, self.receiver, folder=folder)

        def tick(delay):
            self.assertLessEqual(sleep.call_count, 4)
            if sleep.call_count == 2:
                clock.return_value += 301
            if sleep.call_count == 3:
                (folder / "progress-2.json").write_bytes(self.seal(self.two))
            if sleep.call_count == 4:
                now.return_value = self.grant["expires"]

        with (
            patch.object(vault, "selected", return_value=True),
            patch.object(team_batches, "_poll_receiver", return_value=(False, False)),
            patch.object(team_batches, "command", side_effect=deliver) as scans,
            patch("time.sleep", side_effect=tick) as sleep,
            patch("time.monotonic", return_value=100) as clock,
            patch("time.time", return_value=1800000000) as now,
        ):
            self.assertEqual(next(watcher)["missing"], 2)
            self.assertEqual(next(watcher)["cursor"], 3)
            self.assertEqual(scans.call_count, 3)
            self.assertEqual(next(watcher)["status"], "suspended")
            self.assertEqual(list(watcher), [])
        with patch.object(team_batches, "candidates", return_value=[next(folder.iterdir())]) as listing:
            listing.return_value[0].unlink()
            self.assertEqual(team_batches.signature(folder), {})

    def test_cli_outbox_replay_and_revocation(self):
        publisher = self.root / "publisher.db"
        with closing((store := Store(publisher)).db):
            self.grant["source"] = store.db.execute(
                "SELECT value FROM metadata WHERE key='source'"
            ).fetchone()[0]
            store.write("P-1", "plan", "Sam", project="Portal", title="Private description")
            store.write("P-1", "add", "Sam", name="Private task")
        grant = self.root / "grant.yaml"
        grant.write_text(json.dumps(self.grant))
        folder = self.root / "batches"
        folder.mkdir()
        args = [
            "team-send",
            "--grant",
            str(grant),
            "--signing-key",
            str(self.root / "publisher.key"),
            "--recipients",
            str(self.root / "recipients.yaml"),
            "--folder",
            str(folder),
            "--json",
        ]
        with patch.dict(os.environ, DAILIES_DB=str(publisher)):
            with (
                patch.object(rollouts, "private_file", side_effect=OSError),
                self.assertRaisesRegex(Error, "--replay 1"),
            ):
                cli.main([*args, "--issue", "P-1"])
            for _ in range(2):
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(cli.main([*args, "--replay", "1"]), 0)
                raw = Path(json.loads(output.getvalue())["file"]).read_bytes()
                self.assertNotIn(b"Private", raw)
                result = team_batches.receive(self.db, self.grant, self.receiver, raw)
                self.assertEqual(result["observations"], 1)
                self.assertEqual(result["recent"][0]["total"], 1)
            with redirect_stdout(io.StringIO()) as output:
                cli.main([*args, "--issue", "P-1"])
            self.assertEqual(json.loads(output.getvalue())["position"], 2)
            grant.write_text(json.dumps(dict(self.grant, epoch=2, enabled=False)))
            with redirect_stdout(io.StringIO()) as output:
                cli.main([*args, "--replay", "1"])
            self.assertEqual(json.loads(output.getvalue())["status"], "suspended")
            grant.write_text(json.dumps(self.grant))
            with self.assertRaisesRegex(Error, "Stale"):
                cli.main([*args, "--replay", "1"])
