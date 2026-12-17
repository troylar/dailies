"""Pull notifications have separate permissions and do not run a local reader."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import cli
from dailies.storage import Store
from dailies.tracker import Error


class Subscriptions(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.home / "work.db"
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(self.home),
                DAILIES_DB=str(self.path),
                DAILIES_USER="Sam",
                DAILIES_FEATURE="",
                DAILIES_SESSION="",
            )
        )
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        for key, project in [("A", "Shop"), ("B", "Other"), ("C", "Shop")]:
            self.store.write(key, "plan", "Sam", project=project, title="Private title")

    def cli(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(args))
        return out.getvalue()

    def call(self, *args):
        return json.loads(self.cli("subscription", *args, "--json"))

    def create(self, name="refresh", *args):
        return self.call("create", name, "--project", "Shop", "--kind", "note", "--minutes", "60", *args)

    def note(self, key="A"):
        self.store.write(key, "note", "Sam", detail="Private detail")

    def test_scoping_retry_and_acks(self):
        self.note()
        created = self.create("refresh", "--feature", "A")
        self.assertEqual(created["scanned_through"], 4)
        self.assertIsNone(self.call("read", "refresh")["receipt"])
        self.note("B")
        self.note("C")
        self.store.write("A", "add", "Sam", name="Private task")
        self.note()
        page = self.call("read", "refresh")
        (change,) = page["changes"]
        self.assertEqual(set(change), {"schema", "id", "seq", "feature", "project", "at", "kind"})
        self.assertEqual((change["seq"], change["feature"], change["kind"]), (8, "A", "note"))
        self.assertNotIn("Private", str(page))
        self.note()
        self.assertEqual(page, self.call("read", "refresh"))
        with self.assertRaisesRegex(Error, "receipt"):
            self.call("ack", "refresh", "wrong")
        self.assertEqual(self.call("status", "refresh")["scanned_through"], 4)
        receipt = page["receipt"]
        self.assertEqual(self.call("ack", "refresh", receipt)["scanned_through"], 8)
        next_page = self.call("read", "refresh")
        self.assertEqual(self.call("ack", "refresh", receipt)["scanned_through"], 8)
        self.assertEqual(next_page["changes"][0]["seq"], 9)
        self.call("ack", "refresh", next_page["receipt"])
        with self.assertRaisesRegex(Error, "receipt"):
            self.call("ack", "refresh", receipt)
        self.assertEqual(self.store.latest_sequence(), 9)

    def test_concurrent_read_and_revoke(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing

        from dailies import subscriptions

        self.create()
        self.create("another")
        self.note()

        def read(_):
            store = Store(self.path)
            with closing(store.db):
                return subscriptions.apply(store, "Reader", "read", name="refresh")

        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(read, [1, 2])
        self.assertEqual(first, second)
        token = first["receipt"]
        self.assertNotIn("Sam", str(first))
        self.assertNotEqual(token, self.call("read", "another")["receipt"])
        with self.assertRaisesRegex(Error, "receipt"):
            self.call("ack", "another", token)
        stop = json.loads(self.cli("sharing", "pause", "--json"))["reference"]
        self.assertIn("Publication paused", self.cli("subscription", "status", "refresh"))
        for args in [("read", "refresh"), ("ack", "refresh", token)]:
            with self.assertRaisesRegex(Error, "paused"):
                self.call(*args)
        self.assertEqual(self.call("revoke", "refresh")["revoked_by"], "Sam")
        self.cli("sharing", "resume", stop)
        with self.assertRaisesRegex(Error, "revoked"):
            self.call("revoke", "refresh")
        for args in [("read", "refresh"), ("ack", "refresh", token)]:
            with self.assertRaisesRegex(Error, "unavailable"):
                self.call(*args)
        with self.assertRaisesRegex(Error, "already used"):
            self.create()
        self.assertIn("After processing", self.cli("subscription", "read", "another"))

    def test_counts_are_separate_from_the_pending_page(self):
        grant = self.create("panel", "--feature", "A", "--counts")
        self.assertIs(grant["counts"], True)
        expected = dict(schema="dailies.subscription-counts.v1", done=0, total=0, delivery="unknown")
        self.assertEqual(self.call("counts", "panel"), expected)
        self.assertEqual(self.cli("subscription", "counts", "panel").strip(), "No tasks · Delivery unknown")
        self.assertIn("Current task counts allowed", self.cli("subscription", "list"))
        self.note()
        page = self.call("read", "panel")
        self.cli("add", "A", "Private parent")
        self.cli("add", "A", "Private child", "--parent", "1")
        self.cli("done", "A", "2")
        self.cli("add", "B", "Other project")
        self.cli("add", "C", "Other issue")
        self.note()
        expected.update(done=1, total=1)
        before = self.call("status", "panel")
        with patch.object(Store, "read", side_effect=AssertionError("Unexpected history replay")):
            self.assertEqual(self.call("counts", "panel"), expected)
        self.assertEqual(
            self.cli("subscription", "counts", "panel").strip(), "1 of 1 tasks done · Delivery unknown"
        )
        self.assertEqual(self.call("status", "panel"), before)
        self.assertEqual(self.call("read", "panel"), page)
        self.call("ack", "panel", page["receipt"])
        self.cli("add", "A", "Expanded scope")
        self.assertEqual(self.call("counts", "panel"), dict(expected, total=2))

    def test_counts_require_explicit_current_permission(self):
        from dailies import subscriptions

        for feature in ("B", "unknown"):
            with self.assertRaisesRegex(Error, "Counts unavailable"):
                self.create("panel", "--feature", feature, "--counts")
        with self.assertRaisesRegex(Error, "one existing"):
            self.create("panel", "--counts")
        self.assertNotIn("counts", self.create("old", "--feature", "A"))
        with self.assertRaisesRegex(Error, "unavailable"):
            self.call("counts", "old")
        grant = self.create("panel", "--feature", "A", "--counts")
        with (
            patch.object(self.store, "clock", side_effect=[grant["expires"] - 1, grant["expires"]]),
            self.assertRaisesRegex(Error, "expired during"),
        ):
            subscriptions.apply(self.store, "Sam", "counts", name="panel")
        with (
            patch.object(self.store, "clock", return_value=grant["expires"]),
            self.assertRaisesRegex(Error, "unavailable"),
        ):
            subscriptions.apply(self.store, "Sam", "counts", name="panel")
        with (
            patch("dailies.cli.vault.selected", return_value=True),
            self.assertRaisesRegex(Error, "protected"),
        ):
            self.call("counts", "panel")
        stop = json.loads(self.cli("sharing", "pause", "--json"))["reference"]
        with self.assertRaisesRegex(Error, "paused"):
            self.call("counts", "panel")
        self.cli("sharing", "resume", stop)
        self.call("revoke", "panel")
        with self.assertRaisesRegex(Error, "unavailable"):
            self.call("counts", "panel")

    def test_counts_withhold_stale_or_inconsistent_projections(self):
        self.create("panel", "--feature", "A", "--counts")
        db = self.store.db
        for assignment in (
            "revision=0",
            "body='{}'",
            "body=json_set(body,'$.done',2)",
            "body=json_set(body,'$.key','C')",
            "body=json_set(body,'$.total',json('true'))",
        ):
            with db:
                db.execute(f"UPDATE summaries SET {assignment} WHERE feature='A'")
            with self.assertRaisesRegex(Error, "Counts unavailable"):
                from dailies import subscriptions

                subscriptions.apply(self.store, "Sam", "counts", name="panel")
            with db:
                self.store.publish(self.store.read("A"), 1)
            self.assertEqual(self.call("counts", "panel")["total"], 0)

    def test_restore_invalidates_old_grant(self):
        self.create("refresh", "--feature", "A", "--counts")
        self.note()
        token = self.call("read", "refresh")["receipt"]
        snapshot = self.home / "copy.db"
        self.cli("backup", str(snapshot))
        self.call("revoke", "refresh")
        with patch.dict(os.environ, DAILIES_DB=str(self.home / "new.db")):
            self.cli("restore", str(snapshot))
            hold = json.loads(self.cli("sharing", "status", "--json"))["pauses"][0]["id"]
            self.cli("sharing", "resume", hold)
            self.assertEqual(self.call("status", "refresh")["status"], "restored")
            with self.assertRaisesRegex(Error, "unavailable"):
                self.call("ack", "refresh", token)
            with self.assertRaisesRegex(Error, "unavailable"):
                self.call("read", "refresh")
            with self.assertRaisesRegex(Error, "unavailable"):
                self.call("counts", "refresh")
            with self.assertRaisesRegex(Error, "unavailable"):
                self.call("rollup", "refresh")
            self.create("new")
            self.assertIn("Caught up", self.cli("subscription", "read", "new"))

    def test_expiry_and_scope(self):
        from dailies import subscriptions

        with self.assertRaisesRegex(Error, "Unknown subscription"):
            self.call("status", "missing")
        with self.assertRaisesRegex(Error, "lifetime"):
            self.create("test", "--minutes", "0")
        with self.assertRaisesRegex(Error, "labels"):
            self.create("A" * 129)
        with (
            patch.dict(os.environ, DAILIES_SESSION="session", DAILIES_FEATURE="A"),
            self.assertRaisesRegex(Error, "outside"),
        ):
            self.create()
        with (
            patch("dailies.cli.vault.selected", return_value=True),
            self.assertRaisesRegex(Error, "protected"),
        ):
            self.create()
        item = self.create()
        self.note()
        with patch.object(self.store, "clock", return_value=item["expires"]):
            with self.assertRaisesRegex(Error, "unavailable"):
                subscriptions.apply(self.store, "Sam", "read", name="refresh")
        with (
            patch.object(self.store, "clock", side_effect=[item["expires"] - 1, item["expires"]]),
            self.assertRaisesRegex(Error, "expired during"),
        ):
            subscriptions.apply(self.store, "Sam", "read", name="refresh")
        self.assertFalse(self.call("status", "refresh")["pending"])

    def test_changed_page(self):
        self.create()
        self.note()
        token = self.call("read", "refresh")["receipt"]
        with self.store.db as db:
            db.execute("UPDATE events SET event=json_set(event,'$.at',5) WHERE seq=4")
        with self.assertRaisesRegex(Error, "changed"):
            self.call("ack", "refresh", token)
        self.assertEqual(self.call("status", "refresh")["scanned_through"], 3)

    def test_paged_inventory_and_filtered_scan(self):
        from dailies import subscriptions

        self.assertIn("No subscriptions", self.cli("subscription", "list"))
        for i in range(51):
            subscriptions.apply(
                self.store,
                "Sam",
                "create",
                name=f"reader-{i:02}",
                project="Shop",
                kind=["note"],
                minutes=10,
            )
        self.assertIn("Continue after reader-49", self.cli("subscription", "list"))
        last = self.call("list", "--after", "reader-49")
        self.assertFalse(last["more"])
        self.assertEqual([e["name"] for e in last["items"]], ["reader-50"])
        self.note("B")
        self.note()
        with patch.object(subscriptions, "PAGE", 1):
            filtered = self.call("read", "reader-50")
            self.assertEqual(filtered["changes"], [])
            self.assertEqual(filtered["through"], 4)
            self.call("ack", "reader-50", filtered["receipt"])
            self.assertEqual(self.call("read", "reader-50")["changes"][0]["seq"], 5)

    def test_directory_skips_grants_and_pages_adjacent_labels(self):
        from dailies import subscriptions

        self.create("legacy")
        self.assertIn("No labelled audiences", self.cli("subscription", "audiences"))
        labels = ["ops", "ops-west", "ops0", "ops_2", "opsa", *[f"team{i}" for i in range(46)]]
        for label in labels:
            subscriptions.apply(
                self.store,
                "Sam",
                "create",
                audiences=[label],
                name="confidential",
                project="Shop",
                kind=["note"],
                minutes=60,
            )
        self.create("extra", "--audience", "ops")
        self.call("revoke", "confidential", "--audience", "ops-west")
        self.cli("sharing", "pause")
        page = self.call("audiences")
        self.assertEqual(page["schema"], "dailies.subscription-audiences.v1")
        self.assertEqual(len(page["items"]), 50)
        self.assertNotIn("confidential", str(page))
        self.assertEqual(page["next_after"], page["items"][-1])
        rest = self.call("audiences", "--after", page["next_after"])
        self.assertIsNone(rest["next_after"])
        self.assertCountEqual(page["items"] + rest["items"], labels)
        self.assertIn("Continue with --after", self.cli("subscription", "audiences"))
        with self.assertRaisesRegex(Error, "one audience"):
            self.call("audiences", "--after", "bad:")
        with self.store.db as db:
            db.execute("INSERT INTO metadata VALUES(?,?)", (subscriptions.AUDIENCE_PREFIX + "0", "{}"))
        with self.assertRaisesRegex(Error, "Incomplete"):
            self.call("audiences")

    def test_damaged_selection_rolls_back(self):
        from dailies import subscriptions

        scope = ("--audience", "ops")
        self.create("first", *scope)
        self.create("second", *scope)
        self.note()
        before = self.call("read", "first", *scope)
        key = subscriptions.namespace(["ops"]) + "second"
        original = json.loads(
            self.store.db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()[0]
        )
        for value in (
            '{"name":"second","revoked":null}',
            *(json.dumps({k: v for k, v in original.items() if k != missing}) for missing in original),
            *(
                json.dumps(dict(original, **change))
                for change in (
                    dict(project=5),
                    dict(kinds=[]),
                    dict(pending={}),
                    dict(created=False),
                    dict(scanned_through=-1),
                    dict(revoked=123),
                    dict(acknowledged=123),
                    dict(counts=True),
                )
            ),
            "{",
            "null",
            '{"name":"other","revoked":null}',
            '{"name":"second","revoked":"never"}',
        ):
            with self.store.db as db:
                db.execute(
                    "UPDATE metadata SET value=? WHERE key=?",
                    (value, subscriptions.namespace(["ops"]) + "second"),
                )
            with self.assertRaisesRegex(Error, "Inconsistent"):
                self.call("revoke-many", "first", "second", *scope)
            self.assertEqual(self.call("read", "first", *scope), before)

    def test_stop_selection_is_atomic_and_retryable(self):
        from dailies import subscriptions

        ops = ("--audience", "ops")
        self.create("first")
        self.create("first", "--audience", "ops-west")
        for name in ["first", "second", "third"]:
            self.create(name, *ops, "--counts", "--feature", "A")
        self.note()
        page = self.call("read", "first", *ops)
        self.assertTrue(page["receipt"])
        with self.assertRaisesRegex(Error, "Unknown"):
            self.call("revoke-many", "first", "missing", *ops)
        self.assertEqual(self.call("read", "first", *ops), page)
        with self.assertRaisesRegex(Error, "labelled"):
            subscriptions.apply(self.store, "Sam", "revoke-many", names=["first"])
        for names in (["first", "first"], [str(i) for i in range(51)]):
            with self.assertRaisesRegex(Error, "distinct"):
                self.call("revoke-many", *names, *ops)
        with (
            patch.dict(os.environ, DAILIES_SESSION="session", DAILIES_FEATURE="A"),
            self.assertRaisesRegex(Error, "outside"),
        ):
            self.call("revoke-many", "first", *ops)
        self.cli("sharing", "pause")
        result = self.call("revoke-many", "first", "second", *ops)
        self.assertEqual(
            result,
            dict(
                schema="dailies.subscription-revocations.v1",
                audience="ops",
                revoked=["first", "second"],
                already_revoked=[],
            ),
        )
        first = self.call("status", "first", *ops)
        self.assertFalse(first["pending"])
        self.assertEqual(first["revoked"], self.call("status", "second", *ops)["revoked"])
        with patch.dict(os.environ, DAILIES_USER="Pat"):
            retry = self.call("revoke-many", "first", "second", *ops)
        self.assertEqual(retry["already_revoked"], result["revoked"])
        self.assertEqual(retry["revoked"], [])
        self.assertEqual(first, self.call("status", "first", *ops))
        self.assertEqual(self.call("status", "first")["status"], "active")
        self.assertEqual(self.call("status", "first", "--audience", "ops-west")["status"], "active")
        text = self.cli("subscription", "revoke-many", "first", "third", *ops)
        self.assertIn("Already revoked · first", text)
        self.assertIn("Revoked · third", text)

    def test_audience_isolation(self):
        ops = ("--audience", "ops")
        other = ("--audience", "ops-west")
        scope = ("--feature", "A", "--counts")
        self.create("dispatch", *scope, *ops)
        self.create("route", *scope, *other)
        self.create("route", *scope)
        self.assertEqual(self.call("list", "--audience", "empty")["items"], [])
        for options in (ops, other, ()):
            with self.assertRaisesRegex(Error, "Unknown subscription"):
                self.call("rollup", "dispatch", "route", *options)
        for op in ("read", "revoke", "counts", "status"):
            with self.assertRaisesRegex(Error, "Unknown subscription"):
                self.call(op, "dispatch", *other)
        self.create("route", "--feature", "C", "--counts", *ops)
        self.assertEqual(self.call("rollup", "dispatch", "route", *ops)["issues"], 2)
        self.assertEqual(self.call("counts", "route", *ops)["total"], 0)
        self.assertEqual(
            [i["name"] for i in self.call("list", "--after", "dispatch", *ops)["items"]], ["route"]
        )
        self.assertEqual(self.call("list", *other)["items"][0]["feature"], "A")
        self.note()
        self.note("C")
        page = self.call("read", "route", *ops)
        self.assertEqual(page["feature"], "C")
        elsewhere = self.call("read", "route", *other)
        with self.assertRaisesRegex(Error, "receipt"):
            self.call("ack", "route", page["receipt"], *other)
        self.assertEqual(self.call("read", "route", *other), elsewhere)
        self.call("ack", "route", page["receipt"], *ops)
        self.assertEqual(self.call("revoke", "route", *ops)["status"], "revoked")
        self.assertEqual(self.call("status", "route", *other)["status"], "active")
        self.assertEqual(self.call("status", "route")["status"], "active")
        self.assertEqual(len(self.call("list")["items"]), 1)

    def test_invalid_audience_never_selects_default(self):
        self.create()
        for label in ("", " ", "Team", "ops:", "ops/west", "-1", "a" * 65, "ops "):
            with self.assertRaisesRegex(Error, "one audience"):
                self.call("revoke", "refresh", "--audience=" + label)
        with self.assertRaisesRegex(Error, "one audience"):
            self.call("list", "--audience", "a", "--audience", "b")
        self.assertEqual(self.call("status", "refresh")["status"], "active")

    def test_cross_project_rollup_deduplicates_and_keeps_pending_page(self):
        self.create("first", "--feature", "A", "--counts")
        self.create("alias", "--feature", "A", "--counts")
        self.create("empty", "--feature", "C", "--counts")
        self.call(
            "create",
            "other",
            "--project",
            "Other",
            "--feature",
            "B",
            "--counts",
            "--kind",
            "note",
            "--minutes",
            "60",
        )
        self.note()
        page = self.call("read", "first")
        self.cli("add", "A", "Parent")
        self.cli("add", "A", "Child", "--parent", "1")
        self.cli("done", "A", "2")
        self.cli("add", "B", "Private")
        self.cli("add", "B", "Private again")
        keys = ["first", "other", "empty", "alias", "first"]
        expected = dict(
            schema="dailies.subscription-rollup.v1",
            issues=3,
            without_tasks=1,
            done=1,
            total=3,
            left=2,
            delivery="unknown",
        )
        before = self.store.db.execute("PRAGMA data_version").fetchone()
        self.assertEqual(self.call("rollup", *keys), expected)
        self.assertEqual(
            self.call("breakdown", *keys),
            dict(
                expected,
                schema="dailies.subscription-breakdown.v1",
                items=[
                    dict(positions=[1, 4, 5], done=1, total=1, left=0),
                    dict(positions=[2], done=0, total=2, left=2),
                    dict(positions=[3], done=0, total=0, left=0),
                ],
            ),
        )
        self.assertEqual(
            self.cli("subscription", "breakdown", *keys),
            "Issues: 3 · Without tasks: 1\n1 of 3 tasks done · 2 left · Delivery unknown\n"
            "  Inputs 1, 4, 5 · 1 of 1 done · 0 left\n"
            "  Input 2 · 0 of 2 done · 2 left\n  Input 3 · No tasks\n",
        )
        self.assertEqual(self.call("rollup", *reversed(keys)), expected)
        self.assertEqual(
            self.cli("subscription", "rollup", *keys),
            "Issues: 3 · Without tasks: 1\n1 of 3 tasks done · 2 left · Delivery unknown\n",
        )
        self.assertEqual(self.store.db.execute("PRAGMA data_version").fetchone(), before)
        self.assertEqual(self.call("read", "first"), page)
        self.assertEqual(self.call("rollup", *(["empty"] * 25))["without_tasks"], 1)
        self.assertEqual(
            self.cli("subscription", "rollup", "empty"),
            "Issues: 1 · Without tasks: 1\nNo tasks · Delivery unknown\n",
        )
        with self.assertRaisesRegex(Error, "1–25"):
            self.call("rollup", *(["first"] * 26))

    def test_rollup_checks_every_permission_even_overlapping_grants(self):
        from dailies import subscriptions

        earlier = self.create("early", "--feature", "A", "--counts", "--minutes", "1")
        self.create("later", "--feature", "A", "--counts")
        self.create("metadata", "--feature", "C")
        with (
            patch.object(self.store, "clock", side_effect=[earlier["expires"] - 1, earlier["expires"]]),
            self.assertRaisesRegex(Error, "expired during"),
        ):
            subscriptions.apply(self.store, "Sam", "rollup", names=["early", "later"])
        self.call("revoke", "early")
        for denied in ("missing", "metadata", "early"):
            with redirect_stdout(io.StringIO()) as out, self.assertRaises(Error):
                cli.main(["subscription", "rollup", "later", denied, "--json"])
            self.assertEqual(out.getvalue(), "")
        self.cli("sharing", "pause")
        with self.assertRaisesRegex(Error, "paused"):
            self.call("rollup", "later")

    def test_rollup_uses_one_snapshot_during_scope_change(self):
        from dailies import subscriptions

        self.create("a", "--feature", "A", "--counts")
        self.create("c", "--feature", "C", "--counts")
        original = subscriptions.task_counts

        def change(db, project, key):
            result = original(db, project, key)
            if key == "A":
                self.store.write("A", "add", "Sam", name="First")
                self.store.write("C", "add", "Sam", name="Second")
            return result

        with patch.object(subscriptions, "task_counts", side_effect=change):
            self.assertEqual(self.call("rollup", "a", "c")["total"], 0)
        self.assertEqual(self.call("rollup", "a", "c")["total"], 2)
        with self.store.db:
            self.store.db.execute("UPDATE summaries SET revision=0 WHERE feature='C'")
        with self.assertRaisesRegex(Error, "Counts unavailable"):
            self.call("rollup", "a", "c")

    def test_breakdown_requires_the_whole_selection_in_one_audience(self):
        from dailies import subscriptions

        group = ["--audience", "ops"]
        grant = self.create("a", "--feature", "A", "--counts", *group)
        self.create("b", "--feature", "A", "--counts")
        self.create("meta", "--feature", "C", *group)
        self.create("old", "--feature", "A", "--counts", *group)
        self.call("revoke", "old", *group)
        self.assertEqual(
            self.call("breakdown", *(["a"] * 25), *group)["items"][0]["positions"], list(range(1, 26))
        )
        with self.assertRaisesRegex(Error, "1–25"):
            self.call("breakdown", *(["a"] * 26), *group)
        with (
            patch.object(self.store, "clock", side_effect=[grant["expires"] - 1, grant["expires"]]),
            self.assertRaisesRegex(Error, "expired during"),
        ):
            subscriptions.apply(self.store, "Sam", "breakdown", names=["a"], audiences=["ops"])
        for denied in ("old", "meta", "b"):
            with (
                self.subTest(denied=denied),
                redirect_stdout(io.StringIO()) as out,
                self.assertRaises(Error),
            ):
                cli.main(["subscription", "breakdown", "a", denied, *group, "--json"])
            self.assertEqual(out.getvalue(), "")
        self.cli("sharing", "pause")
        with self.assertRaisesRegex(Error, "paused"):
            self.call("breakdown", "a", *group)

    def test_breakdown_consistent_during_writes_and_refuses_corrupt_grant(self):
        from dailies import subscriptions

        self.create("a", "--feature", "A", "--counts")
        self.create("c", "--feature", "C", "--counts")
        original = subscriptions.task_counts

        def update(db, project, key):
            if key == "C":
                self.store.write("C", "add", "Sam", name="Private")
            return original(db, project, key)

        with patch.object(subscriptions, "task_counts", side_effect=update) as lookup:
            result = self.call("breakdown", "a", "c", "a")
            self.assertEqual(lookup.call_count, 2)
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["items"][1]["total"], 0)
        self.assertEqual(self.call("breakdown", "a", "c")["items"][1]["left"], 1)
        with self.store.db:
            self.store.db.execute(
                "UPDATE metadata SET value='{}' WHERE key=?", (subscriptions.PREFIX + "c",)
            )
        with self.assertRaisesRegex(Error, "Inconsistent"):
            self.call("breakdown", "a", "c")
