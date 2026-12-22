"""Jira and GitHub status: one history entry per change, and a status that never looks newer than it is."""

import time
from contextlib import closing
from unittest.mock import patch

from dailies import seen, sources, status_updates, web
from dailies.storage import Store
from dailies.tracker import Error
from tests.test_status_updates import PORTAL, UpdateCase, update

JIRA = "https://example.atlassian.net/browse/WEB-5"
PULL = "https://github.com/example/portal/pull/7"


def ago(minutes):
    return status_updates.utc(time.time() - minutes * 60)


def status(value="In Review", minutes=30, link=JIRA, **changes):
    source = "jira" if link == JIRA else "github"
    data = dict(link=link, status=value)
    return update(
        **(dict(id=value, kind="status", source=source, actor="Priya", happened_at=ago(minutes), data=data))
        | changes
    )


def check(minutes=0, reason=None, **changes):
    data = dict(result="failed", reason=reason) if reason else dict(result="complete")
    fields = dict(id="c", kind="source_check", source="jira", issue_key=None, repository=PORTAL)
    return update(**(fields | dict(happened_at=ago(minutes), data=data) | changes))


class Sources(UpdateCase):
    def setUp(self):
        # Link long before the checks below.
        with patch("dailies.storage.time.time", return_value=time.time() - 90 * 86400):
            super().setUp()
            self.command("link", "WEB-5", JIRA)
            self.command("link", "WEB-5", PULL, "--kind", "pr")

    def shown(self, key="WEB-5"):
        rows = self.data("show", key)["sources"]
        page = web.view(self.path, f"view=work&key={key}", None, False)[2]["issue"]["sources"]
        self.assertEqual(page, rows)
        return rows

    def test_status_shows_who_when_and_when_checked(self):
        self.assertEqual(self.shown(), [])
        change = status(minutes=300)
        self.assertEqual(self.post([change, check(5)])[0]["result"], "recorded")
        [row] = self.shown()
        self.assertEqual(
            (row["name"], row["status"], row["changed_by"], row["state"]),
            ("WEB-5", "In Review", "Priya", "current"),
        )
        output = self.command("show", "WEB-5")
        self.assertIn("Jira WEB-5 · In Review · Priya, 5 h ago · checked", output)
        self.assertNotIn("old", output)
        self.assertIn("Jira WEB-5 moved to In Review · Priya", self.command("timeline", "WEB-5"))
        self.assertEqual(self.data("show", "WEB-5")["commits"], [])
        store = Store(self.path)
        with closing(store.db):
            summary = seen.summarize(store.read("WEB-5"), 0, 0)
        self.assertEqual(summary["counts"]["Jira and GitHub changes"], 1)
        [item] = [item for item in summary["highlights"] if item["kind"] == "record"]
        self.assertEqual((item["label"], item["text"]), ("Jira", "Jira WEB-5 moved to In Review · Priya"))

    def test_merged_pull_request_does_not_finish_work(self):
        self.command("add", "WEB-5", "Build it")
        before = self.data("show", "WEB-5")
        self.post(status("Merged", link="example/portal#7"))
        after = self.data("show", "WEB-5")
        for name in ("status", "done", "total", "delivery"):
            self.assertEqual(after[name], before[name])
        self.assertEqual(
            [(row["name"], row["status"]) for row in after["sources"]], [("example/portal#7", "Merged")]
        )

    def test_nothing_changed_updates_only_the_check(self):
        self.post([status(), check(20)])
        before = self.rows()
        first = self.shown()[0]["checked_at"]
        self.assertEqual(self.post(check(1))[0]["result"], "recorded")
        self.assertGreater(self.shown()[0]["checked_at"], first - 1)
        self.assertEqual(self.rows(), before)
        # A late or repeated check never moves the time back.
        self.assertEqual(self.post(check(15))[0]["result"], "already recorded")

    def test_two_reporters_record_one_change(self):
        when = ago(30)
        self.post(status(happened_at=when))
        before = self.rows()
        again = status(id="other", happened_at=when, actor="Priya N", observed_at=ago(1))
        self.assertEqual(self.post(again)[0]["result"], "already recorded")
        self.assertEqual(self.rows(), before)

    def test_late_change_does_not_replace_a_newer_one(self):
        self.post([status("Done", 10), status("In Progress", 60)])
        self.assertEqual(self.shown()[0]["status"], "Done")

    def test_failed_check_keeps_the_old_status(self):
        early = status(observed_at=ago(200), minutes=300)
        self.post([early, check(200), check(5, "Login expired")])
        [row] = self.shown()
        self.assertEqual(
            (row["status"], row["state"], row["reason"]), ("In Review", "failed", "Login expired")
        )
        self.assertIn(
            "couldn't check 5 min ago: Login expired · old, last checked 3 h ago",
            self.command("show", "WEB-5"),
        )
        self.assertIn("Jira · couldn't check", self.command("sources", "Portal"))
        self.post(check(1))
        self.assertEqual((self.shown()[0]["state"], self.shown()[0]["reason"]), ("current", None))

    def test_old_and_unchecked(self):
        self.post(status(minutes=5000, observed_at=ago(4500)))
        self.assertEqual(self.shown()[0]["state"], "old")
        self.assertIn("checked 3 d ago · old", self.command("show", "WEB-5"))
        self.post(check(2, "Denied", source="github"))
        [_, pull] = self.shown()
        self.assertEqual((pull["status"], pull["state"]), (None, "failed"))
        self.assertIn("Status not reported · couldn't check", self.command("show", "WEB-5"))
        # An item linked after a check was not part of it.
        self.post(check(1))
        self.command("link", "WEB-6", "https://example.atlassian.net/browse/WEB-6")
        self.assertEqual(self.shown("WEB-6")[0]["state"], "unchecked")
        self.assertIn("never checked", self.command("show", "WEB-6"))

    def test_sources_lists_what_to_check(self):
        self.command("pr", "WEB-6", "https://github.com/example/portal/pull/8", "open")
        self.command("link", "BILL-1", "https://example.atlassian.net/browse/BILL-1")
        self.command("link", "WEB-6", "https://example.com/notes")
        self.post(status())
        result = self.data("sources", "Portal")
        self.assertEqual(
            [(row["issue"], row["name"], row["status"]) for row in result["items"]],
            [
                ("WEB-5", "WEB-5", "In Review"),
                ("WEB-5", "example/portal#7", None),
                ("WEB-6", "example/portal#8", None),
            ],
        )
        self.assertEqual([row["state"] for row in result["sources"]], ["unchecked", "unchecked"])
        self.assertEqual(
            self.post(check(repository=None, project_id=result["project_id"]))[0]["result"], "recorded"
        )
        page = self.data("sources", "Portal", "--offset", "1", "--limit", "1")
        self.assertEqual(
            ([row["name"] for row in page["items"]], page["items_total"]), (["example/portal#7"], 3)
        )
        output = self.command("sources", "Portal", "--limit", "1")
        self.assertIn("3 linked Jira and GitHub items", output)
        self.assertIn("Use --offset 1", output)
        with patch("dailies.projects.checkout_remote", return_value=(PORTAL, ".")):
            self.assertEqual(self.data("sources")["project"], "Portal")
        with (
            patch("dailies.projects.checkout_remote", return_value=("github.com/example/other", ".")),
            self.assertRaisesRegex(Error, "not linked to a project"),
        ):
            self.command("sources")
        for args, message in (
            (("Nope",), "No issues in Nope"),
            (("Portal", "--limit", "0"), "--limit from 1"),
            (("Portal", "--offset", "-1"), "--offset of 0"),
        ):
            with self.assertRaisesRegex(Error, message):
                self.command("sources", *args)

    def test_every_check_refreshes_the_web_view(self):
        self.command(
            "project", "repo", "Billing", "--add", "--remote", "https://github.com/example/billing"
        )
        self.command("link", "BILL-1", "https://example.atlassian.net/browse/BILL-1")
        billing = "github.com/example/billing"
        self.post(
            [
                check(1),
                check(0, "Denied"),
                check(30, repository=billing),
                check(20, "x", repository=billing),
            ]
        )
        with patch("dailies.web.time.time", return_value=time.time()):
            tag = web.view(self.path, "view=work&key=BILL-1", None, False)[1]
            self.assertEqual(web.view(self.path, "view=work&key=BILL-1", tag, False)[0], 304)
            # Neither the newest check nor the newest failure of all projects moves.
            self.post(check(10, repository=billing))
            self.assertEqual(web.view(self.path, "view=work&key=BILL-1", tag, False)[0], 200)

    def test_check_in_the_same_second_as_the_link(self):
        for linked_at, checked, expected in (
            (100.25, 100.75, True),
            (100.75, 100.25, False),
            (100.75, 100.0, True),
            (101.0, 100.0, False),
            (100.0, None, False),
        ):
            self.assertEqual(sources.covered(linked_at, checked), expected)
        document = check(happened_at="2026-01-05T09:00:00.750000Z")
        self.assertEqual(
            status_updates.validate(document, time.time())["happened_at"], document["happened_at"]
        )

    def test_long_history_is_not_replayed(self):
        self.post([status(f"Step {n}", 60 - n % 50, id=str(n)) for n in range(60)])
        store = Store(self.path)
        with closing(store.db):
            for query, index in (
                (lambda: sources.linked(store.db, "project", "Portal"), "source_links"),
                (lambda: sources.latest(store.db, "WEB-5", sources.item(JIRA)[1]), "source_statuses"),
            ):
                statements = []
                store.db.set_trace_callback(statements.append)
                query()
                store.db.set_trace_callback(None)
                plan = " ".join(row[3] for row in store.db.execute("EXPLAIN QUERY PLAN " + statements[-1]))
                self.assertIn(index, plan)
            steps = []
            store.db.set_progress_handler(lambda: steps.append(1), 100)
            sources.latest(store.db, "WEB-5", sources.item(JIRA)[1])
            store.db.set_progress_handler(None, 0)
            self.assertLess(len(steps), 5)

    def test_store_without_project_records(self):
        store = Store(self.path)
        with closing(store.db), patch("dailies.projects.available", return_value=False):
            self.assertIsNone(sources.overview(store.db, "Portal", time.time(), 0, 10)["project_id"])

    def test_items(self):
        for link, expected in (
            ("example/portal#7", ("github", "example/portal#7")),
            ("https://github.com/Example/Portal/issues/7", ("github", "Example/Portal#7")),
            ("https://git.example.com/a/b/pull/9/", ("github", "a/b#9")),
            ("https://jira.example.com/jira/browse/web-5?focused=1", ("jira", "WEB-5")),
            ("https://example.com/notes", None),
            ("https://github.com/example/portal/tree/main", None),
            ("WEB-5", None),
        ):
            found = sources.item(link)
            self.assertEqual(found and (found[0], found[2]), expected, link)
        same = {
            sources.item(link)[1] for link in (PULL, "Example/portal#7", PULL.replace("pull", "issues"))
        }
        self.assertEqual(len(same), 1)

    def test_refused(self):
        for document, message in (
            (status(data=dict(link=JIRA)), "A status needs link"),
            (status(data=dict(link="https://example.com", status="x")), "A status needs link"),
            (status("x" * 101), "up to 100"),
            (status("two\nlines", id="1"), "up to 100"),
            (status(source="github"), "must match its link"),
            (status(issue_key=None, issue_link=JIRA), "needs issue_key"),
            (status(issue_key="WEB-6"), "WEB-6 is not linked to WEB-5"),
            (check(source="git"), "Use jira or github"),
            (check(repository=None), "covers a project"),
            (check(issue_key="WEB-5"), "covers a project"),
            (check(data=dict(result="failed")), "failed"),
            (check(data=dict(result="maybe")), "complete"),
            (check(repository="github.com/example/other"), "not linked"),
            (check(minutes=-60), "future"),
        ):
            with self.subTest(message=message):
                self.assertRefused(document, message)

    def test_launched_session_cannot_vouch_for_a_project(self):
        self.command("session", "WEB-5", "start", "s-1", "--user", "Sam")
        with patch.dict("os.environ", DAILIES_FEATURE="WEB-5", DAILIES_SESSION="s-1"):
            self.assertEqual(self.post(status())[0]["result"], "recorded")
            self.assertRefused(check(), "outside a launched assistant session")

    def test_plain_output_names_the_project(self):
        self.assertIn("Recorded · Portal · source check", self.send(check()))
