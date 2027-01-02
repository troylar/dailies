"""Who wrote new server history, and when the work happened."""

import json
import unittest
from contextlib import closing

from dailies import day, storage
from dailies.reports import task_clock
from dailies.storage import Store
from dailies.tracker import IDLE

try:
    from dailies.server.roles import Role
    from dailies.server.sqlite_projects import Projects
    from dailies.server.stamps import UNKNOWN, Stamp
    from tests.server_kit import OWNER
    from tests.test_server_web import Web
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

PAT = "pat@example.com"
DAY = 86400


class History(Web):
    def setUp(self):
        super().setUp()
        self.work = Projects(self.access, self.server.settings.folder)
        self.work.add(self.terminal, "Portal")
        self.person("pat", Role.MEMBER, "Portal")
        self.key = self.access.add_key(self.access.act_as(PAT), "bot", ["Portal"])[1]
        tasks = ["One", "Two"]
        self.work.call(self.terminal, "Portal", "create_issue", dict(key="A-1", title="x", tasks=tasks))
        project = self.access.projects(self.terminal)[0]
        self.file = self.server.settings.folder / "projects" / f"{project.id}.db"

    def send(self, action, uid, task="1", **body):
        arguments = dict(issue="A-1", task=task, action=action)
        arguments |= {name: body.pop(name) for name in ("text", "waiting_on") if name in body}
        body |= dict(project="Portal", tool="change_task", arguments=arguments, id=uid)
        reply = self.server.browser("192.0.2.90").post(
            "/api/assistant", body, Authorization=f"Bearer {self.key}"
        )
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    def events(self):
        store = Store(self.file, read_only=True, existing=True)
        with closing(store.db):
            rows = store.db.execute("SELECT event FROM events ORDER BY seq").fetchall()
        return [json.loads(raw) for (raw,) in rows]

    def clock(self, task=1):
        store = Store(self.file, read_only=True, existing=True)
        with closing(store.db):
            return task_clock(store.read("A-1").tasks[task], self.server.clock() + IDLE * 2)

    def test_every_new_entry_has_its_own_permanent_id(self):
        self.send("start", "a")
        entries = [event["entry"] for event in self.events()]
        self.assertEqual(len(set(entries)), len(entries))
        self.assertEqual(len(entries), 3 + 1)

    def test_it_keeps_the_ids_of_the_person_the_key_and_the_person_asked(self):
        self.send("wait", "a", text="Ship it?", waiting_on=OWNER)
        event = self.events()[-1]
        pat = self.access.person_id(PAT)
        self.assertEqual((event["user_id"], event["on_id"]), (pat, self.access.person_id(OWNER)))
        self.assertTrue(event["key_id"])
        self.assertNotIn("key_id", self.events()[0])

    def test_a_question_for_somebody_who_is_not_a_person_here_has_no_id(self):
        self.send("wait", "a", text="Ship it?", waiting_on="the vendor")
        self.assertNotIn("on_id", self.events()[-1])

    def test_history_written_for_somebody_else_does_not_take_the_senders_id(self):
        stamp = Stamp("p_1", PAT, None, self.access.person_id)
        self.assertNotIn("user_id", stamp(dict(at=0, user=OWNER)))

    def test_work_done_offline_keeps_how_long_it_took(self):
        self.send("start", "a", age=600)
        self.send("done", "b", age=0)
        self.assertAlmostEqual(self.clock()["seconds"], 600, delta=1)
        start, done = self.events()[-2:]
        self.assertAlmostEqual(done["happened_at"] - start["happened_at"], 600, delta=1)
        self.assertAlmostEqual(start["at"], done["at"], delta=1)

    def test_a_computer_that_says_nothing_claims_nothing_about_the_time(self):
        answer = self.send("start", "a")
        self.assertNotIn("time", answer)
        self.assertFalse({"happened_at", "time_unknown"} & set(self.events()[-1]))

    def test_a_change_whose_age_cannot_be_used_is_kept_without_its_time(self):
        for number, age in enumerate((8 * DAY, -5, "600", True, None, float("1e400"))):
            with self.subTest(age=age):
                answer = self.send("start", f"s{number}", age=age)
                self.assertEqual(answer["time"], UNKNOWN)
                event = self.events()[-1]
                self.assertEqual(event["time_unknown"], UNKNOWN)
                self.assertNotIn("happened_at", event)
                self.send("pause", f"p{number}")

    def test_a_length_that_needs_a_missing_time_is_unknown(self):
        self.send("start", "a", age=8 * DAY)
        self.assertEqual((self.clock()["seconds"], self.clock()["started"]), (None, None))
        self.send("done", "b", age=0)
        self.assertIsNone(self.clock()["seconds"])

    def test_a_finish_before_its_own_start_has_no_length(self):
        self.send("start", "a", age=10)
        self.send("done", "b", age=600)
        self.assertIsNone(self.clock()["seconds"])

    def test_a_wait_with_a_missing_time_has_no_length(self):
        self.send("wait", "a", text="Ci", age=8 * DAY)
        self.assertEqual([wait["seconds"] for wait in self.clock()["waits"]], [None])
        self.send("start", "b", age=0)
        self.assertEqual([wait["seconds"] for wait in self.clock()["waits"]], [None])

    def test_a_total_leaves_out_a_wait_with_a_missing_time(self):
        self.send("wait", "a", text="Ci", age=8 * DAY)
        self.send("start", "b", age=0)
        store = Store(self.file, read_only=True, existing=True)
        with closing(store.db):
            self.assertEqual(store.read("A-1").times(self.server.clock() + DAY)["waiting"], 0)

    def test_a_question_sent_late_is_named_by_the_same_time_in_both_views(self):
        self.send("wait", "a", text="Ship it?", waiting_on=OWNER, age=600)
        store = Store(self.file, read_only=True, existing=True)
        with closing(store.db):
            feature = store.read("A-1")
        lane = next(lane for lane in day.facts(feature)["lanes"].values() if lane["waits"])
        self.assertEqual(lane["waits"][0]["start"], feature.tasks[1].waits[-1]["start"])
        self.assertLess(lane["waits"][0]["start"], feature.events[-1]["at"])

    def test_a_stored_summary_from_before_the_marks_is_worked_out_again(self):
        self.send("start", "a", age=8 * DAY)
        store = Store(self.file, existing=True)
        with closing(store.db):
            current = {}
            store.refresh(current)
            with store.transaction():
                store.db.execute(
                    "UPDATE summaries SET body=json_remove(body,'$.marks_unknown_times','$.last_untimed')"
                )
            rebuilt = {}
            store.refresh(rebuilt)
        self.assertTrue(current["A-1"]["last_untimed"] and rebuilt["A-1"]["last_untimed"])

    def test_the_same_change_sent_again_is_added_once_with_the_same_answer(self):
        first = self.send("start", "a", age=8 * DAY)
        count = len(self.events())
        self.assertEqual(self.send("start", "a", age=9 * DAY), first)
        self.assertEqual(len(self.events()), count)

    def test_the_storage_format_number_stays(self):
        self.send("start", "a")
        store = Store(self.file, read_only=True, existing=True)
        with closing(store.db):
            self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], 6)
        self.assertEqual(storage.SCHEMA_VERSION, 6)


if __name__ == "__main__":
    unittest.main()
