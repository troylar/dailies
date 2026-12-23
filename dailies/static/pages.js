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
  box.innerHTML = html;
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

function chips(rows, chosen) {
  fill("chips", rows.map(([value, label, count]) => `<button class="pill" id="show-${value || "all"}" data-show="${value}"
    aria-pressed="${value === chosen}">${esc(label)} <b>${count}</b></button>`).join(""));
}
const countAll = (counts, skip = "") => Object.entries(counts).reduce((sum, [name, count]) => sum + (name === skip ? 0 : count), 0);

function groupView(group, row, noun) {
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
    ${quiet}${rows.length ? `<ul class="rows">${rows.map(row).join("")}</ul>` : ""}${buttons ? `<p class="buttons">${buttons}</p>` : ""}</section>`;
}
function groupList(report, row, noun, empty) {
  const body = report.groups.map((group) => groupView(group, row, noun)).join("");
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
  return groupList(data, projectRow, "project", noMatch("projects"));
}

const placeNames = {pinned: "Pinned", deprioritized: "Later"};
function issueRow(row, index, inProject = false) {
  const solid = row.state === "needs_you" && (data.full || index < NEEDS_FIRST);
  const fact = inProject ? row.text : [row.project || "No project", row.key].join(" · ");
  const place = placeNames[row.place];
  const due = row.due ? `Due ${date(new Date(row.due + "T00:00") / 1000)}` : "";
  return `<li class="row ${solid ? "needs" : ""}">${stateMark(row.state, row.label)}
    <div class="what"><h3>${issueLink(row, (inProject ? "member-" : "issue-") + row.key)}${row.unread && !demoSeen.has(row.key) ? '<b class="tag">New</b>' : ""}${
      place ? `<b class="tag">${place}</b>` : ""}</h3><p title="${esc(fact)}">${esc(fact)}</p></div>
    <span class="count">${[due, tasksDone(row)].filter(Boolean).join(" · ")}</span></li>`;
}
const stateLabels = {needs_you: "Needs you", stuck: "Stuck", working: "Working", waiting: "Waiting", quiet: "Quiet", next: "Next up", todo: "Not started", paused: "Paused", done: "Done"};
function issueChips() {
  const open = countAll(data.counts, "done");
  chips([["", "Open", open], ...Object.entries(stateLabels).filter(([name]) => data.counts[name] || data.chosen === name)
    .map(([name, label]) => [name, label, data.counts[name] || 0])], data.chosen || "");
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

function goalRow(goal) {
  const facts = [
    goal.total && !goal.left ? `All ${many(goal.total, "task")} done` : goal.total ? `${many(goal.left, "task")} left` : "No tasks yet",
    goal.blocked ? `${goal.blocked} stuck` : "",
  ].filter(Boolean).join(" · ");
  return `<li class="goal"><div><h3><a id="goal-${esc(goal.id)}" href="${esc(hash({view: "portfolio", project: goal.project, milestone: goal.id}))}" data-open-goal="${esc(goal.id)}">${esc(goal.name)}</a></h3>
    ${goal.percent === null ? "" : `<b>${goal.percent}%</b>`}</div>${goal.total ? bar(goal, goal.name) : ""}
    <p>${goal.percent === null && goal.total ? "Tasks were removed or split, so the plan needs a review. " : ""}${facts}</p></li>`;
}
function happened(rows) {
  return `<ul class="happened">${rows.map(({at, title, line, id = ""}) => `<li${id ? ` data-happened="${esc(id)}"` : ""}>
    <time datetime="${stamp(at).toISOString()}" title="${esc(stamp(at).toLocaleString())}">${esc(clock(at))}</time>
    <div><h3>${title}</h3>${line ? `<p>${esc(line)}</p>` : ""}</div></li>`).join("")}</ul>`;
}
const projectNeeds = (count) => count ? ` ${many(count, "issue")} need${count === 1 ? "s" : ""} you` : "";
function projectHeader(done, total) {
  setHeader({
    title: projectName, crumb: back("All projects", `href="${hash({view: "portfolio"})}" data-project=""`),
    line: esc(total ? `${done} of ${many(total, "task")} done.${projectNeeds(data.waiting)}` : "No tasks yet"),
    share: total ? done / total : 0, ask: `What’s left before ${projectName} is done?`,
  });
}
function projectPage() {
  projectHeader(data.done, data.total);
  issueChips();
  const finished = data.finished;
  const more = finished.total - finished.issues.length;
  const goals = data.milestones;
  const loose = data.unplanned ? `<p class="note">${many(data.unplanned, "open task")} not in a milestone yet.</p>` : "";
  return `<div class="columns"><div>
    ${groupList(data, (row, index) => issueRow(row, index, true), "issue", noMatch("issues"))}
    <section class="group-block"><h2>Done ${esc(data.period.label)}</h2>${finished.issues.length
      ? happened(finished.issues.map((row) => ({at: row.at, title: issueLink(row, "finished-" + row.key), line: row.text})))
      : '<p class="note">Nothing was reported as finished.</p>'}${more > 0 ? `<p class="note">${many(more, "more issue")}.</p>` : ""}</section></div>
    <section class="group-block"><h2>Milestones</h2>${goals.length ? `<ul>${goals.map(goalRow).join("")}</ul>`
      : '<p class="note">No milestones yet. Ask your assistant to propose some.</p>'}${loose}</section></div>`;
}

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
  return groupList(data, personRow, "person", noMatch("people")).replaceAll("persons", "people");
}

function morePage() {
  setHeader({title: "Everything else", line: "Every page of Dailies is here", ask: "Make me a dashboard of everything that’s stuck"});
  const local = !window.dailiesSnapshot && !data.demo;
  const item = (id, title, line, attributes = "") => `<li><button id="more-${id}" ${attributes}><b>${title}</b><span>${line}</span></button></li>`;
  const page = (view, title, line) => item(view, title, line, `data-view="${view}"`);
  const groups = [
    ["Work", [
      page("work", "Issues", "Every issue, to search, filter and sort"),
      local && item("inbox", "Inbox", inboxLine),
      local && item("dashboards", "Dashboards", "Views you’ve put together and saved"),
      page("team", "Team report", "Shared progress by feature and person"),
    ]],
    ["Activity", [
      page("briefing", "Daily summary", "Today’s work, ready to paste into a standup"),
      page("activity", "Assistant timeline", "What each assistant ran, minute by minute"),
    ]],
    ["Settings", [
      item("appearance", "Appearance", "Light, dark or match your computer"),
      !$("#tool-links").hidden && item("links", "Your other tools", "Links to Sightline and Flightdeck"),
      local && item("storage", "Local storage", "How much space Dailies uses"),
    ]],
    ["Help", [
      item("help", "Using Dailies", "Shortcuts and how updates arrive"),
      item("news", "What’s new", esc(newsLine)),
      data.demo && item("tour", "Take the tour", "Sample work to click through"),
    ]],
  ];
  return `<div class="more">${groups.map(([name, items]) => `<section><h2>${name}</h2><ul>${items.filter(Boolean).join("")}</ul></section>`).join("")}</div>`;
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
  const shown = all ? rows : rows.slice(0, TASKS_FIRST);
  return `<ul class="rows">${shown.map(({task, state}) => {
    const who = listed([...new Set([task.user, task.actor].filter(Boolean))]);
    const line = state === "done" ? [who, task.finished && clock(task.finished)].filter(Boolean).join(", ")
      : ["waiting", "needs_you"].includes(state) && task.waits.length ? task.waits.at(-1).reason
        : task.answer ? `${task.answer.by} answered: ${task.answer.text}` : who || "No owner yet";
    return `<li class="row task-line ${state === "needs_you" ? "needs" : ""}" data-focus-task="${task.id}" data-state="${state}" tabindex="-1">${stateMark(state, stateLabels[state])}
      <div class="what"><h3 title="${esc(task.name)}">${esc(task.name)}</h3><p>${esc(line)}</p></div>${state === "needs_you" ? answerFor(issue, task, "task") : ""}</li>`;
  }).join("")}</ul>${dense && rows.length - TASKS_FIRST > 2 ? `<p class="buttons"><button class="pill" id="all-tasks">${all ? "Show fewer" : `Show all ${rows.length}`}</button></p>` : ""}`;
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
  return `${catchup(issue)}<div class="columns"><section class="group-block list ${issue.tasks.length > COMPACT ? "dense" : "roomy"}"><h2>Tasks</h2>${simpleTasks(issue)}</section>
    <section class="group-block"><h2>What happened</h2>${simpleHistory(issue)}
    <p class="buttons"><button class="pill" id="see-full">See everything</button></p></section></div>`;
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
    "#chips": find && list || page === "project" && !data.full,
    "#pick-status": page === "issues" && total > 0,
    "#detail-switch": ["project", "portfolio", "work"].includes(page),
  };
  for (const [selector, shown] of Object.entries(show)) $(selector).hidden = !shown;
  $("#controls").hidden = !Object.values(show).some(Boolean);
  $("#search").placeholder = {projects: "Search by project or person", people: "Search by name or issue", issues: "Search by name, number or person",
    activity: "Search activity", team: "Search the report"}[page] || "Search";
}
