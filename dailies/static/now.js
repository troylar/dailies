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
const shapes = {
  needs_you: '<path d="M10 0 20 10 10 20 0 10z" fill="currentColor"/><path d="M10 5v6M10 13v2" stroke="var(--ink)" stroke-width="2.2"/>',
  stuck: '<path d="M10 1.5 19 18H1z" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 7v5M10 14v1.8" stroke="currentColor" stroke-width="2"/>',
  working: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 2a8 8 0 0 1 0 16z" fill="currentColor"/>',
  waiting: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 5v5h4" fill="none" stroke="currentColor" stroke-width="2"/>',
  quiet: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="3 3"/>',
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
const ranges = [...$("#since").options].map((option) => option.value);
let report = null;
let tag = null;
let request = 0;
let lastVisit = null;
let detail = remembered("detail") === "full" ? "full" : "simple";
let since = ranges.includes(remembered("since")) ? remembered("since") : "overnight";
let allCards = false;
let allNeeds = false;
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
const issueUrl = (key) => "/#" + new URLSearchParams({view: "work", issue: key, ...(sharedServer ? {project: report.project} : {})});
const projectUrl = (name, milestone) => "/#" + new URLSearchParams({view: "portfolio", project: name, ...(milestone ? {milestone} : {})});
const link = (url, text, id) => `<a href="${esc(url)}"${id ? ` id="${esc(id)}"` : ""}>${esc(text)}</a>`;
const people = (who) => who.map((one) =>
  (detail === "full" || sharedServer) && one.user && one.user !== one.actor ? `${one.actor} for ${one.user}` : one.actor || one.user).filter(Boolean).join(", ");
const where = (row) => [detail === "full" ? row.key : null, report.project ? null : row.project].filter(Boolean).join(" · ");

function card(row) {
  const who = people(row.who);
  // A quiet issue names its last sign of life. The others say when their state began or was confirmed.
  const when = row.state === "quiet" ? "Last update " + age(row.at) : age(row.at);
  const line = row.state === "needs_you" && who ? asks(who, row.text, row.question)
    : ["working", "quiet"].includes(row.state) && who ? `${who}: ${row.text}` : row.text;
  // Only a request keeps its time, because one issue can have several. Other times move with each
  // report, and an ID that moves would lose keyboard focus.
  const id = row.state === "needs_you" ? `ask-${row.key}-${row.at}` : `card-${row.key}`;
  return `<li class="card${row.state === "needs_you" ? " needs" : ""}">
    <p class="state"><svg viewBox="0 0 20 20" aria-hidden="true">${
      shapes[row.state]
    }</svg>${esc(row.label)}<span title="${esc(clock(row.at))}">${esc(when)}</span></p>
    <h3 title="${esc(row.title)}">${row.key ? link(issueUrl(row.key), row.title, id) : esc(row.title)}</h3>
    ${where(row) ? `<p class="where">${esc(where(row))}</p>` : ""}
    <p>${esc(line)}</p>${row.state === "needs_you" && !sharedServer ? answerButton(id, {
      key: row.key, task: row.task, name: row.task_name, at: row.at, question: row.question,
      ...row.who[0], viewer: report.viewer, can: Boolean(report.canAnswer),
    }) : ""}</li>`;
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
      allNeeds ? "Show fewer requests" : needs.length < counts.needs_you ? `Show ${needs.length} of ${counts.needs_you} that need you` : `Show all ${needs.length} that need you`}</button> ` : "";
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
      detail === "full" && who ? ` <span class="quiet">${esc(who)}</span>` : ""}</span><span class="quiet">${esc(clock(item.at))}</span></li>`;
  }).join("");
  return `<li class="row"><h3>${link(issueUrl(row.key), row.title, "done-" + row.key)}</h3>
    <span class="quiet time">${esc(clock(row.at))}</span>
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
function drawShare({done, total, percent}) {
  // Without an approved milestone there is no whole to show a share of.
  $("#share").hidden = !total;
  if (!total) return;
  setText($("#share-words"), `${done.toLocaleString()} of ${total.toLocaleString()} milestone task${total === 1 ? "" : "s"} done${
    percent === null ? ". A plan needs review." : ""}`);
  setText($("#share text"), percent === null ? "" : percent + "%");
  const fill = () => {
    for (const arc of document.querySelectorAll(".fill")) arc.setAttribute("stroke-dasharray", `${percent ?? 0} 100`);
  };
  if (document.documentElement.matches(".starting.opened")) {
    // This tab has seen them rise, so they are full from the first frame.
    fill();
  } else requestAnimationFrame(() => requestAnimationFrame(fill)); // The first frame draws them empty, so they rise when the page opens.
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
  const choices = sharedServer ? report.projects : ["", ...report.projects];
  const picker = $("#project");
  if ([...picker.options].map((option) => option.value).join("\n") !== choices.join("\n")) {
    picker.replaceChildren(...choices.map((name) => new Option(name || "All projects", name)));
  }
  picker.value = report.project || "";
}
function draw() {
  const empty = report.empty !== false; // Without a database there is no report at all.
  $("#controls").hidden = empty;
  $("#ask").hidden = empty || sharedServer;
  if (empty) {
    $("#share").hidden = true;
    $("#headline").textContent = "Nothing here yet";
    if (sharedServer) {
      $("#controls").hidden = !report.projects.length;
      drawPicker();
      const none = report.projects.length ? "Work shows up here when somebody adds it." : "You are not on a project yet. Ask a manager to add you.";
      put("now", `<p class="plain">${none}</p>`);
      for (const id of ["done", "next", "gaps"]) put(id, "");
      return;
    }
    put("now", '<p class="plain">Add your first piece of work and it shows up here.</p>');
    put("done", `<div class="start"><h2>Start with one piece of work</h2><p>Run this in a terminal, with your own words.</p>
      <code>dailies plan WEB-1 "Update the sign-up page" --project Website</code>
      <p>This page updates by itself.</p></div>`);
    put("next", "");
    put("gaps", "");
    return;
  }
  setText($("#headline"), report.headline);
  drawPicker();
  $("#since").value = since;
  $(`[name="detail"][value="${detail}"]`).checked = true;
  put("now", nowSection(report.now));
  put("done", doneSection(report.done, report.period, report.gaps));
  put("next", nextSection(report.next));
  put("gaps", gapSection(report.gaps));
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
    view: "now", project, since: since === "visit" ? new Date(lastVisit * 1000).toISOString() : since,
  });
  let answered = false;
  let problem = "";
  try {
    const response = await fetch("/api/work?" + params, {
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
      if (sharedServer && response.status === 403) {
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
      if (!response.ok) {
        problem = next.error || "";
        throw new Error(problem);
      }
      tag = response.headers.get("ETag");
      report = next;
      followAppearance(next.settings?.appearance);
      showTools(next.settings);
      draw();
    }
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
    setText($("#connection"), `${cause}${report ? ` This is from ${clock(report.at)}.` : ""} Trying again.`);
  }
  showPage();
}
function choose(name, value) {
  if (value) route.set(name, value); else route.delete(name);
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
  }
});
document.addEventListener("click", ({target}) => {
  const button = target.closest("button");
  if (!button) return;
  if (button.dataset.key) {
    if (!toggled.delete(button.dataset.key)) toggled.add(button.dataset.key);
    draw();
  } else if (button.id === "all-cards") {
    allCards = !allCards;
    draw();
  } else if (button.id === "all-needs") {
    allNeeds = !allNeeds;
    draw();
  }
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  readVisit();
  load();
});
readVisit();
load();
setInterval(() => { if (!document.hidden) load(); }, REFRESH);
