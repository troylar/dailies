"""Now across every project, a project's own page, and answers from the web, with every refusal."""

import json
import os
import shutil
import subprocess
import threading
import time
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

try:
    from tests import test_server_web
except ModuleNotFoundError as missing:
    raise unittest.SkipTest(f"needs the server parts: {missing.name}") from None

from dailies import live_board, web
from dailies.server import everywhere
from dailies.server.roles import Role
from dailies.server.sqlite_projects import Caches, Projects

QUESTION = "Which color should it be?"

# Enough of a browser to run the page's scripts. An element exists when the page or a drawing holds its ID.
PAGE = r"""
const fs = require("fs");
const [folder, page] = process.argv.slice(1);
const reports = JSON.parse(fs.readFileSync(0, "utf8"));
const ids = new Set([...fs.readFileSync(`${folder}/${page}.html`, "utf8").matchAll(/ id="([^"]+)"/g)].map((found) => found[1]));
const made = {}, listeners = {};
const element = () => {
  const node = {hidden: false, textContent: "", innerHTML: "", value: "", title: "", dataset: {}, options: [], style: {}, elements: {},
    classList: {add() {}, remove() {}, toggle() {}, contains: () => false},
    setAttribute() {}, removeAttribute() {}, getAttribute: () => null, addEventListener() {}, append() {}, prepend() {},
    replaceChildren() {}, remove() {}, focus() {}, scrollIntoView() {}, showModal() {}, close() {},
    contains: () => false, closest: () => null, querySelector: () => element(), querySelectorAll: () => []};
  return node;
};
const markup = () => Object.values(made).map((node) => node.innerHTML).join("");
const byId = (id) => ids.has(id) || markup().includes(` id="${id}"`) ? (made["#" + id] ??= element()) : null;
const find = (selector) => /^#[\w-]+$/.test(selector) ? byId(selector.slice(1)) : (made[selector] ??= element());
const listen = (type, run) => (listeners[type] ??= []).push(run);
globalThis.window = globalThis;
globalThis.document = {documentElement: Object.assign(element(), {hasAttribute: (name) => name === "data-server"}),
  body: element(), head: element(), title: "", hidden: false, activeElement: null, createElement: element,
  querySelector: find, querySelectorAll: () => [], getElementById: byId, addEventListener: listen,
  dispatchEvent: (event) => (listeners[event.type] || []).forEach((run) => run(event))};
globalThis.location = {hash: "", search: "", pathname: "/" + page, replace() {}};
if (page === "project") location.hash = "#project=Alpha";
globalThis.history = {replaceState() {}};
globalThis.localStorage = {getItem: () => null, setItem() {}};
globalThis.matchMedia = () => ({matches: false, addEventListener() {}});
globalThis.getComputedStyle = () => ({getPropertyValue: () => "1"});
globalThis.requestAnimationFrame = (run) => run();
globalThis.setInterval = () => 0;
globalThis.Option = class { constructor(text, value) { Object.assign(this, {text, value}); } };
globalThis.showPage = () => {};  // start.js has it, and only waits for the styles.
globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
let next = 0;
globalThis.fetch = async () => {
  const report = reports[next++];
  return {status: 200, ok: true, headers: {get: () => null}, json: async () => structuredClone(report)};
};
const settle = () => new Promise((done) => setTimeout(done, 20));
// As in a browser, each script sees the constants of the ones before it.
const run = (name) => require("vm").runInThisContext(fs.readFileSync(`${folder}/${name}.js`, "utf8"));
(async () => {
  run("shared");
  globalThis.redraw = (box, html) => { box.innerHTML = html; };
  run("pictures");
  run("split");
  run("now");
  const seen = [];
  for (let at = 0; at < reports.length; at++) {
    if (at) document.dispatchEvent(new CustomEvent("split:reload"));
    await settle();
    const text = (id) => byId(id)?.textContent ?? "";
    const html = (id) => byId(id)?.innerHTML ?? "";
    seen.push({headline: text("headline"), connection: text("connection"), unread: text("unread"),
      now: html("now"), pictures: html("pictures"), since: byId("since")?.value, share_hidden: byId("share").hidden});
  }
  process.stdout.write(JSON.stringify({seen}));
  process.exit(0);
})();
"""


class Team(test_server_web.Web):
    def setUp(self):
        super().setUp()
        self.olive = self.owner()
        self.olive.confirm(self.device)
        for name in ("Alpha", "Beta", "Gamma"):
            self.olive.post("/api/projects", dict(name=name))
        self.mia = self.person("mia", Role.MEMBER, "Alpha", "Beta")
        self.lee = self.person("leeds", Role.MANAGER, "Alpha")
        self.client = self.person("clients", Role.CLIENT, "Alpha")
        self.projects = Projects(self.access, self.server.settings.folder)
        for project in ("Alpha", "Beta", "Gamma"):
            self.work(project, "create_issue", key=f"{project[0]}-1", title=f"{project} plan")
            self.work(project, "add_tasks", issue=f"{project[0]}-1", tasks=["One", "Two", "Three"])
        _, secret = self.access.add_key(self.access.act_as("mia@example.com"), "laptop", ["Alpha", "Beta"])
        self.agent = self.access.use_key(secret)

    def work(self, project: str, tool: str, **arguments) -> dict:
        return self.projects.call(self.terminal, project, tool, arguments)

    def ask(self, on: str, project: str = "Alpha", task: str = "1", words: str = QUESTION) -> None:
        issue = f"{project[0]}-1"
        for action, more in (("start", {}), ("wait", dict(text=words, waiting_on=on))):
            self.work(project, "change_task", issue=issue, task=task, action=action, **more)

    def now(self, browser, **query) -> dict:
        reply = browser.get("/api/work", **query)
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    def waiting(self, browser) -> list[dict]:
        return self.now(browser)["now"]["needs_you"]

    def answer(self, browser, words: str = "Blue", need: dict | None = None, **changes):
        need = need or self.waiting(browser)[0]
        body = dict(project=need["project"], key=need["key"], task=need["task"], asked=need["at"])
        return browser.post("/api/answer", body | dict(text=words) | changes)


class Everything(Team):
    def test_now_covers_every_project_a_person_can_see_and_no_other(self):
        self.ask("Dana", "Alpha")
        self.ask("Dana", "Beta")
        self.ask("Dana", "Gamma")
        report = self.now(self.mia)
        self.assertEqual((report["projects"], report["project"]), (["Alpha", "Beta"], None))
        self.assertEqual(report["now"]["counts"]["needs_you"], 2)
        self.assertEqual(report["day"]["counts"]["needs"], 2)
        self.assertEqual(sorted(row["project"] for row in report["day"]["asks"]), ["Alpha", "Beta"])
        self.assertEqual(report["pictures"]["projects"]["total"], 2)
        self.assertNotIn("Gamma", json.dumps(report))
        one = self.now(self.mia, project="Beta")
        self.assertEqual((one["project"], one["now"]["counts"]["needs_you"]), ("Beta", 1))
        self.assertEqual(one["projects"], ["Alpha", "Beta"])
        self.assertEqual(self.mia.get("/api/work", project="Gamma").status_code, 403)
        self.assertEqual(self.now(self.olive)["now"]["counts"]["needs_you"], 3)

    def test_every_question_can_be_reached_not_only_the_oldest(self):
        for number in range(live_board.NOW_ITEMS + 1):
            key = f"Q-{number}"
            self.work("Beta", "create_issue", key=key, title=f"Question {number}")
            self.work("Beta", "add_tasks", issue=key, tasks=["One"])
            self.work("Beta", "change_task", issue=key, task="1", action="start")
            self.work(
                "Beta", "change_task", issue=key, task="1", action="wait", text=QUESTION, waiting_on="Dana"
            )
        first = self.now(self.olive)["now"]
        self.assertEqual(len(first["needs_you"]), live_board.NOW_ITEMS)
        self.assertEqual(first["counts"]["needs_you"], live_board.NOW_ITEMS + 1)
        every = self.now(self.olive, who="every")
        self.assertEqual(len(every["now"]["needs_you"]), live_board.NOW_ITEMS + 1)
        self.assertEqual(every["day"]["who"], "")
        # A person who cannot see the project is sent none of them.
        self.assertNotIn("Question 0", json.dumps(self.now(self.client, who="every")))

    def test_the_tag_moves_only_with_what_a_person_can_see(self):
        tag = self.mia.get("/api/work").headers["etag"]

        def again():
            return self.mia.request("GET", "/api/work", headers={"If-None-Match": tag}).status_code

        self.assertEqual(again(), 304)
        self.work("Gamma", "change_task", issue="G-1", task="1", action="start")
        self.assertEqual(again(), 304)
        self.work("Beta", "change_task", issue="B-1", task="1", action="start")
        self.assertEqual(again(), 200)

    def test_removing_someone_works_on_the_next_request(self):
        self.assertEqual(self.now(self.mia)["projects"], ["Alpha", "Beta"])
        self.access.drop_role(self.terminal, "mia@example.com", "Beta")
        self.assertEqual(self.now(self.mia)["projects"], ["Alpha"])
        self.assertEqual(self.mia.get("/api/work", project="Beta").status_code, 403)
        self.assertEqual(self.mia.get("/api/project", project="Beta").status_code, 403)
        self.access.remove_person(self.terminal, "mia@example.com")
        self.assertIn(self.mia.get("/api/work").status_code, (401, 403))

    def test_one_key_in_two_projects_stays_two_issues(self):
        self.work("Beta", "create_issue", key="A-1", title="Beta has this key too")
        self.work("Beta", "add_tasks", issue="A-1", tasks=["One"])
        self.ask("Dana", "Alpha")
        self.work("Beta", "change_task", issue="A-1", task="1", action="start")
        self.work(
            "Beta", "change_task", issue="A-1", task="1", action="wait", text=QUESTION, waiting_on="Dana"
        )
        report = self.now(self.mia)
        keys = sorted(row["key"] for row in report["now"]["needs_you"])
        self.assertEqual(keys, ["A-1 (Alpha)", "A-1 (Beta)"])
        self.assertEqual(report["keys"]["A-1 (Beta)"], ["Beta", "A-1"])

    def test_a_project_that_cannot_be_read_is_named_and_never_counted_as_quiet(self):
        self.ask("Dana", "Beta")
        path = self.projects._path(self.access.store.project_named("Beta"))
        path.write_bytes(b"broken" * 2000)
        with redirect_stdout(StringIO()) as said:
            report = self.now(self.mia)
        self.assertEqual((report["unread"], report["projects"]), (["Beta"], ["Alpha", "Beta"]))
        self.assertNotIn("Beta", said.getvalue())
        with redirect_stdout(StringIO()):
            only = self.now(self.mia, project="Beta")
        self.assertEqual((only["unread"], only["empty"]), (["Beta"], True))

    def test_a_project_is_read_again_only_when_its_file_or_the_time_moved(self):
        self.ask("Dana")
        first = self.now(self.mia)
        path = self.projects._path(self.access.store.project_named("Alpha"))
        os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1))
        self.assertEqual(self.now(self.mia)["now"], first["now"])
        log = Path(f"{path}-wal")
        log.unlink(missing_ok=True)
        self.assertEqual(self.now(self.mia)["now"], first["now"])

    def test_only_a_bounded_number_of_reports_is_kept(self):
        self.ask("Dana")
        with patch("dailies.server.sqlite_projects.REPORTS", 1):
            self.now(self.mia)
        self.assertEqual(len(self.server.site.caches.reports), 1)

    def test_somebody_with_nothing_to_read_gets_an_empty_answer(self):
        caller = self.access.act_as("clients@example.com")
        self.assertEqual(self.projects.overview(caller, {})[2], dict(projects=[], client=True))

    def test_a_row_with_no_issue_is_left_as_it_is(self):
        row = dict(text="A tool call")
        self.assertIs(everywhere.Keys([]).of("Alpha", row), row)

    def test_lanes_are_paged_across_projects(self):
        for project in ("Alpha", "Beta"):
            self.work(project, "change_task", issue=f"{project[0]}-1", task="1", action="start")
        with patch("dailies.day.LANES", 1):
            report = self.now(self.mia, lanes="1")
        lanes = [lane for group in report["day"]["groups"] for lane in group["lanes"]]
        self.assertEqual((len(lanes), report["day"]["more"]["issues"]), (1, 1))


class Unnamed(Team):
    def test_a_wait_that_names_nobody_stays_waiting(self):
        self.work("Alpha", "change_task", issue="A-1", task="1", action="start")
        self.work("Alpha", "change_task", issue="A-1", task="1", action="wait", text="The build is running")
        for report in (self.now(self.mia), self.mia.get("/api/project", project="Alpha").json()):
            states = [row["state"] for row in report["day"]["groups"] for row in row["lanes"]]
            self.assertEqual((report["day"]["asks"], states), ([], ["waiting"]))
        self.assertEqual(self.now(self.mia)["now"]["needs_you"], [])


@unittest.skipUnless(shutil.which("node"), "Requires Node.js to run the browser script")
class Pages(Team):
    """What the page scripts make of the server's own answers, without a browser."""

    def run_page(self, page: str, *reports: dict) -> dict:
        static = Path(web.__file__).with_name("static")
        run = subprocess.run(
            ["node", "-e", PAGE, str(static), page],
            input=json.dumps(reports),
            capture_output=True,
            check=True,
            text=True,
        )
        return json.loads(run.stdout)

    def test_a_chosen_project_that_cannot_be_read_says_so_and_drops_old_work(self):
        self.ask("Dana", "Beta")
        good = self.now(self.mia, project="Beta")
        self.projects._path(self.access.store.project_named("Beta")).write_bytes(b"broken" * 2000)
        with redirect_stdout(StringIO()):
            bad = self.now(self.mia, project="Beta")
        before, after = self.run_page("now", good, bad)["seen"]
        self.assertIn(QUESTION, before["pictures"])
        self.assertEqual(after["connection"], "")
        self.assertEqual(after["headline"], "Can\u2019t read Beta")
        self.assertIn("Could not read Beta. It is not counted here.", after["unread"])
        self.assertIn("Nothing here is counted as quiet", after["now"])
        self.assertEqual((after["pictures"], after["share_hidden"]), ("", True))

    def test_when_no_project_can_be_read_the_page_says_so(self):
        for name in ("Alpha", "Beta"):
            self.projects._path(self.access.store.project_named(name)).write_bytes(b"broken" * 2000)
        with redirect_stdout(StringIO()):
            bad = self.now(self.mia)
        [seen] = self.run_page("now", bad)["seen"]
        self.assertEqual((seen["connection"], seen["headline"]), ("", "Can\u2019t read your projects"))
        self.assertIn("Could not read Alpha, Beta. They are not counted here.", seen["unread"])
        self.assertEqual(seen["since"], "overnight")  # The menus still say what is chosen.

    def test_the_project_page_has_no_button_that_leads_nowhere(self):
        self.ask("Dana")
        [seen] = self.run_page("project", self.mia.get("/api/project", project="Alpha").json())["seen"]
        self.assertEqual(seen["connection"], "")
        self.assertIn("Milestones", seen["pictures"])
        for name in ("goals", "feed"):
            self.assertNotIn(f'id="words-{name}"', seen["pictures"])


class Questions(Team):
    def test_a_name_that_matches_no_account_reaches_everyone_who_may_answer(self):
        self.ask("Dana")
        for browser in (self.mia, self.lee, self.olive):
            [need] = self.waiting(browser)
            self.assertEqual((need["team"], need["on"]), (True, "Dana"))
        [lane] = self.now(self.mia)["day"]["asks"]
        self.assertEqual((lane["ask"]["team"], lane["ask"]["on"]), (True, "Dana"))

    def test_somebody_who_may_answer_is_asked_alone(self):
        self.ask("Mia@example.com")
        [need] = self.waiting(self.mia)
        self.assertNotIn("team", need)
        self.assertEqual(self.waiting(self.lee), [])
        self.assertEqual(self.now(self.lee)["now"]["items"][0]["state"], "waiting")
        # Lee is a manager, who may answer it from the issue's page. Another member may not.
        other = self.person("maxine", Role.MEMBER, "Alpha")
        reply = self.answer(other, need=need)
        self.assertEqual(reply.status_code, 400)
        self.assertIn("This question is for", reply.json()["error"])

    def test_a_wait_naming_a_client_is_for_the_team(self):
        self.ask("clients@example.com")
        self.assertTrue(self.waiting(self.mia)[0]["team"])


class Answers(Team):
    def test_an_answer_is_saved_under_the_person_and_the_agent_reads_it(self):
        self.ask("Dana")
        self.assertEqual(self.answer(self.mia, "Sky  blue").status_code, 200)
        self.assertEqual(self.waiting(self.lee), [])
        found = self.projects.call(self.agent, "Alpha", "show_issue", dict(issue="A-1"))
        [given] = found["answers"]
        self.assertEqual((given["text"], given["by"]), ("Sky blue", "mia@example.com"))
        entry = self.last()
        self.assertEqual((entry.action, entry.detail), ("task.answer", "A-1 #1"))
        self.assertNotIn(
            "Sky blue", json.dumps([e.__dict__ for e in self.access.log(self.terminal, 50)[0]])
        )

    def test_the_first_answer_stands_and_the_second_person_learns_it(self):
        self.ask("Dana")
        need = self.waiting(self.lee)[0]
        self.assertEqual(self.answer(self.mia, "Blue").status_code, 200)
        said = "mia@example.com already answered this: “Blue” Nothing was saved."
        self.assertEqual(self.answer(self.lee, "Red", need).json()["error"], said)
        # The same words come back after the assistant has carried on.
        self.work("Alpha", "change_task", issue="A-1", task="1", action="start")
        self.assertEqual(self.answer(self.lee, "Red", need).json()["error"], said)

    def test_who_may_not_answer(self):
        self.ask("Dana")
        need = self.waiting(self.mia)[0]
        self.assertEqual(self.answer(self.client, need=need).status_code, 403)
        outsider = self.person("outsider", Role.MEMBER, "Gamma")
        hidden = self.answer(outsider, need=need)
        self.assertEqual(hidden.status_code, 403)
        self.assertIn('No project "Alpha"', hidden.json()["error"])
        self.assertEqual(self.last().outcome, "refused")
        self.access.drop_role(self.terminal, "mia@example.com", "Alpha")
        self.assertEqual(self.answer(self.mia, need=need).status_code, 403)
        self.assertEqual(self.waiting(self.lee)[0]["question"], QUESTION)

    def test_an_assistant_key_cannot_answer_from_the_web(self):
        self.ask("Dana")
        need = self.waiting(self.mia)[0]
        _, secret = self.access.add_key(self.access.act_as("mia@example.com"), "bot", ["Alpha"])
        stranger = self.server.browser("192.0.2.99")
        reply = self.answer(stranger, need=need)
        self.assertEqual(reply.status_code, 401)
        body = dict(project="Alpha", key="A-1", task=1, asked=need["at"], text="Blue")
        reply = stranger.post("/api/answer", body, Authorization=f"Bearer {secret}")
        self.assertEqual(reply.status_code, 401)

    def test_answers_come_only_from_the_servers_own_pages_and_stay_small(self):
        self.ask("Dana")
        need = self.waiting(self.mia)[0]
        body = dict(project="Alpha", key="A-1", task=need["task"], asked=need["at"], text="Blue")
        self.assertEqual(
            self.mia.post("/api/answer", body, Origin="https://elsewhere.test").status_code, 400
        )
        self.assertEqual(self.mia.post("/api/answer", body, X_Dailies="0").status_code, 400)
        self.assertEqual(self.answer(self.mia, "a" * 70_000, need).status_code, 400)
        for changes in (
            dict(text="a" * 2001),
            dict(text="  "),
            dict(task="1"),
            dict(asked="1"),
            dict(text=5),
        ):
            self.assertEqual(self.answer(self.mia, need=need, **changes).status_code, 400, changes)
        self.assertEqual(len(self.waiting(self.mia)), 1)

    def test_answers_are_limited_for_each_person(self):
        self.server.site.calls.most = 1
        self.ask("Dana")
        need = self.waiting(self.mia)[0]
        self.assertEqual(self.answer(self.mia, need=need).status_code, 200)
        self.assertEqual(self.answer(self.mia, need=need).status_code, 429)
        self.assertEqual(self.answer(self.lee, need=need).status_code, 400)

    def test_an_owner_confirms_with_a_passkey_first(self):
        self.ask("Dana")
        need = self.waiting(self.olive)[0]
        self.server.time += 301
        reply = self.answer(self.olive, need=need)
        self.assertEqual((reply.status_code, reply.json().get("passkey")), (403, True))
        self.olive.confirm(self.device)
        self.assertEqual(self.answer(self.olive, need=need).status_code, 200)


class Counting(unittest.TestCase):
    def today(self, *groups: dict, beyond: int) -> dict:
        found = dict(who="", since=0, until=1, counts={}, asks=[], groups=list(groups), heard=None)
        found["more"] = dict(issues=0, lanes=beyond, shown=50)
        part = everywhere.Part("Alpha", "tag", dict(day=found), frozenset(), frozenset())
        return everywhere.today([part], everywhere.Keys([part]), 50)

    def group(self, key: str, sent: int, count: int) -> dict:
        lanes = [dict(key=key, state="working", heard=number) for number in range(sent)]
        return dict(key=key, lanes=lanes, count=count)

    def test_lanes_left_out_of_an_issue_are_counted_once(self):
        self.assertEqual(self.today(self.group("A-1", 50, 60), beyond=10)["more"]["lanes"], 10)

    def test_lanes_cut_while_merging_are_counted_too(self):
        first, second = self.group("A-1", 45, 45), self.group("B-1", 10, 12)
        self.assertEqual(self.today(first, second, beyond=2)["more"]["lanes"], 7)


class Merged(unittest.TestCase):
    def test_lanes_are_counted_and_failing_issues_are_named_as_the_page_names_them(self):
        parts = []
        for name, oldest in (("Alpha", 20), ("Beta", 10)):
            found = dict(who="", since=0, until=30, counts={}, asks=[], groups=[], heard=None)
            found.update(
                more=dict(issues=0, lanes=0, shown=50), tally=[["stuck", 2, oldest]], failing=["A-1"]
            )
            parts.append(everywhere.Part(name, "tag", dict(day=found), frozenset(), frozenset({"A-1"})))
        merged = everywhere.today(parts, everywhere.Keys(parts), 50)
        self.assertEqual(merged["tally"], [["stuck", 4, 10]])
        self.assertEqual(merged["failing"], ["A-1 (Alpha)", "A-1 (Beta)"])

    def test_every_question_survives_the_merge_when_a_page_asks_for_it(self):
        needs = [dict(key=f"A-{number}", at=number) for number in range(live_board.NOW_ITEMS + 5)]

        def happening(**more):
            report = dict(now=dict(counts={}, needs_you=needs, items=[], **more))
            part = everywhere.Part("Alpha", "tag", report, frozenset(), frozenset())
            return everywhere.happening([part], everywhere.Keys([part]))["needs_you"]

        self.assertEqual(len(happening()), live_board.NOW_ITEMS)
        self.assertEqual(len(happening(every=True)), live_board.NOW_ITEMS + 5)


class Locks(unittest.TestCase):
    def test_a_report_nobody_kept_leaves_no_lock_behind(self):
        caches = Caches()
        for number in range(3):
            with caches.turn((number,)):
                pass
        self.assertEqual(len(caches.building), 0)

    def test_only_one_request_builds_a_report_at_a_time(self):
        caches, seen = Caches(), []

        def build() -> None:
            with caches.turn(("same",)):
                seen.append("in")
                time.sleep(0.02)
                seen.append("out")

        threads = [threading.Thread(target=build) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(seen, ["in", "out"] * 5)
        self.assertEqual(len(caches.building), 0)


class ProjectPage(Team):
    def test_a_project_has_its_own_page(self):
        page = self.mia.request("GET", "/project")
        self.assertIn("<html data-server ", page.text)
        self.ask("Dana")
        data = self.mia.get("/api/project", project="Alpha").json()
        self.assertEqual((data["name"], data["canAnswer"], data["total"]), ("Alpha", True, 3))
        self.assertEqual(data["pictures"]["needs_you"][0]["on"], "Dana")
        self.assertEqual(data["day"]["counts"]["needs"], 1)
        tag = self.mia.get("/api/project", project="Alpha").headers["etag"]
        reply = self.mia.request("GET", "/api/project?project=Alpha", headers={"If-None-Match": tag})
        self.assertEqual(reply.status_code, 304)
        shown = self.mia.get("/api/project", project="Alpha", state="needs_you").json()
        self.assertEqual(shown["chosen"], "needs_you")

    def test_an_empty_project_and_a_hidden_one(self):
        self.olive.confirm(self.device)
        self.olive.post("/api/projects", dict(name="Empty"))
        data = self.olive.get("/api/project", project="Empty").json()
        self.assertEqual((data["empty"], data["name"]), (True, "Empty"))
        for browser, project in ((self.mia, "Gamma"), (self.client, "Alpha")):
            self.assertEqual(browser.get("/api/project", project=project).status_code, 403)

    def test_a_read_writes_nothing(self):
        path = self.projects._path(self.access.store.project_named("Alpha"))
        before = path.read_bytes()
        self.now(self.mia)
        self.mia.get("/api/project", project="Alpha")
        self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
