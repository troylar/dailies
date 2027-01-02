"""Where the time of server work is not known, every view says so."""

import json
import shutil
import unittest
from contextlib import closing

from dailies import dashboard, display
from dailies.storage import Store
from tests.test_drills import draw

try:
    from dailies.server.roles import Role
    from dailies.server.sqlite_projects import Projects
    from tests.test_server_web import Web
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

LATE = 8 * 86400
TO = "{issue: () => '', people: '', finished: () => ''}"


class Sent(Web):
    """Made-up work that a connected computer sends, on time or late."""

    def setUp(self):
        super().setUp()
        self.browser = self.owner()
        self.work = Projects(self.access, self.server.settings.folder)
        self.work.add(self.terminal, "Portal")
        self.person("pat", Role.MEMBER, "Portal")
        self.key = self.access.add_key(self.access.act_as("pat@example.com"), "bot", ["Portal"])[1]
        tasks = ["Timed", "Asked", "Running"]
        arguments = dict(key="MADE-1", title="Made-up work", tasks=tasks)
        self.work.call(self.terminal, "Portal", "create_issue", arguments)
        self.sent = 0

    def send(self, action, task, age=0, **arguments):
        self.sent += 1
        body = dict(project="Portal", tool="change_task", id=f"c{self.sent}", age=age)
        body["arguments"] = dict(issue="MADE-1", task=task, action=action, **arguments)
        reply = self.server.browser("192.0.2.90").post(
            "/api/assistant", body, Authorization=f"Bearer {self.key}"
        )
        self.assertEqual(reply.status_code, 200, reply.text)

    def report(self):
        return self.browser.get("/api/work", view="now").json()

    def lane(self):
        """The one lane of today, whether it leads the page with a question or not."""
        today = self.report()["day"]
        [row] = today["asks"] or [row for group in today["groups"] for row in group["lanes"]]
        return row

    def times(self):
        project = self.access.projects(self.terminal)[0]
        path = self.server.settings.folder / "projects" / f"{project.id}.db"
        store = Store(path, read_only=True, existing=True)
        with closing(store.db):
            return store.read("MADE-1").times(self.server.clock(), detailed=True)

    def shown(self, expression, value):
        return draw(f"(({{report, to}}) => {expression})({{report: {json.dumps(value)}, to: {TO}}})")

    def day(self):
        return self.shown("split.day(report.day, {to, label: 'Today'})", self.report())


@unittest.skipUnless(shutil.which("node"), "Requires Node.js to run the browser script")
class Unknown(Sent):
    def test_a_wait_with_no_known_time_says_so_and_draws_no_bar(self):
        self.send("wait", "2", LATE, text="Which color?")
        self.send("start", "2")
        row = self.lane()
        self.assertTrue(row["gaps"])
        self.assertNotIn("wait", [kind for _, _, kind in row["bars"]])
        self.assertIn([None, "Stopped to ask for something"], row["said"])
        page = self.day()
        self.assertIn("Time unknown", page)
        self.assertIn("Some of this work has no known time", page)
        self.assertNotIn("NaN", page)

    def test_an_open_question_with_no_known_time_is_not_given_an_age(self):
        self.send("wait", "2", LATE, text="Which color?", waiting_on="olive@example.com")
        report = self.report()
        [need] = report["now"]["needs_you"]
        self.assertTrue(need["untimed"])
        self.assertTrue(self.lane()["untimed"])
        lead = self.shown("split.lead(report.now.needs_you, 1, {to, now: report.at, open: false})", report)
        self.assertIn("time unknown", lead)
        self.assertNotIn("ago", lead)
        [entry] = report["pictures"]["feed"]["entries"]
        self.assertTrue(entry["untimed"])
        self.assertTrue(entry["lines"][0]["untimed"])

    def test_a_total_says_when_part_of_the_time_is_not_known(self):
        self.send("start", "1", 720)
        self.send("done", "1")
        self.assertNotIn("partial", self.times())
        self.send("start", "3", LATE)
        times = self.times()
        self.assertTrue(times["partial"])
        self.assertAlmostEqual(times["active"], 720, delta=5)
        self.assertIn("part of the time is not known", display.time_summary(times))

    def test_running_work_with_no_known_start_shows_last_heard_and_no_clock(self):
        self.send("start", "3", LATE)
        row = self.lane()
        self.assertEqual((row["state"], row["untimed"], row["eta"]), ("working", True, None))
        self.assertEqual(row["bars"], [])
        self.assertEqual(row["said"], [[None, "Started Running"]])
        [item] = self.report()["now"]["items"]
        self.assertTrue(item["untimed"])
        page = self.day()
        self.assertIn("Last heard", page)
        self.assertNotIn('class="seg', page)

    def test_a_finish_with_no_known_time_is_counted_but_put_in_no_hour(self):
        self.send("start", "1", 720)
        self.send("done", "1")
        self.send("done", "2", LATE)
        report = self.report()
        finished = report["pictures"]["finished"]
        self.assertEqual((finished["total"], finished["unknown"]), (2, 1))
        self.assertEqual(sum(bin["count"] for bin in finished["bins"]), 1)
        picture = self.shown(
            "pictures.finished(report.pictures.finished, {label: 'today', hour: () => 'h', day: () => 'd', to})",
            report,
        )
        self.assertIn("1 task finished today", picture)
        self.assertIn("1 more with no known time", picture)
        [line] = report["pictures"]["feed"]["entries"][0]["lines"]
        self.assertEqual(line["done"], "2 tasks finished, 1 at an unknown time")
        self.assertNotIn("untimed", line)

    def test_a_wait_that_ends_at_an_unknown_time_is_left_out_of_the_total(self):
        self.send("wait", "2", LATE, text="Which color?")
        self.send("start", "2")
        times = self.times()
        self.assertTrue(times["partial"])
        self.assertLess(times["wait_only"], 60)
        self.assertIn("Part of the time is not known", "\n".join(dashboard.time_bars(times, 80)))

    def test_work_that_ends_before_it_started_is_given_no_length(self):
        for action, task in (("start", "1"), ("wait", "2")):
            more = dict(text="Which color?") if action == "wait" else {}
            self.send(action, task, 100, **more)
        self.send("done", "1", 300)
        self.send("start", "2", 300)
        row = self.lane()
        self.assertTrue(row["gaps"])
        self.assertNotIn("wait", [kind for _, _, kind in row["bars"]])
        self.assertTrue(all(start <= end for start, end, _ in row["bars"]))

    def test_work_with_known_times_is_sent_as_before(self):
        self.send("start", "1", 720)
        self.send("done", "1")
        report = self.report()
        self.assertNotIn("untimed", json.dumps(report))
        self.assertNotIn('gaps": true', json.dumps(report))
        self.assertNotIn("unknown", report["pictures"]["finished"])


if __name__ == "__main__":
    unittest.main()
