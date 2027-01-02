"use strict";
// Every fact and every word about status comes from the server. This file only draws them.
const $ = (selector) => document.querySelector(selector);
const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
const REFRESH = 5000;
const AWAY = 30 * 60; // Seconds without this page open before the next look counts as a new visit.
const FIRST_CARDS = 8;
const protectedWorkspace = document.documentElement.hasAttribute("data-protected");
const sharedServer = document.documentElement.hasAttribute("data-server");
// The shared server draws one project's own page with this file too.
const projectView = location.pathname === "/project";
// A project's page has no full view, so no picture there offers to be read in words.
if (projectView) pictures.words(false);
const stateLabels = {needs_you: "Needs you", stuck: "Stuck", waiting: "Waiting", working: "Working", quiet: "Quiet", next: "Next up", todo: "Not started", paused: "Paused", done: "Done"};
let chosenState = "";
const opens = new Map(); // How often somebody pressed a group's button on a project.
const shapes = {
  needs_you: '<path d="M10 0 20 10 10 20 0 10z" fill="currentColor"/><path d="M10 5v6M10 13v2" stroke="var(--mark)" stroke-width="2.2"/>',
  stuck: '<path d="M10 1.5 19 18H1z" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 7v5M10 14v1.8" stroke="currentColor" stroke-width="2"/>',
  working: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 2a8 8 0 0 1 0 16z" fill="currentColor"/>',
  waiting: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 5v5h4" fill="none" stroke="currentColor" stroke-width="2"/>',
  quiet: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="3 3"/>',
  next: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/>',
  paused: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M8 6.5v7M12 6.5v7" stroke="currentColor" stroke-width="2"/>',
  done: '<circle cx="10" cy="10" r="9" fill="currentColor"/><path d="m6 10 3 3 5-6" fill="none" stroke="var(--mark)" stroke-width="2.2"/>',
};
function remembered(name) {
  try { return localStorage.getItem("dailies.now." + name); } catch (_) { return null; }
}
function remember(name, value) {
  try { localStorage.setItem("dailies.now." + name, value); } catch (_) {
    // The page still works. It just starts from the defaults next time.
  }
}
function setTheme(value) {
  if (value === "light" || value === "dark") document.documentElement.dataset.theme = value;
  else delete document.documentElement.dataset.theme;
}
// start.js has already set this browser's copy. The shared setting arrives with the first report.

const route = new URLSearchParams(location.hash.slice(1));
// The shared server opens on every project, then keeps the choice made last.
if (sharedServer && !projectView && !route.has("project") && remembered("project")) route.set("project", remembered("project"));
// A project's own page has no control for the time.
const ranges = [...($("#since")?.options || [])].map((option) => option.value);
let report = null;
let tag = null;
let request = 0;
let lastVisit = null;
let detail = remembered("detail") === "full" ? "full" : "simple";
let since = ranges.includes(remembered("since")) ? remembered("since") : "overnight";
let allCards = false;
let allNeeds = false;
let questionRows = 50;
let feedRows = projectView ? 12 : 3;
let allGoals = false;
const hiddenPictures = new Set((remembered("hidden") || "").split(",").filter(Boolean));
const toggled = new Set(); // Issues opened in Simple or closed in Full.

function readVisit() {
  const seen = Number(remembered("seen"));
  const now = Date.now() / 1000;
  // A reload keeps the visit it belongs to, so the list does not empty itself.
  let kept = null;
  try { kept = Number(sessionStorage.getItem("dailies.now.visit")) || null; } catch (_) {}
  lastVisit = seen && now - seen > AWAY ? seen : kept;
  if (lastVisit && now - lastVisit > 31 * 86400) lastVisit = null;
  try { if (lastVisit) sessionStorage.setItem("dailies.now.visit", lastVisit); } catch (_) {}
  if (projectView) return;
  $('#since [value="visit"]').hidden = !lastVisit;
  if (since === "visit" && !lastVisit) since = "overnight";
}
const plural = (count, noun) => `${count} ${noun}${count === 1 ? "" : "s"}`;
function age(at) {
  const minutes = Math.max(0, Math.floor((report.at - at) / 60));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)} h ago`;
  return plural(Math.floor(minutes / 1440), "day") + " ago";
}
function clock(at) {
  const day = new Date(at * 1000);
  const time = day.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"});
  return day.toDateString() === new Date(report.at * 1000).toDateString()
    ? time : day.toLocaleDateString([], {month: "short", day: "numeric"}) + ", " + time;
}
// A due date is a calendar day. Read it as local, or it moves by a day west of Greenwich.
const day = (value) => new Date(value + "T00:00").toLocaleDateString([], {month: "short", day: "numeric"});
// The shared server can have one key in two projects. It then sends the project and the real key.
const placed = (key) => report.keys?.[key] || [report.project, key];
const issueUrl = (key) => {
  if (!sharedServer) return "/#" + new URLSearchParams({view: "work", issue: key});
  const [project, issue] = placed(key);
  return "/#" + new URLSearchParams({view: "work", issue, project});
};
const projectUrl = (name, milestone) => sharedServer && !milestone ? "/project#" + new URLSearchParams({project: name})
  : "/#" + new URLSearchParams({view: "portfolio", project: name, ...(milestone ? {milestone} : {})});
const link = (url, text, id) => `<a href="${esc(url)}"${id ? ` id="${esc(id)}"` : ""}>${esc(text)}</a>`;
const people = (who) => who.map((one) =>
  (detail === "full" || sharedServer) && one.user && one.user !== one.actor ? `${nameOf(one.actor)} for ${nameOf(one.user)}` : nameOf(one.actor || one.user)).filter(Boolean).join(", ");
const where = (row) => [detail === "full" ? row.key : null, report.project ? null : row.project].filter(Boolean).join(" · ");

function card(row) {
  const who = people(row.who);
  // A quiet issue names its last sign of life. The others say when their state began or was confirmed.
  // A change sent too late to time says when it arrived only as the last word heard.
  const when = row.untimed ? row.state === "needs_you" ? "time unknown" : "Last heard " + age(row.at)
    : row.state === "quiet" ? "Last update " + age(row.at) : age(row.at);
  const line = row.state === "needs_you" && who ? asks(who, row.text, row.question)
    : ["working", "quiet"].includes(row.state) && who ? `${who}: ${row.text}` : row.text;
  // Only a request keeps its time, because one issue can have several. Other times move with each
  // report, and an ID that moves would lose keyboard focus.
  const id = row.state === "needs_you" ? `ask-${row.key}-${row.at}` : `card-${row.key}`;
  return `<li class="card${row.state === "needs_you" ? " needs" : ""}">
    <p class="state"><svg viewBox="0 0 20 20" aria-hidden="true">${
      shapes[row.state]
    }</svg>${esc(row.label)}<span title="${esc(row.untimed ? when : clock(row.at))}">${esc(when)}</span></p>
    <h3 title="${esc(row.title)}">${row.key ? link(issueUrl(row.key), row.title, id) : esc(row.title)}</h3>
    ${where(row) ? `<p class="where">${esc(where(row))}</p>` : ""}
    ${row.team ? `<p class="where">For someone on the team. It asked for ${esc(nameOf(row.on))}.</p>` : ""}
    <p>${esc(line)}</p>${row.state === "needs_you" && answers(row) ? askButton(row, id) : ""}</li>`;
}
function nowSection({needs_you: needs, items, counts}) {
  const cards = [...needs, ...items];
  if (!cards.length) return '<p class="plain">Nobody has reported work in progress.</p>';
  // What needs this person always comes first. A long list of requests keeps its count on its own button.
  const asks = needs.length < 5 || allNeeds || allCards ? needs : needs.slice(0, 3);
  const first = Math.max(FIRST_CARDS, asks.length);
  const folded = [...asks, ...items].slice(0, first);
  const shown = allCards ? cards : folded;
  const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
  const more = needs.length > 4 && !allCards
    ? `<button type="button" class="button" id="all-needs" aria-expanded="${allNeeds}">${
      allNeeds ? "Show fewer requests" : `Show all ${counts.needs_you.toLocaleString()} that need you`}</button> ` : "";
  const button = cards.length > (allCards ? FIRST_CARDS : folded.length)
    ? `<button type="button" class="button" id="all-cards" aria-expanded="${allCards}">${allCards ? "Show fewer" : total > cards.length ? `Show ${cards.length} of ${total}` : `Show all ${total}`}</button>` : "";
  const rest = allCards && total > cards.length ? `<p class="where">${total - cards.length} more in Issues.</p>` : "";
  return `<ul class="cards${shown.length > 20 ? " compact" : ""}">${shown.map(card).join("")}</ul>${rest}${more}${button}`;
}
function doneRow(row) {
  const open = toggled.has(row.key) !== (detail === "full");
  const updates = row.items.length + row.more;
  const items = row.items.map((item) => {
    const kind = {task: "Finished", commit: "Commit", merged: "Merged", stage: "Confirmed", moved: "Moved"}[item.kind];
    const who = people([item]);
    return `<li><span><b>${kind}</b> ${item.url ? link(item.url, item.text) : esc(item.text)}${
      detail === "full" && who ? ` <span class="quiet">${esc(who)}</span>` : ""}</span><span class="quiet">${item.untimed ? "Time unknown" : esc(clock(item.at))}</span></li>`;
  }).join("");
  return `<li class="row"><h3>${link(issueUrl(row.key), row.title, "done-" + row.key)}</h3>
    <span class="quiet time">${row.untimed ? "Time unknown" : esc(clock(row.at))}</span>
    <p class="quiet">${detail === "full" ? esc(row.key) + " · " : ""}${esc(row.text)}${row.delivered ? " · Delivered" : ""}</p>
    <button type="button" class="more" id="more-${esc(row.key)}" data-key="${esc(row.key)}" aria-expanded="${open}" aria-label="${
      open ? "Hide" : "Show"} ${plural(updates, "update")} for ${esc(row.title)}">${open ? "Hide" : plural(updates, "update")}</button>
    ${open ? `<ul class="items">${items}${row.more ? `<li class="quiet">${row.more} more in the issue</li>` : ""}</ul>` : ""}</li>`;
}
function doneSection(done, period, gaps) {
  const groups = new Map();
  for (const row of done.issues) groups.set(row.project, [...(groups.get(row.project) || []), row]);
  const label = since === "visit" ? "since your last visit" : period.label;
  let body = [...groups].map(([name, rows]) =>
    `${report.project ? "" : `<p class="group">${esc(name)}</p>`}<ul>${rows.map(doneRow).join("")}</ul>`).join("");
  if (!body) {
    body = `<p class="empty">Nothing was reported as finished.${gaps.length ? " Some sources are missing or old, so check below." : ""}</p>`;
  }
  const hidden = done.total - done.issues.length;
  return `<h2>Done ${esc(label)}</h2>${body}${hidden > 0 ? `<p class="empty quiet">${plural(hidden, "more issue")}. Choose a project or a shorter period to see them.</p>` : ""}`;
}
function goalRow(goal) {
  const review = goal.percent === null && goal.total;
  const facts = [
    goal.total ? `${goal.done} of ${plural(goal.total, "task")}` : "No tasks yet",
    goal.blocked ? `${goal.blocked} stuck` : null,
    goal.due ? "due " + day(goal.due) : "No date set",
    report.project ? null : goal.project,
  ].filter(Boolean).join(" · ");
  return `<li class="goal"><div><h3>${link(projectUrl(goal.project, goal.id), goal.name, `goal-${goal.project}-${goal.id}`)}</h3>${
    goal.percent === null ? "" : `<b>${goal.percent}%</b>`}</div>${
    goal.total ? `<progress max="${goal.total}" value="${goal.done}" aria-label="${esc(goal.name)}"></progress>` : ""}
    <p class="quiet">${review ? "Tasks were removed or split, so the plan needs a review. " : ""}${esc(facts)}</p></li>`;
}
function nextSection(next) {
  const goals = next.milestones.map(goalRow).join("");
  const loose = next.unplanned.reduce((sum, row) => sum + row.tasks, 0);
  const count = detail === "full" ? next.issues.length : 5;
  const issues = next.issues.slice(0, count).map((row) => `<li class="row"><h3>${link(issueUrl(row.key), row.title, "next-" + row.key)}</h3>
    <span class="quiet time">${row.due ? (row.overdue ? "Overdue, " : "Due ") + esc(day(row.due)) : ""}</span>
    <p class="quiet">${esc([where(row), row.text].filter(Boolean).join(" · "))}</p></li>`).join("");
  const target = "/#" + new URLSearchParams({view: "work", status: "open", ...(report.project ? {project: report.project} : {})});
  return `<h2>Next</h2>${goals ? `<ul>${goals}</ul>` : '<p class="empty quiet">No milestones yet.</p>'}${
    loose ? `<p class="empty quiet">Not counted above: ${plural(loose, "open task")} outside any milestone.</p>` : ""}${
    issues ? `<h2 class="open">Next up</h2><ul>${issues}</ul>` : ""}${
    next.open ? link(target, `See all ${plural(next.open, "open issue")}`, "all-open").replace("<a", '<a class="all"') : ""}`;
}

// Simple draws these. Everything they leave out is in Full.
const choices = [
  ["questions", "Questions and stuck work", "chat"], ["projects", "Projects", "flag"], ["feed", "What’s happening", "clock"],
  ["people", "Who’s on what", "people"], ["finished", "What got finished", "moon"], ["pulls", "Pull requests", "branch"], ["goals", "Milestones", "chart"],
];
const behind = (view, choice) => `href="${esc("/#" + new URLSearchParams({view, ...choice, ...(report.project ? {project: report.project} : {})}))}"`;
// The shared server has no page behind a person, a stage or a bar.
const to = {
  ...(sharedServer ? {} : {
    person: (name) => behind("person", {name}),
    pulls: (stage) => behind("pulls", {stage, since: since === "visit" ? new Date(lastVisit * 1000).toISOString() : since}),
    finished: (from, until) => behind("finished", {from: Math.floor(Math.max(from, report.period.since)), ...(until ? {to: Math.floor(until)} : {})}),
  }),
  issue: (key) => `href="${esc(issueUrl(key))}"`,
  project: (name) => `href="${esc(projectUrl(name))}"`,
  goal: (name, id) => `href="${esc(projectUrl(name, id))}"`,
  projects: 'href="/#view=portfolio"',
  people: 'href="/#view=people"',
};
const hour = (at) => {
  const moment = new Date(at * 1000);
  return moment.toLocaleTimeString([], {hour: "numeric", ...(moment.getMinutes() ? {minute: "2-digit"} : {})});
};
const time = (at) => new Date(at * 1000).toLocaleTimeString([], {hour: "numeric", minute: "2-digit"});
function dayName(at) {
  const days = Math.round((new Date(report.at * 1000).setHours(0, 0, 0, 0) - new Date(at * 1000).setHours(0, 0, 0, 0)) / 86400000);
  return !days ? "" : days === 1 ? "Yesterday" : new Date(at * 1000).toLocaleDateString([], {weekday: "short", month: "short", day: "numeric"});
}
const periodLabel = () => since === "visit" ? "since your last visit" : report.period.label;
// On the shared server only people who may change a project can answer in it.
// An owner adds projects themselves, so they are never told to ask a manager.
let owner = null;
function noProjects() {
  if (owner === null) {
    owner = false;
    fetch("/api/session").then((reply) => reply.ok ? reply.json() : null).then((me) => {
      owner = Boolean(me?.owner);
      if (owner) put("now", `<p class="plain">${noProjects()}</p>`);
    }).catch(() => { owner = null; });
  }
  return owner ? 'You have no projects yet. <a href="/#view=portfolio">Add your first project</a>.'
    : "You are not on a project yet. Ask a manager to add you.";
}
const answers = (row) => !sharedServer || Boolean(report.answering?.includes(row.project));
function askButton(row, id, label, fill = "") {
  if (!answers(row)) return "";
  const [project, key] = sharedServer ? placed(row.key) : [null, row.key];
  return answerButton(id, {key, ...(project ? {project} : {}), task: row.task, name: row.task_name, at: row.at, question: row.question,
    ...row.who[0], viewer: report.viewer, can: Boolean(report.canAnswer)}, label, fill);
}
function pictureSection() {
  const drawn = report.pictures;
  const show = (name) => !hiddenPictures.has(name);
  const goals = report.next.milestones.filter((goal) => goal.left || !goal.total);
  const ask = askButton;
  const needs = show("questions") ? report.now.needs_you : [];
  const stuck = show("questions") ? drawn.stuck : [];
  const top = split.lead(needs, report.now.counts.needs_you, {to, ask, open: allNeeds, rows: questionRows, now: report.at});
  const today = !report.day ? "" : show("people")
    ? split.day(report.day, {to, ask, projects: !report.project, led: needs.length > 0, stuck, label: "Today", fold: true})
    : pictures.questions([], stuck, {to, total: stuck.length});
  const finished = show("finished") && drawn.finished.total ? pictures.finished(drawn.finished, {label: periodLabel(), hour, day: (at) => new Date(at * 1000).toLocaleDateString([], {month: "short", day: "numeric"}), to}) : "";
  const feed = show("feed") ? pictures.feed(drawn.feed, {to, when: (at) => report.at - at < 3600 ? `${Math.max(1, Math.floor((report.at - at) / 60))} min` : time(at),
    day: dayName, shown: feedRows, earlierLabel: "Show more"}) : "";
  const first = show("projects") && !report.project ? pictures.projects(drawn.projects, to) : "";
  const ahead = [
    first,
    show("pulls") ? pictures.pulls(drawn.pulls, {to}) : "",
    show("goals") ? pictures.goals(goals, goals.length + report.next.milestones_total - report.next.milestones.length,
      {to, day, title: "Milestones", projects: !report.project, open: allGoals}) : "",
  ].join("");
  const behind = finished + feed;
  const none = top || today || behind || ahead ? "" : '<p class="none">Every picture is hidden. Press Choose pictures to bring them back.</p>';
  // What happened stands on the color side, what is to come on the blank one.
  // With nothing to come there is no blank side to leave empty.
  const sides = behind || ahead ? `<div class="sides${ahead ? "" : " solo"}"><div class="r"><div class="p">${behind}</div>${ahead ? `<div class="f">${ahead}</div>` : ""}</div></div>` : "";
  put("lead", top);
  return `${today}${none}${sides}`;
}
// A project that cannot be read is never counted as quiet.
const unreadLine = () => report.unread?.length ? `Could not read ${report.unread.join(", ")}. ${report.unread.length === 1 ? "It is" : "They are"} not counted here.` : "";
function pictureHeadline() {
  const {needs_you: needs, stuck, working} = report.now.counts;
  if (report.unread?.length && !needs) return ["Not every project could be read", report.headline];
  const team = report.now.needs_you.filter((row) => row.team).length;
  if (team && team === needs) return [`${plural(team, "question")} for someone on the team`, report.headline];
  return [
    needs ? `${plural(needs, "thing")} need${needs === 1 ? "s" : ""} you` : stuck ? `${stuck} stuck, nothing needs you` : working ? `${working} being worked on, nothing needs you` : "Nothing needs you",
    needs ? `${working || "None"} being worked on, ${stuck ? stuck + " stuck" : "nothing stuck"}` : report.headline,
  ];
}
function readInWords(section) {
  detail = "full";
  remember("detail", detail);
  draw();
  const place = document.getElementById(section);
  place.tabIndex = -1;
  place.focus();
  place.scrollIntoView();
}
function choosePictures() {
  const box = $("#choose");
  $("#choices").innerHTML = choices.map(([name, title, icon]) => `<label>${pictures.icon(icon)}<span>${title}</span><input type="checkbox" value="${name}"${
    hiddenPictures.has(name) ? "" : " checked"}></label>`).join("");
  box.showModal();
}
function gapSection(gaps) {
  return gaps.length ? `<h2>Could be missing</h2><ul>${gaps.map((gap) => `<li>${esc(gap.text)}</li>`).join("")}</ul>` : "";
}
const drawn = {};
// Replace a section only when it changed, and put focus back where it was.
function put(id, html) {
  if (drawn[id] === html) return;
  drawn[id] = html;
  const box = $("#" + id);
  const focused = box.contains(document.activeElement) ? document.activeElement.id : "";
  redraw(box, html);
  if (focused) document.getElementById(focused)?.focus({preventScroll: true});
}
function drawShare({done, total, percent}, noun = "milestone task") {
  // Without an approved milestone there is no whole to show a share of.
  $("#share").hidden = !total;
  if (!total) return;
  setText($("#share-words"), `${done.toLocaleString()} of ${total.toLocaleString()} ${noun}${total === 1 ? "" : "s"} done${
    percent === null ? ". A plan needs review." : ""}`);
}
let finished = null; // What this page has already shown as done, and for which choices.
function celebrate() {
  const view = `${report.project || ""} ${since}`;
  const times = new Map(report.done.issues.map((row) => [row.key, row.at]));
  if (finished?.view === view) {
    for (const [key, at] of times) {
      if (!(at > (finished.times.get(key) || finished.at))) continue;
      const row = document.getElementById("done-" + key)?.closest("li");
      row?.classList.add("fresh");
      row?.addEventListener("animationend", () => row.classList.remove("fresh"), {once: true});
    }
  }
  finished = {view, times, at: report.at};
}
function drawPicker() {
  const choices = ["", ...report.projects];
  const picker = $("#project");
  if ([...picker.options].map((option) => option.value).join("\n") !== choices.join("\n")) {
    picker.replaceChildren(...choices.map((name) => new Option(name || "All projects", name)));
  }
  picker.value = report.project || "";
}
// Simple and Full are two pages at one address, so only one of them is ever drawn.
function simplePage(simple) {
  document.body.classList.toggle("simple", simple);
  $("#line").hidden = !simple;
  $("#pictures").hidden = !simple;
  $("#choose-pictures").hidden = !simple;
  $("#project-filter").hidden = simple && !sharedServer && !report.project;
  $("#unread").textContent = unreadLine();
  $("#unread").hidden = !report.unread?.length;
  for (const id of simple ? ["now", "done", "next"] : ["lead", "pictures"]) put(id, "");
  if (simple) {
    $("#share").hidden = true;
    finished = null;
  }
}
// One project: who is on what today, its issues, then what happened and what is to come.
function issueList() {
  const counts = report.counts;
  const choices = [["", "Open", Object.entries(counts).reduce((sum, [name, count]) => sum + (name === "done" ? 0 : count), 0)],
    ...Object.entries(stateLabels).filter(([name]) => counts[name] || chosenState === name).map(([name, label]) => [name, label, counts[name] || 0])];
  const filters = choices.map(([value, label, count]) => `<button type="button" id="show-${value || "all"}" data-show="${value}"
    aria-pressed="${value === chosenState}">${esc(label)} ${count.toLocaleString()}</button>`).join("");
  const shown = report.groups.flatMap((group) => group.rows);
  const rows = shown.map((row) => pictures.issueRow(row, to.issue(row.key), {
    tags: `${row.team ? '<b class="tag">For someone on the team</b>' : ""}${row.due ? `<b class="tag">Due ${esc(day(row.due))}</b>` : ""}`,
    facts: row.pulls || []})).join("");
  const buttons = report.groups.map((group) => {
    const presses = opens.get(group.id) || 0;
    const label = group.label.toLowerCase();
    return `${group.count > group.rows.length ? `<button type="button" class="pill" id="open-${group.id}" data-open="${group.id}">${
      group.rows.length ? `More of ${group.count}` : `Show ${group.count}`} ${esc(label)}</button>` : ""}${
      presses ? `<button type="button" class="pill" id="close-${group.id}" data-close-group="${group.id}">Show fewer ${esc(label)}</button>` : ""}`;
  }).join("");
  const nothing = rows || buttons ? "" : '<div class="r"><div class="p"><p>No issues here.</p></div><div class="f"></div></div>';
  return `<section class="today issues" aria-labelledby="tile-issues"><div class="r filters"><div class="p"><h2 id="tile-issues">Issues</h2>
    <span class="flt" role="group" aria-label="Show issues">${filters}</span></div><div class="f"></div></div>
    ${rows ? `<ul>${rows}</ul>` : nothing}${buttons ? `<div class="r end"><div class="p buttons">${buttons}</div><div class="f"></div></div>` : ""}
    <div class="key"><div class="p">${pictures.stripKeys(shown)}</div><div class="f"></div></div></section>`;
}
function drawProject() {
  const {done = 0, total = 0, waiting = 0} = report;
  setText($("#headline"), report.name);
  document.title = `Dailies · ${report.name}`;
  $("#crumb").replaceChildren(...[["All projects", {view: "portfolio"}], ["Issues", {view: "work", project: report.name}], ["Milestone plan", {view: "portfolio", project: report.name}]].map(([text, at]) =>
    Object.assign(document.createElement("a"), {href: "/#" + new URLSearchParams(at), textContent: text})));
  $("#line").hidden = false;
  if (report.empty) {
    setText($("#line"), "Work shows up here when somebody adds it.");
    put("pictures", "");
    return;
  }
  // The count of finished tasks stands beside this line.
  setText($("#line"), waiting ? `${plural(waiting, "issue")} need${waiting === 1 ? "s" : ""} you` : total ? "Nothing needs you here" : "No tasks yet");
  drawShare({done, total, percent: total ? Math.floor(100 * done / total) : 0}, "task");
  const drawn = report.pictures;
  const goals = report.milestones;
  const note = goals.length ? "" : "No milestones yet.";
  const next = [
    pictures.goals(goals, report.milestones_total, {to, day, title: "Milestones", projects: false, open: allGoals, note}),
    pictures.pulls(drawn.pulls, {to}),
  ].join("");
  const feed = pictures.feed(drawn.feed, {to, title: "What happened", day: dayName, shown: feedRows,
    when: (at) => report.at - at < 3600 ? `${Math.max(1, Math.floor((report.at - at) / 60))} min` : time(at)});
  put("pictures", split.day(report.day, {to, ask: askButton, label: "Today", needs: drawn.needs_you, stuck: drawn.stuck}) + issueList()
    + `<div class="sides"><div class="r"><div class="p">${feed}</div><div class="f">${next}</div></div></div>`);
}
function draw() {
  if (projectView) return drawProject();
  // Without a database there is no report at all.
  const empty = report.empty !== false && !report.unread?.length;
  $("#controls").hidden = empty;
  $("#ask").hidden = empty || sharedServer;
  if (empty) {
    $("#share").hidden = true;
    $("#headline").textContent = "Nothing here yet";
    if (sharedServer) {
      $("#controls").hidden = !report.projects.length;
      $("#unread").hidden = true;
      drawPicker();
      put("now", `<p class="plain">${report.projects.length ? "Work shows up here when somebody adds it." : noProjects()}</p>`);
      for (const id of ["done", "next", "gaps"]) put(id, "");
      simplePage(false);
      return;
    }
    simplePage(false);
    put("now", '<p class="plain">Add your first piece of work and it shows up here.</p>');
    put("done", `<div class="start"><h2>Start with one piece of work</h2><p>Run this in a terminal, with your own words.</p>
      <code>dailies plan WEB-1 "Update the sign-up page" --project Website</code>
      <p>This page updates by itself.</p></div>`);
    put("next", "");
    put("gaps", "");
    return;
  }
  if (!report.now) {
    // No project could be read, so there is nothing to count and nothing to call quiet.
    simplePage(false);
    $("#share").hidden = true;
    finished = null;
    drawPicker();
    $("#since").value = since;
    $(`[name="detail"][value="${detail}"]`).checked = true;
    const all = report.project || report.unread.length === report.projects.length;
    setText($("#headline"), all ? `Can’t read ${report.project || "your projects"}` : "Not every project could be read");
    put("now", '<p class="plain">Nothing here is counted as quiet. This page tries again by itself.</p>');
    for (const id of ["done", "next", "gaps"]) put(id, "");
    return;
  }
  const simple = detail !== "full";
  simplePage(simple);
  drawPicker();
  $("#since").value = since;
  $(`[name="detail"][value="${detail}"]`).checked = true;
  put("gaps", gapSection(report.gaps));
  if (simple) {
    const [title, line] = pictureHeadline();
    setText($("#headline"), title);
    setText($("#line"), line);
    put("pictures", pictureSection());
    return;
  }
  setText($("#headline"), report.headline);
  put("now", nowSection(report.now));
  put("done", doneSection(report.done, report.period, report.gaps));
  put("next", nextSection(report.next));
  drawShare(report.next);
  celebrate();
}
function followAppearance(setting) {
  // Revision 0 means that nobody has shared a choice yet, so this browser keeps its own.
  if (!setting?.revision) return;
  setTheme(setting.value);
  try { localStorage.setItem("dailies.appearance", setting.value); } catch (_) {
    // The page still follows the shared choice while it is open.
  }
}
async function load() {
  const mine = ++request;
  const project = route.get("project") || "";
  const params = new URLSearchParams({
    ...(projectView ? {} : {view: "now"}), project, since: since === "visit" ? new Date(lastVisit * 1000).toISOString() : since,
  });
  if (chosenState) params.set("state", chosenState);
  if (opens.size) params.set("open", [...opens].map((entry) => entry.join(":")).join(","));
  // The server sends the oldest questions, unless the page is showing all of them. A filter cannot ask
  // for them all, so the page goes back to offering every question.
  if (!split.params(params, allNeeds && !projectView) && !projectView) {
    allNeeds = false;
    questionRows = 50;
  }
  let answered = false;
  let problem = "";
  try {
    const response = await fetch((projectView ? "/api/project?" : "/api/work?") + params, {
      headers: {"X-Dailies": "1", ...(tag ? {"If-None-Match": tag} : {})}, cache: "no-store",
    });
    if (mine !== request) return;
    answered = true;
    if (response.status !== 304) {
      const next = await response.json();
      if (mine !== request) return;
      if (sharedServer && (next.signed_out || next.passkey)) {
        // Never leave work on screen after the sign-in ended.
        document.body.replaceChildren();
        location.replace("/sign-in");
        return;
      }
      if (sharedServer && next.client) {
        location.replace("/#view=client");
        return;
      }
      if (projectView && (response.status === 403 || response.status === 400)) {
        document.querySelector("main").replaceChildren();
        location.replace("/#view=portfolio");
        return;
      }
      if (sharedServer && response.status === 403) {
        // The chosen project is no longer open to this person, so show what still is.
        if (project) {
          choose("project", "");
          return;
        }
        document.querySelector("main").replaceChildren();
        put("now", "");
        location.replace("/#view=portfolio");
        return;
      }
      if (response.status === 400 && project) {
        // A saved link can name a project that was renamed or removed.
        choose("project", "");
        return;
      }
      if (response.status === 503 && next.upgrade) {
        tag = null;
        report = null;
        $("#loading").hidden = true;
        showUpgrade(next.upgrade, $("#work"));
        showPage();
        return;
      }
      if (!response.ok) {
        problem = next.error || "";
        throw new Error(problem);
      }
      hideUpgrade();
      tag = response.headers.get("ETag");
      report = next;
      setNames(next.names);
      if (projectView) {
        // This page's report names one project, and everything on it belongs to that one.
        Object.assign(report, {at: report.now, project: report.name, answering: report.canAnswer ? [report.name] : []});
        document.body.classList.add("simple");
        $("#pictures").hidden = false;
      }
      followAppearance(next.settings?.appearance);
      showTools(next.settings);
      draw();
    }
    split.stale(null);
    $("#loading").hidden = true;
    setText($("#connection"), "");
    if (!document.hidden) remember("seen", Date.now() / 1000);
  } catch (_) {
    if (mine !== request) return;
    if (protectedWorkspace) {
      // Never leave protected work on screen when it can no longer be read.
      document.title = "Dailies · Workspace unavailable";
      document.body.replaceChildren();
      location.replace("/locked.html");
      return;
    }
    tag = null;
    if (!report) $("#headline").textContent = "Can’t read your work";
    // A server that answered is running, so never send the reader to start it.
    const cause = answered
      ? problem || "Dailies is running, but this page could not be drawn. Your work is safe."
      : "Can’t reach Dailies." + (report ? "" : " " + (sharedServer ? "Check your connection." : "Check that dailies web is running."));
    $("#loading").hidden = true;
    if (report) split.stale(report.at);
    else $("#done").innerHTML = split.stopped(Date.now() / 1000, cause);
    setText($("#connection"), `${cause}${report ? ` This is from ${clock(report.at)}.` : ""} Trying again.`);
  }
  showPage();
}
function choose(name, value) {
  if (value) route.set(name, value); else route.delete(name);
  if (name === "project") {
    split.reset();
    if (sharedServer) remember("project", value);
  }
  // Browser history keeps addresses, so a protected project name stays out of them.
  if (!protectedWorkspace) history.replaceState(null, "", "#" + route);
  tag = null;
  load();
}

document.addEventListener("change", ({target}) => {
  if (target.id === "since") {
    since = target.value;
    remember("since", since);
    tag = null;
    load();
  } else if (target.id === "project") {
    choose("project", target.value);
  } else if (target.name === "detail") {
    detail = target.value;
    remember("detail", detail);
    toggled.clear();
    draw();
  } else if (target.closest("#choices")) {
    if (target.checked) hiddenPictures.delete(target.value); else hiddenPictures.add(target.value);
    remember("hidden", [...hiddenPictures].join(","));
    draw();
  }
});
document.addEventListener("click", ({target}) => {
  const button = target.closest("button");
  if (!button) return;
  if (button.dataset.show !== undefined) {
    chosenState = button.dataset.show;
    opens.clear();
    tag = null;
    load();
  } else if (button.dataset.open || button.dataset.closeGroup) {
    if (button.dataset.open) opens.set(button.dataset.open, (opens.get(button.dataset.open) || 0) + 1);
    else opens.delete(button.dataset.closeGroup);
    tag = null;
    load();
  } else if (button.id === "retry") load();
  else if (button.dataset.key) {
    if (!toggled.delete(button.dataset.key)) toggled.add(button.dataset.key);
    draw();
  } else if (button.id === "all-cards") {
    allCards = !allCards;
    draw();
  } else if (button.dataset.words) {
    const name = button.dataset.words;
    if (pictures.toggle(name)) {
      draw();
      document.getElementById("words-" + name).focus();
    } else readInWords({finished: "done", goals: "next"}[name] || "now");
  } else if (button.id === "choose-pictures") {
    choosePictures();
  } else if (button.id === "done-choosing") {
    $("#choose").close();
  } else if (button.id === "feed-earlier") {
    feedRows += 12;
    draw();
  } else if (button.id === "all-goals") {
    allGoals = !allGoals;
    draw();
  } else if (["all-needs", "all-questions"].includes(button.id)) {
    allNeeds = !allNeeds;
    questionRows = 50;
    if (allNeeds) split.unfiltered();
    draw();
    tag = null;
    load();
  } else if (button.id === "more-questions") {
    questionRows += 50;
    draw();
  }
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  readVisit();
  load();
});
document.addEventListener("split:reload", () => { tag = null; load(); });
pictures.narrow.addEventListener("change", () => { if (report) draw(); });
readVisit();
load();
setInterval(() => { if (!document.hidden) load(); }, REFRESH);
