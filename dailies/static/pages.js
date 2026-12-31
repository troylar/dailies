"use strict";
// The header of every page, and the pages that list work: Projects, one project, People, Issues, one
// issue in Simple, and More. The server decides every status. app.js holds the state and the requests.
const shapes = {
  needs_you: '<path d="M10 0 20 10 10 20 0 10z" fill="currentColor"/><path d="M10 5v6M10 13v2" stroke="var(--mark)" stroke-width="2.2"/>',
  stuck: '<path d="M10 1.5 19 18H1z" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 7v5M10 14v1.8" stroke="currentColor" stroke-width="2"/>',
  working: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 2a8 8 0 0 1 0 16z" fill="currentColor"/>',
  waiting: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 5v5h4" fill="none" stroke="currentColor" stroke-width="2"/>',
  quiet: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="3 3"/>',
  next: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/>',
  todo: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/>',
  paused: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M8 6.5v7M12 6.5v7" stroke="currentColor" stroke-width="2"/>',
  done: '<circle cx="10" cy="10" r="9" fill="currentColor"/><path d="m6 10 3 3 5-6" fill="none" stroke="var(--mark)" stroke-width="2.2"/>',
};
const NEEDS_FIRST = 3; // Solid bars at the top of a long list, and people shown there before the button.
const NEEDS_FULL = 4;
const COMPACT = 20; // Above this many rows, a page uses one-line rows and a smaller header.
const TASKS_FIRST = 10;
const pageOpens = new Map(); // How often somebody pressed a group's button.
const stateMark = (state, label) => `<span class="state"><svg viewBox="0 0 20 20" aria-hidden="true">${shapes[state] || shapes.todo}</svg>${esc(label)}</span>`;
const many = (count, noun) => `${count} ${noun}${count === 1 ? "" : "s"}`;
// Browser history keeps the address of a new tab, so a protected workspace leaves names out of its links.
const hash = (params) => "#" + new URLSearchParams(protectedWorkspace ? {view: params.view} : params);
const listed = (names) => names.length < 3 ? names.join(" and ") : names.slice(0, 2).join(", ") + ` and ${names.length - 2} more`;
const tasksDone = (row) => row.total ? `${row.done} of ${many(row.total, "task")}` : "No tasks yet";
function ago(at) {
  const minutes = Math.max(0, Math.floor((data.now - at) / 60));
  const text = minutes < 1 ? "just now" : minutes < 60 ? `${minutes} min ago` : minutes < 1440 ? `${Math.floor(minutes / 60)} h ago`
    : many(Math.floor(minutes / 1440), "day") + " ago";
  return `<time datetime="${stamp(at).toISOString()}" title="${esc(stamp(at).toLocaleString())}">${text}</time>`;
}
function clock(at) {
  return stamp(at).toDateString() === stamp(data.now).toDateString() ? time(at) : `${date(at)}, ${time(at)}`;
}
const issueLink = (row, id = "") => `<a href="${esc(hash({view: "work", issue: row.key}))}" data-key="${esc(row.key)}" title="${esc(row.title)}"${id ? ` id="${esc(id)}"` : ""}>${esc(row.title)}</a>`;
const projectLink = (name, id = "") => `<a href="${esc(hash({view: "portfolio", project: name}))}" data-project="${esc(name)}" title="${esc(name)}"${id ? ` id="${esc(id)}"` : ""}>${esc(name || "No project")}</a>`;
const bar = (row, label) => `<progress max="${row.total || 1}" value="${row.done}" aria-label="${esc(label)}"></progress>`;

// One header for every page. It stays in place, so a refresh never moves focus or restarts a drawing.
const headerDrawn = {};
function fill(id, html) {
  if (headerDrawn[id] === html) return;
  headerDrawn[id] = html;
  const box = document.getElementById(id);
  const focused = box.contains(document.activeElement) ? document.activeElement.id : "";
  redraw(box, html);
  if (focused) document.getElementById(focused)?.focus({preventScroll: true});
}
function setHeader({title, line = "", crumb = "", callout = "", share = null, compact = false, ask = ""}) {
  fill("crumb", crumb);
  fill("subline", line);
  fill("callout", callout);
  const headline = $("#headline");
  if (headline.textContent !== title) headline.textContent = title;
  // Browser history keeps titles, so the names in a protected workspace stay out of them.
  if (!protectedWorkspace) document.title = `${title} · Dailies`;
  const slab = $("#slab");
  slab.classList.toggle("compact", compact);
  slab.classList.toggle("called", Boolean(callout));
  const percent = share === null ? 100 : Math.floor(100 * share);
  // The number always stands beside the arcs in words, so the drawing adds no fact of its own.
  const arcs = $("#arcs");
  arcs.style.setProperty("--share", percent);
  arcs.classList.toggle("whole", share === 1);
  $("#question").placeholder = ask || "What’s done, what’s happening now and what’s next?";
}
const back = (label, attributes) => `<a id="back" ${attributes}>← ${esc(label)}</a>`;
const backToMore = () => back("More", `href="${hash({view: "more"})}" data-view="more"`);

const chipButtons = (rows, chosen) => rows.map(([value, label, count]) => `<button class="pill" id="show-${value || "all"}" data-show="${value}"
    aria-pressed="${value === chosen}">${esc(label)} <b>${count}</b></button>`).join("");
function chips(rows, chosen) {
  fill("chips", chipButtons(rows, chosen));
}
const countAll = (counts, skip = "") => Object.entries(counts).reduce((sum, [name, count]) => sum + (name === skip ? 0 : count), 0);

// The attributes of each link inside a picture. A press follows them in place, and a new tab uses the address.
const drillLink = (page, choice = {}) => `href="${esc(hash({view: page, ...choice}))}" data-drill="${esc(JSON.stringify({view: page, ...choice}))}"`;
const withProject = (choice) => projectName ? {...choice, project: projectName} : choice;
const to = {
  issue: (key) => `href="${esc(hash({view: "work", issue: key}))}" data-key="${esc(key)}"`,
  project: (name) => `href="${esc(hash({view: "portfolio", project: name}))}" data-project="${esc(name)}"`,
  goal: (project, id) => `href="${esc(hash({view: "portfolio", project, milestone: id}))}" data-open-goal="${esc(id)}"`,
  person: (name) => drillLink("person", {name}),
  pulls: (stage) => drillLink("pulls", withProject({stage})),
  get people() { return `href="${hash({view: "people"})}" data-view="people"`; },
};
const hourOf = (at) => stamp(at).toLocaleTimeString([], {hour: "numeric", ...(stamp(at).getMinutes() ? {minute: "2-digit"} : {})});
function dayOf(at) {
  const days = Math.round((stamp(data.now).setHours(0, 0, 0, 0) - stamp(at).setHours(0, 0, 0, 0)) / 86400000);
  return !days ? "" : days === 1 ? "Yesterday" : stamp(at).toLocaleDateString([], {weekday: "short", month: "short", day: "numeric"});
}
const FEED_FIRST = 12;
const unfolded = {feed: FEED_FIRST, questions: false, goals: false}; // What somebody opened on this page.
const feedTile = (title) => pictures.feed(data.pictures.feed, {to, title, day: dayOf, shown: unfolded.feed,
  when: (at) => data.now - at < 3600 ? `${Math.max(1, Math.floor((data.now - at) / 60))} min` : time(at)});
const lanesTile = (title, all = false) => pictures.people(data.pictures.people, {to, now: data.now, hour: hourOf, time, title, all});
const framed = (html) => `<div class="pictures">${html}</div>`;
const simple = () => detail !== "full";

function groupView(group, row, noun, looks = "") {
  const presses = pageOpens.get(group.id) || 0;
  // A person's row lists all their work, so a long list starts with three people. Every other list keeps its rows.
  const shorten = noun === "person" && group.id === "needs_you" && !presses && !data.chosen && group.count > NEEDS_FULL;
  const rows = shorten ? group.rows.slice(0, NEEDS_FIRST) : group.rows;
  const hidden = group.count - rows.length;
  const next = hidden > 0 ? !rows.length ? `Show ${many(group.count, noun)}` : rows.length + 50 >= group.count ? `Show all ${group.count}` : `Show 50 more of ${group.count}` : "";
  const buttons = [
    next && `<button class="pill" id="open-${group.id}" data-open="${group.id}">${next}</button>`,
    presses && `<button class="pill" id="close-${group.id}" data-close-group="${group.id}">Show fewer</button>`,
  ].filter(Boolean).join("");
  const quiet = group.id === "calm" ? '<p class="note">Nothing has changed in these for 7 days.</p>' : "";
  return `<section class="group-block" aria-labelledby="group-${group.id}"><h2 id="group-${group.id}">${esc(group.label)} <span>${group.count}</span></h2>
    ${quiet}${rows.length ? `<ul class="rows ${looks}">${rows.map(row).join("")}</ul>` : ""}${buttons ? `<p class="buttons">${buttons}</p>` : ""}</section>`;
}
function groupList(report, row, noun, empty, looks = "") {
  const body = report.groups.map((group) => groupView(group, row, noun, looks)).join("");
  return `<div class="list ${report.full ? "roomy" : "dense"}">${body || empty}</div>`;
}
const noMatch = (noun) => `<div class="start"><h2>No matching ${noun}</h2><p><button id="clear" class="pill">Clear the search and filters</button></p></div>`;
const searching = () => Boolean($("#search").value || data.chosen || data.kind || issueStatuses.length || deliveryFilter);
const startHere = `<div class="start"><h2>Start with one piece of work</h2><p>Work stays on this computer. Run these in a terminal, with your own words.</p>
  <ol><li>Plan one issue<pre>dailies plan WEB-1 "Update the sign-up page" --project Website</pre></li>
  <li>Add the first task<pre>dailies add WEB-1 "Draft the page"</pre></li>
  <li>Start its timer<pre>dailies start WEB-1 1</pre></li></ol>
  <p>It shows up here by itself. To look around first, run <code>dailies web --demo</code>.</p></div>`;

function projectRow(row, index) {
  // A few solid bars stand out. A page of them would not, so the rest are plain rows.
  const solid = row.state === "needs_you" && (data.full || index < NEEDS_FIRST);
  return `<li class="row measured ${solid ? "needs" : ""}">${stateMark(row.state, row.label)}
    <div class="what"><h3>${projectLink(row.name, "project-" + row.name)}</h3><p title="${esc(row.text)}">${esc(row.text)}</p></div>
    ${bar(row, "Tasks done in " + (row.name || "No project"))}<span class="count">${tasksDone(row)}</span></li>`;
}
function projectsPage() {
  if (!data.groups?.length && !searching()) {
    setHeader({title: "Nothing here yet", line: "Projects appear as you plan work"});
    return startHere;
  }
  const counts = data.counts;
  const total = countAll(counts);
  const large = !data.full || searching();
  const look = counts.look || 0;
  const active = countAll(counts, "done");
  setHeader({
    title: large ? `${many(total, "project")}${look ? `, ${look} need${look === 1 ? "s" : ""} a look` : ""}` : `${many(active, "project")} in progress`,
    line: large ? data.waiting ? `${many(data.waiting, "issue")} need${data.waiting === 1 ? "s" : ""} you, and come${data.waiting === 1 ? "s" : ""} first` : ""
      : look ? `${look} need${look === 1 ? "s" : ""} a look, and come${look === 1 ? "s" : ""} first` : "Nothing is stuck",
    compact: large, ask: "Which projects need me today?",
  });
  chips([["", "All", total], ...[["look", "Needs a look"], ["moving", "Moving"], ["calm", "Quiet"], ["done", "Done"]]
    .filter(([name]) => counts[name] || data.chosen === name).map(([name, label]) => [name, label, counts[name] || 0])], data.chosen || "");
  if (!simple()) return groupList(data, projectRow, "project", noMatch("projects"));
  return framed(groupList(data, (row) => pictures.dial(row, to.project(row.name)), "project", noMatch("projects"), "dials") + pictures.ringKeys(shownRows()));
}

const placeNames = {pinned: "Pinned", deprioritized: "Later"};
function issueRow(row, index) {
  const solid = row.state === "needs_you" && (data.full || index < NEEDS_FIRST);
  const fact = [row.project || "No project", row.key].join(" · ");
  const place = placeNames[row.place];
  const due = row.due ? `Due ${date(new Date(row.due + "T00:00") / 1000)}` : "";
  return `<li class="row ${solid ? "needs" : ""}">${stateMark(row.state, row.label)}
    <div class="what"><h3>${issueLink(row, "issue-" + row.key)}${row.unread && !demoSeen.has(row.key) ? '<b class="tag">New</b>' : ""}${
      place ? `<b class="tag">${place}</b>` : ""}</h3><p title="${esc(fact)}">${esc(fact)}</p></div>
    <span class="count">${[due, tasksDone(row)].filter(Boolean).join(" · ")}</span></li>`;
}
const stateLabels = {needs_you: "Needs you", stuck: "Stuck", working: "Working", waiting: "Waiting", quiet: "Quiet", next: "Next up", todo: "Not started", paused: "Paused", done: "Done"};
const statusChoices = () => [["", "Open", countAll(data.counts, "done")], ...Object.entries(stateLabels).filter(([name]) => data.counts[name] || data.chosen === name)
  .map(([name, label]) => [name, label, data.counts[name] || 0])];
function issueChips() {
  chips(statusChoices(), data.chosen || "");
}
function urgentLine(states) {
  const [count, words] = states.needs_you ? [states.needs_you, "need you"] : states.stuck ? [states.stuck, "are stuck"] : [0, ""];
  if (!count) return "Nothing is stuck";
  return count === 1 ? `1 ${words === "need you" ? "needs you" : "is stuck"}, and comes first` : `${count} ${words}, and come first`;
}
function issuesPage() {
  if (!data.issues) {
    setHeader({title: "Nothing here yet", line: "Issues appear as you plan work", crumb: backToMore()});
    return startHere;
  }
  setHeader({title: many(data.open, "open issue"), line: urgentLine(data.states), crumb: backToMore(), compact: data.issues > COMPACT, ask: "Which issues does nobody own?"});
  issueChips();
  return groupList(data, (row, index) => issueRow(row, index), "issue", noMatch("issues"));
}

function happened(rows) {
  return `<ul class="happened">${rows.map(({at, title, line, id = ""}) => `<li${id ? ` data-happened="${esc(id)}"` : ""}>
    <time datetime="${stamp(at).toISOString()}" title="${esc(stamp(at).toLocaleString())}">${esc(clock(at))}</time>
    <div><h3>${title}</h3>${line ? `<p>${esc(line)}</p>` : ""}</div></li>`).join("")}</ul>`;
}
// What the project finished, issue by issue, with when and how much.
function finishedList(finished) {
  if (!finished) return "";
  const rows = finished.issues.map((row) => ({at: row.at, title: issueLink(row, "finished-" + row.key), line: row.text}));
  const more = finished.total - finished.issues.length;
  return `<section class="group-block"><h2>Done ${esc(finished.label)}</h2>${rows.length ? happened(rows)
    : '<p class="note">Nothing was reported as finished.</p>'}${more > 0 ? `<p class="note">${many(more, "more issue")}.</p>` : ""}</section>`;
}
const projectNeeds = (count) => count ? ` ${many(count, "issue")} need${count === 1 ? "s" : ""} you` : "";
function projectHeader(done, total) {
  setHeader({
    title: projectName, crumb: back("All projects", `href="${hash({view: "portfolio"})}" data-project=""`),
    line: esc(total ? `${done} of ${many(total, "task")} done.${projectNeeds(data.waiting)}` : "No tasks yet"),
    share: total ? done / total : 0, ask: `What’s left before ${projectName} is done?`,
  });
}
// One project: who is on what today, then what happened on the color side and what is to come beside it.
function projectPage() {
  projectHeader(data.done, data.total);
  fill("chips", "");
  const drawn = data.pictures;
  const ask = window.dailiesSnapshot ? null : (row, id, label, fill = "") => answerButton(id, {key: row.key, task: row.task, name: row.task_name, at: row.at,
    question: row.question, ...row.who[0], viewer: data.viewer, can: Boolean(data.canAnswer)}, label, fill);
  const goals = data.milestones;
  const note = [goals.length ? "" : "No milestones yet. Ask your assistant to propose some.",
    data.unplanned ? `${many(data.unplanned, "open task")} not in a milestone yet.` : ""].filter(Boolean).join(" ");
  const next = [
    pictures.goals(goals, data.milestones_total, {to, day: (due) => date(new Date(due + "T00:00") / 1000), title: "Milestones", projects: false, open: unfolded.goals, note}),
    pictures.pulls(drawn.pulls, {to}),
  ].join("");
  return split.day(data.day, {to, ask, label: "Today", needs: drawn.needs_you, stuck: drawn.stuck}) + issueLanes() + sides(framed(feedTile("What happened")), framed(next));
}
// The project's issues, one row each, with the same quiet switch as the lanes above.
function issueLanes() {
  const filters = statusChoices().map(([value, label, count]) => `<button type="button" id="show-${value || "all"}" data-show="${value}"
    aria-pressed="${value === (data.chosen || "")}">${esc(label)} ${count.toLocaleString()}</button>`).join("");
  const rows = shownRows().map(laneRow).join("");
  const buttons = groupButtons();
  const nothing = rows || buttons ? "" : `<div class="r"><div class="p">${noMatch("issues")}</div><div class="f"></div></div>`;
  return `<section class="today issues" aria-labelledby="tile-issues"><div class="r filters"><div class="p"><h2 id="tile-issues">Issues</h2>
    <span class="flt" role="group" aria-label="Show issues">${filters}</span></div><div class="f"></div></div>
    ${rows ? `<ul>${rows}</ul>` : nothing}${buttons ? `<div class="r end"><div class="p buttons">${buttons}</div><div class="f"></div></div>` : ""}
    <div class="key"><div class="p">${pictures.stripKeys(shownRows())}</div><div class="f"></div></div></section>`;
}
// What happened stands on the color side, what is to come on the blank one.
const sides = (past, ahead) => `<div class="sides"><div class="r"><div class="p">${past}</div><div class="f">${ahead}</div></div></div>`;
function personItem(item, name) {
  const link = item.key ? issueLink(item, `on-${name}-${item.key}-${item.state}`) : esc(item.title);
  return `<li class="row ${item.state === "needs_you" ? "needs" : ""}">${stateMark(item.state, item.label)}
    <div class="what"><h3>${link}</h3><p title="${esc(item.text)}">${esc(item.text)}</p></div><span class="count">${ago(item.at)}</span></li>`;
}
function personBlock(row) {
  const hidden = row.total - row.items.length;
  return `<li class="person"><h3>${esc(row.name)}</h3><ul class="rows">${row.items.map((item) => personItem(item, row.name)).join("")
    || `<li class="row idle"><p>Nothing running now</p><span class="count">Last update ${ago(row.at)}</span></li>`}${
    hidden > 0 ? `<li class="note">${hidden} more</li>` : ""}</ul></li>`;
}
function personRow(row) {
  if (row.state === "needs_you" || data.full) return personBlock(row);
  if (row.state === "idle") return `<li class="name">${esc(row.name)}</li>`;
  const [first] = row.items;
  const more = row.total > 1 ? `, and ${row.total - 1} more` : "";
  return `<li class="row">${stateMark(first.state, first.label)}<div class="what"><h3 title="${esc(row.name)}">${esc(row.name)}</h3>
    <p title="${esc(first.title)}">${first.key ? issueLink(first, `on-${row.name}`) : esc(first.title)}${more}</p></div><span class="count">${ago(row.at)}</span></li>`;
}
function peoplePage() {
  const kinds = data.kinds;
  const [people, assistants] = [kinds?.person || 0, kinds?.assistant || 0];
  const total = people + assistants;
  if (!total && !searching()) {
    setHeader({title: "Nobody here yet", line: "People and assistants appear as they report work"});
    return startHere;
  }
  setHeader({
    title: `${data.working || "Nobody"} working now${data.asking ? `, ${data.asking} need${data.asking === 1 ? "s" : ""} you` : ""}`,
    line: `${many(people, "person").replace("persons", "people")} and ${many(assistants, "assistant")}`,
    compact: total > COMPACT, ask: "What did the assistants do overnight?",
  });
  chips([["", "Everyone", total], ["person", "People", people], ["assistant", "Assistants", assistants]], data.kind || "");
  const named = (html) => html.replaceAll("persons", "people");
  if (!simple()) return named(groupList(data, personRow, "person", noMatch("people")));
  const hours = searching() ? "" : lanesTile("The last few hours");
  return framed(hours + named(groupList(data, personDial, "person", noMatch("people"), "dials")) + pictures.ringKeys(shownRows()));
}
function personDial(row) {
  const {name, state, total} = row;
  const say = state === "idle" ? "Not on now" : state === "working" ? `On ${many(total, "issue")}` : stateLabels[state];
  return pictures.dial({...row, say, text: row.items[0]?.title}, to.person(name), {person: true, state: state === "idle" ? "" : state});
}

// The pages behind a person, a stage, an hour or a milestone. Each one is a picture of its own.
const tagsOf = (row) => [row.unread && !demoSeen.has(row.key) ? "New" : "", placeNames[row.place], row.due ? `Due ${date(new Date(row.due + "T00:00") / 1000)}` : ""]
  .filter(Boolean).map((tag) => `<b class="tag">${tag}</b>`).join("");
const issueStrip = (row) => pictures.strip(row, to.issue(row.key), {tags: tagsOf(row), facts: row.pulls || []});
const laneRow = (row) => pictures.issueRow(row, to.issue(row.key), {tags: tagsOf(row), facts: row.pulls || []});
const shownRows = () => data.groups.flatMap((group) => group.rows);
// Every strip says its own status, so all of them share one grid, urgent first. Each cut group keeps its button.
const groupButtons = () => data.groups.map((group) => {
    const presses = pageOpens.get(group.id) || 0;
    const label = group.label.toLowerCase();
    const hidden = group.count > group.rows.length;
    return `${hidden ? `<button class="pill" id="open-${group.id}" data-open="${group.id}">${group.rows.length ? `More of ${group.count}` : `Show ${group.count}`} ${label}</button>` : ""}${
      presses ? `<button class="pill" id="close-${group.id}" data-close-group="${group.id}">Show fewer ${label}</button>` : ""}`;
  }).join("");
function issueStrips() {
  const rows = shownRows().map(issueStrip).join("");
  const buttons = groupButtons();
  return `<div class="list">${rows ? `<ul class="rows strips">${rows}</ul>` : buttons ? "" : noMatch("issues")}${buttons ? `<p class="buttons">${buttons}</p>` : ""}</div>${pictures.stripKeys(shownRows())}`;
}
const nowPage = "/now";
const goBack = () => projectName ? back(projectName, `href="${esc(hash({view: "portfolio", project: projectName}))}" data-project="${esc(projectName)}"`) : back("Now", `href="${nowPage}"`);
// A narrow screen puts the feed after the first picture, in the document as well as on screen.
const beside = (first, feed, rest = "") => pictures.columns(first, rest, feed);
function missingPage() {
  setHeader({title: "This page isn’t here any more", crumb: goBack(), line: "It may have a new name, or its work moved"});
  return '<p class="note">Use Find to look for it.</p>';
}
function personPage() {
  issueChips();
  setHeader({title: data.name, crumb: back("People", to.people), line: data.on ? `On ${many(data.on, "issue")} now` : "Not on anything now", ask: `What did ${data.name} finish today?`});
  return framed(lanesTile("The last few hours") + beside(issueStrips(), feedTile(`What ${data.kind === "person" ? data.name.split(" ")[0] : data.name} did`)));
}
const stageLines = {draft: "Still being written", review: "Waiting for somebody to read them", approved: "Ready to go in", merged: ""};
function pullsPage() {
  issueChips();
  const title = data.stage === "draft" ? many(data.count, "draft pull request")
    : `${many(data.count, "pull request")} ${data.stage === "review" ? "in review" : data.stage}`;
  setHeader({title, crumb: goBack(), line: stageLines[data.stage] || esc(data.period.label.replace(/^./, (c) => c.toUpperCase())),
    ask: "Which pull requests can go in today?"});
  return framed(beside(issueStrips(), feedTile("What’s happening")));
}
function finishedPage() {
  issueChips();
  const day = dayOf(data.since) || "Today";
  setHeader({title: `${many(data.count, "task")} finished`, crumb: goBack(), line: esc(`${day}, ${time(data.since)} to ${data.until ? time(data.until) : "now"}`), ask: "What did we get done today?"});
  return framed(beside(issueStrips(), feedTile("What got finished")));
}
function milestonePage() {
  issueChips();
  const review = data.percent === null && data.total;
  setHeader({title: data.name, crumb: goBack(), share: data.percent === null ? 0 : data.percent / 100, ask: `What’s left before ${data.name} is done?`,
    line: esc([data.total ? `${data.done} of ${many(data.total, "task")} done` : "No tasks yet", data.blocked ? `${data.blocked} stuck` : "", review ? "the plan needs a review" : ""].filter(Boolean).join(", "))});
  const goal = data.goal && data.goal !== data.name ? `<p class="lead">${esc(data.goal)}</p>` : "";
  return framed(goal + beside(issueStrips(), feedTile("What’s happening")));
}

function morePage() {
  setHeader({title: "Everything else", line: "Every page of Dailies is here", ask: "Make me a dashboard of everything that’s stuck"});
  const local = !window.dailiesSnapshot && !data.demo;
  const item = (id, picture, title, line, attributes = "") => ({id: "more-" + id, picture, title, line, attributes});
  const page = (view, picture, title, line) => item(view, picture, title, line, `data-view="${view}"`);
  const groups = [
    ["Work", [
      page("work", "list", "Issues", "Every issue, to search, filter and sort"),
      local && item("inbox", "mail", "Inbox", inboxLine),
      local && item("dashboards", "chart", "Dashboards", "Views you’ve put together and saved"),
      page("team", "people", "Team report", "Shared progress by feature and person"),
    ]],
    ["Activity", [
      page("briefing", "page", "Daily summary", "Today’s work, ready to paste into a standup"),
      page("activity", "clock", "Assistant timeline", "What each assistant ran, minute by minute"),
    ]],
    ["Settings", [
      item("appearance", "sun", "Appearance", "Light, dark or match your computer"),
      !$("#tool-links").hidden && item("links", "link", "Your other tools", "Links to Sightline and Flightdeck"),
      local && item("storage", "disk", "Local storage", "How much space Dailies uses"),
    ]],
    ["Help", [
      item("help", "question", "Using Dailies", "Shortcuts and how updates arrive"),
      item("news", "star", "What’s new", esc(newsLine)),
      data.demo && item("tour", "globe", "Take the tour", "Sample work to click through"),
    ]],
  ];
  return framed(groups.map(([name, items]) => `<section class="group-block"><h2>${name}</h2>${pictures.doors(items.filter(Boolean))}</section>`).join(""));
}

// The button for a task that waits for the viewer.
function answerFor(issue, task, place) {
  const {start, reason, actor, user} = task.waits.at(-1);
  return window.dailiesSnapshot ? "" : answerButton(`${place}-${task.id}`, {
    key: issue.key, task: task.id, name: task.name, at: start, question: reason, actor, user,
    viewer: data.viewer, can: Boolean(data.canAnswer),
  });
}
const waitsForMe = (task) => task.status === "waiting" && task.waits.at(-1)?.on?.toLowerCase() === data.viewer.toLowerCase();

// One issue. Simple says where it stands, what is left and what happened.
function issueHeader(issue, full) {
  const {state, label, text, at, who} = issue.standing;
  const names = [...new Set(who.flatMap((one) => [one.user, one.actor]).filter(Boolean))];
  const people = names.length ? names : issue.users;
  const line = [
    `${issue.total ? `${issue.done} of ${many(issue.total, "task")} done.` : "No tasks yet."}${people.length ? " " + esc(listed(people)) : ""}`,
    full ? `<button id="copy" title="Copy the issue key">${esc(issue.key)}</button>` : "",
  ].filter(Boolean).join(" · ");
  const asked = state === "needs_you" ? issue.tasks.find((task) => waitsForMe(task) && task.waits.at(-1).start === at) : null;
  const words = state === "needs_you" ? asks(names.at(-1), text, asked?.waits.at(-1).reason) : text;
  // A failure is stored as "task · reason". The reason answers the question, so it goes first.
  const [task, ...reason] = state === "stuck" ? words.split(" · ") : [words];
  const lead = reason.length ? reason.join(" · ") : task;
  setHeader({
    title: issue.title, line,
    crumb: back(issue.project || "Issues", issue.project ? `href="${esc(hash({view: "portfolio", project: issue.project}))}" data-project="${esc(issue.project)}"`
      : `href="${hash({view: "work"})}" data-view="work"`),
    share: issue.total ? issue.done / issue.total : 0, compact: issue.tasks.length > COMPACT || issue.title.length > 60,
    callout: `<div class="card row ${state === "needs_you" ? "needs" : ""}">${stateMark(state, label)}<div class="what"><p class="lead">${esc(lead)}</p>
      ${reason.length ? `<p>While working on: ${esc(task)}</p>` : ""}</div><span class="count">${state === "quiet" ? "Last update " : ""}${ago(at)}</span>${asked ? answerFor(issue, asked, "top") : ""}</div>`,
    ask: `What’s left on ${issue.title}?`,
  });
}
const taskStates = {done: "done", failed: "stuck", active: "working", stale: "quiet", suspended: "paused", todo: "todo"};
let showAllTasks = "";
function simpleTasks(issue) {
  const tasks = issue.tasks.filter((task) => !task.children.length && task.status !== "dropped");
  if (!tasks.length) return '<p class="note">No tasks yet. Add one with <code>dailies add</code>.</p>';
  const dense = tasks.length > COMPACT;
  const rows = tasks.map((task) => {
    const state = task.paused_at != null ? "paused" : task.status === "waiting" ? waitsForMe(task) ? "needs_you" : "waiting" : taskStates[task.status];
    return {task, state};
  });
  if (dense) rows.sort((a, b) => Object.keys(stateLabels).indexOf(a.state) - Object.keys(stateLabels).indexOf(b.state));
  const all = showAllTasks === issue.key || !dense || rows.length - TASKS_FIRST <= 2;
  const drawn = (all ? rows : rows.slice(0, TASKS_FIRST)).map(({task, state}) => {
    const waiting = task.status === "waiting" ? task.waits.at(-1) : null;
    const note = waiting ? (state === "waiting" && waiting.on ? `Asked ${waiting.on}: ` : "") + waiting.reason
      : task.answer ? `${task.answer.by} answered: ${task.answer.text}` : state === "stuck" ? task.detail : "";
    // A test can fail before anybody starts a timer, so its result says when.
    const failed = state === "stuck" && !task.started && issue.standing.text.startsWith(task.name) ? issue.standing.at : null;
    return {
      id: task.id, name: task.name, user: task.user, actor: task.actor, before: task.before, state, label: stateLabels[state], start: task.started || failed, note,
      // Work stops when the task ends, when somebody asks and when a timer stops reporting.
      stop: task.finished || failed || waiting?.start || task.paused_at || (state === "quiet" ? task.expires : data.now),
      waits: task.waits.map((wait) => [wait.start, wait.end]), seconds: task.seconds,
      action: state === "needs_you" ? answerFor(issue, task, "task") : "",
    };
  });
  const button = dense && rows.length - TASKS_FIRST > 2 ? `<p class="buttons"><button class="pill" id="all-tasks">${all ? "Show fewer" : `Show all ${rows.length}`}</button></p>` : "";
  return pictures.steps(drawn, data.now, {span: duration, when: clock}) + button;
}
function simpleHistory(issue) {
  // Bookkeeping has no words of its own, and a step that ended says so itself. Full has both.
  const told = issue.events.filter((event) => event.label !== event.kind && event.kind !== "begin");
  const rows = told.slice(0, 6).map((event) => ({
    at: event.at, id: event.position,
    title: esc([event.label, (event.title || event.text || "").replace(/^#\d+ /, "").slice(0, 160)].filter(Boolean).join(": ")),
    line: (event.actor || "").replace(" / ", " and "),
  }));
  return rows.length ? happened(rows) : '<p class="note">Nothing yet.</p>';
}
function issueSimple(issue) {
  const link = (pull) => pull.url ? `<a href="${esc(pull.url)}" target="_blank" rel="noopener noreferrer">${esc(pull.title || pull.ref)}</a>` : esc(pull.title || pull.ref);
  const pulls = issue.prs.length ? pictures.tile("ways", "Pull requests", `<ul class="ways">${issue.prs.map((pull) => pictures.way(pull, link(pull))).join("")}</ul>`, "wide") : "";
  const history = pictures.tile("history", "What happened", `${simpleHistory(issue)}<p class="buttons"><button class="pill" id="see-full">See everything</button></p>`, "aside");
  return catchup(issue) + framed(beside(pictures.tile("steps", "Who did what", simpleTasks(issue), "wide") + pulls, history));
}
// A finished task lands in Done where somebody can see it. Reduced motion keeps it still.
let finishedBefore = null;
function celebrate(issue) {
  const now = new Set(issue.tasks.filter((task) => !task.children.length && task.status === "done").map((task) => task.id));
  if (finishedBefore?.key === issue.key) {
    for (const id of now) {
      if (!finishedBefore.done.has(id)) document.querySelector(`[data-focus-task="${id}"]`)?.classList.add("landed");
    }
  }
  finishedBefore = {key: issue.key, done: now};
}

// Everything that this page can show or hide for the current view.
function showControls(page) {
  const list = ["issues", "projects", "people"].includes(page);
  const total = page === "projects" ? countAll(data.counts || {}) : page === "people" ? countAll(data.kinds || {}) : data.issues || 0;
  const find = page === "issues" ? total > 0 : list ? total > COMPACT || searching() : ["activity", "team"].includes(page);
  const show = {
    "#search": find,
    "#project-filter": ["issues", "briefing", "activity", "team"].includes(page) && (page !== "issues" || total > 0),
    "#issue-order": page === "issues" && total > 0,
    "#chips": find && list || ["project", ...drillPages].includes(page) && data.full === false,
    "#pick-status": page === "issues" && total > 0,
    "#detail-switch": ["projects", "people", "project", "milestone", "portfolio", "work"].includes(page),
  };
  for (const [selector, shown] of Object.entries(show)) $(selector).hidden = !shown;
  $("#controls").hidden = !Object.values(show).some(Boolean);
  $("#search").placeholder = {projects: "Search by project or person", people: "Search by name or issue", issues: "Search by name, number or person",
    activity: "Search activity", team: "Search the report"}[page] || "Search";
}
