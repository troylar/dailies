"use strict";
const $ = (selector) => document.querySelector(selector);
const paths = {
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM15 15l6 6",
  folder: "M2 6a2 2 0 0 1 2-2h6l3 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2ZM3 10h18",
  down: "m6 9 6 6 6-6",
  right: "m9 6 6 6-6 6",
  close: "M5 5l14 14M5 19 19 5",
  menu: "M3 5h18M3 12h18M3 19h18",
  refresh: "M20 10a8 8 0 1 0 0 5M20 4v6h-6",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM9 9a3 3 0 1 1 4 3q-1 .4-1 2M12 17v.1",
  people: "M14 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM2 20a8 6 0 0 1 16 0M17 5a4 4 0 0 1 0 7m2 3q3 1 3 5",
  link: "M9 15l6-6m-5-1 3-3a4.25 4.25 0 0 1 6 6l-3 3m-2 2-3 3a4.25 4.25 0 0 1-6-6l3-3",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 6v6l4 2",
  check: "m5 12 5 5L20 7",
  play: "M7 4v16l12-8Z",
  plus: "M4 12h16M12 4v16",
  stage: "M5 21V4q3-2 7 0t8 0v10q-4 2-8 0t-7 0",
  pr: "M7 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM7 19a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM21 19a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM5 7v10M19 17V9q0-4-4-4h-4m3-3-3 3 3 3",
  pulse: "M2 12h5l3-8 4 16 3-8h5",
  note: "M4 4h16v13H9l-5 4ZM8 9h8M8 13h4",
  alert: "M12 5v9m0 4v1",
  list: "M9 5h12M9 12h12M9 19h12M3 5h1M3 12h1M3 19h1",
};
function icon(name) {
  return (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="' +
    paths[name] +
    '"/></svg>'
  );
}
document.querySelectorAll("[data-icon]").forEach((node) => (node.innerHTML = icon(node.dataset.icon)));
const escapeText = (value) =>
  String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const esc = escapeText;
const pct = (row) => (row.total ? Math.round((100 * row.done) / row.total) : null);
const stamp = (t) => new Date(t * 1000);
const time = (t) => stamp(t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const date = (t) => stamp(t).toLocaleDateString([], { month: "short", day: "numeric" });
function duration(seconds) {
  const minutes = Math.floor(seconds / 60);
  if (!minutes && seconds > 0) return "<1m";
  return minutes >= 60 ? Math.floor(minutes / 60) + "h " + (minutes % 60) + "m" : minutes + "m";
}
function tone(status) {
  if (["blocked", "waiting", "failed", "stale"].includes(status)) return "warning";
  if (["delivered", "tasks done", "done", "merged", "ok"].includes(status)) return "complete";
  return ["active", "current", "running"].includes(status) ? "going" : "neutral";
}

let selected = new URLSearchParams(location.hash.slice(1)).get("issue") || "";
let page = 0,
  tab = "Tasks",
  historyLimit = 8,
  data,
  cachedTag,
  lastQuery,
  request;
const folded = new Set();
function setSelection(key) {
  if (selected !== key) {
    tab = "Tasks";
    historyLimit = 8;
    folded.clear();
    selected = key;
  }
  history.replaceState(null, "", "#" + new URLSearchParams({ issue: key }));
}
function showList() {
  const { rows, projects, count, pageSize } = data;
  $("#count").textContent = count;
  const project = $("#project");
  const current = project.value;
  const options =
    '<option value="">All projects</option>' +
    projects.map((p) => '<option value="' + esc(p) + '">' + esc(p) + "</option>").join("");
  if (project.innerHTML !== options) {
    project.innerHTML = options;
    project.value = current;
  }
  const grouped = new Map();
  for (const row of rows) {
    if (!grouped.has(row.project)) grouped.set(row.project, []);
    grouped.get(row.project).push(row);
  }
  const groups = [...grouped]
    .map(
      ([name, members]) => `
    <section><h3>${esc(name || "Unassigned")}</h3>
    ${members
      .map(
        (
          row,
        ) => `<button class="issue" data-key="${esc(row.key)}" aria-current="${row.key === selected}">
      <span class="issue-info"><i class="dot ${tone(row.status)}" title="${esc(row.status)}"></i>
        <span class="code">${esc(row.key)}</span>
        <span class="mini">${row.total && tone(row.status) === "warning" ? '<span class="attention">' + esc(row.status) + "</span>" : ""}${row.total ? '<progress max="100" value="' + pct(row) + '"></progress>' + pct(row) + "%" : esc(row.status)}</span>
      </span><strong>${esc(row.title)}</strong>
    </button>`,
      )
      .join("")}</section>`,
    )
    .join("");
  $("#list").innerHTML =
    groups +
    (count > pageSize
      ? `<div class="pager"><button data-page="-1" ${page ? "" : "disabled"}>Previous</button>
    <span>${page + 1} / ${Math.ceil(count / pageSize)}</span>
    <button data-page="1" ${(page + 1) * pageSize >= count ? "disabled" : ""}>Next</button></div>`
      : "");
}

// Each step is a real task transition. Time gaps and changes to scope retain their width.
function chart(issue) {
  const points = issue.changes;
  if (!points.length) return '<p class="quiet">The chart starts when you begin work on a task.</p>';
  const end = issue.at,
    start = Math.min(points[0][0], end - 1);
  const max = points.reduce((n, p) => Math.max(n, p[1], p[2]), 1);
  const x = (t) => ((t - start) / (end - start)) * 600;
  const y = (n) => 121 - (111 * n) / max;
  const line = (index) =>
    "M0 " +
    y(points[0][index]) +
    points
      .slice(1)
      .map((p) => "H" + x(p[0]) + "V" + y(p[index]))
      .join("") +
    "H600";
  const mid = max / 2;
  const ticks = end - start < 300 ? [0, 1] : [0, 0.25, 0.5, 0.75, 1];
  const labels = ticks.map((v) => {
    const t = start + (end - start) * v;
    return v === 1 ? "Now" : end - start > 345600 ? date(t) : time(t);
  });
  const scope = points.filter((p, i) => i && p[2] !== points[i - 1][2]);
  const last = scope[scope.length - 1];
  const change = last ? last[2] - points[points.indexOf(last) - 1][2] : 0;
  return `<div class="plot">
    <div class="legend"><span>Completed</span><span>Scope</span></div>
    <div class="canvas">
      <span class="high">${max}</span>${max > 1 ? '<span class="mid">' + mid + "</span>" : ""}<span class="zero">0</span>
      <svg class="chart" viewBox="0 0 600 126" preserveAspectRatio="none" role="img" aria-label="Completed tasks and total scope from ${esc(labels[0])} to now">
        <defs><linearGradient id="wash" x2="0" y2="1"><stop stop-color="#7cd1b8" stop-opacity=".56"/><stop offset="1" stop-color="#b5e8d6" stop-opacity=".18"/></linearGradient></defs>
        <path class="grid" d="M0 10H600M0 65.5H600M0 121H600"/>
        <path d="${line(1)}V121H0Z" fill="url(#wash)"/>
        <path class="scope" d="${line(2)}"/>
        <path class="finished" d="${line(1)}"/>
        ${last ? `<path class="marker" d="M${x(last[0])} 10V121"/>` : ""}
      </svg>
      <i class="endpoint"></i>
      ${last && change ? `<span class="annotation">${change > 0 ? "+" : ""}${change} scope</span>` : ""}
    </div>
    <div class="axis">${labels.map((s) => "<span>" + esc(s) + "</span>").join("")}</div>
  </div>`;
}
function summary(issue) {
  const number = pct(issue);
  const estimate = issue.eta
    ? [issue.eta[0], issue.eta[2]].map((n) => duration(Math.round(n / 60) * 60))
    : [];
  return `<section class="progress">
    <div class="numbers">
      <h2>Task progress</h2>
      <div class="percent">${number === null ? "—" : number + "<small>%</small>"}</div>
      <p>${issue.done} of ${issue.total} done <b>·</b> ${issue.left} left</p>
      <div class="estimate" title="${esc(issue.reason)}">${icon("clock")}${estimate.length ? [...new Set(estimate)].join(" – ") + " est. left" : duration(issue.times.elapsed) + " elapsed"}</div>
    </div>${chart(issue)}
    ${
      issue.status === "active" && issue.working.length
        ? `<div class="now">
      ${icon("pulse")}<strong>In progress</strong><span>${issue.working.map(esc).join(" · ")}</span>
      <small>${issue.steps
        .filter((step) => !step.stale)
        .map((step) => esc(step.actor) + " · " + duration(step.seconds))
        .join(", ")}</small>
    </div>`
        : ""
    }
    ${
      issue.blocked.length || issue.delivery.waiting || issue.gate?.hold
        ? `<div class="now blocked">
      ${icon("alert")}<strong>Needs attention</strong><span>${[...issue.blocked, issue.delivery.waiting?.reason, issue.gate?.hold].filter(Boolean).map(esc).join(" · ")}</span>
    </div>`
        : ""
    }
  </section>`;
}
function statusMark(status) {
  const image = {
    done: "check",
    ok: "check",
    active: "play",
    current: "play",
    running: "play",
    failed: "alert",
    waiting: "alert",
    stale: "clock",
  }[status];
  return `<i class="mark ${tone(status)}" title="${esc(status)}" aria-label="${esc(status)}">${image ? icon(image) : ""}</i>`;
}
function tasksView(issue) {
  const tasks = new Map(issue.tasks.map((t) => [t.id, t]));
  const queue = issue.tasks
    .filter((t) => !t.parent)
    .reverse()
    .map((t) => [t, 0]);
  const items = [];
  while (queue.length) {
    const [t, depth] = queue.pop();
    const name = esc(t.name);
    const indent = '<span class="indent"></span>'.repeat(Math.min(depth, 5));
    if (t.children.length) {
      const open = !folded.has(t.id);
      items.push(`<button class="group" data-group="${t.id}" aria-expanded="${open}">${indent}
        ${icon(open ? "down" : "right")}<strong>${name}</strong><span>${t.done} / ${t.total}</span></button>`);
      if (open) for (const id of [...t.children].reverse()) queue.push([tasks.get(id), depth + 1]);
    } else {
      items.push(`<div class="task ${tone(t.status)}">${indent}${statusMark(t.status)}
        <span title="Task #${t.id}">${name}${t.detail ? "<small>" + esc(t.detail) + "</small>" : ""}</span>
        <small>${t.status === "todo" ? "" : t.status === "done" ? duration(t.seconds) : esc(t.status)}</small></div>`);
    }
  }
  return items.join("") || '<p class="quiet">No tasks yet. Add one with <code>dailies add</code>.</p>';
}
function activity(issue) {
  const stages = issue.stages
    .map(
      (s) => `<div class="task">${statusMark(s.status)}
    <span>${esc(s.name)}<small>${esc(s.detail)}</small></span><small>${esc(s.status)} · ${duration(s.seconds)}</small></div>`,
    )
    .join("");
  const steps = issue.flows
    .map(
      (flow) =>
        `<h3>${esc(flow.lane)}</h3>` +
        flow.steps
          .map(
            (s) => `
    <div class="task">${statusMark(s.status)}<span>${esc(s.name)}</span><small>${esc(s.status)} · ${duration(s.seconds)}</small></div>`,
          )
          .join(""),
    )
    .join("");
  return (
    `<p>Active ${duration(issue.times.active)} · Paused ${duration(issue.times.paused)} · Elapsed ${duration(issue.times.elapsed)}</p>` +
    (issue.gate
      ? `<p>${esc(issue.gate.stage)} gate · ${issue.gate.passed ? "Passed" : "Pending"}</p>`
      : "") +
    (stages || '<p class="quiet">No delivery stages configured.</p>') +
    steps
  );
}
function pulls(issue) {
  return (
    issue.prs
      .map(
        (p) => `<div class="task">${icon("pr")}<span>${esc(p.title || p.ref)}
    <small>${esc(p.ref)} · ${esc(p.author)}</small></span><small>${esc(p.status)}</small></div>`,
      )
      .join("") || '<p class="quiet">No pull requests linked.</p>'
  );
}
function timeline(issue) {
  const events = issue.events
    .map((e) => {
      const shape =
        {
          begin: "play",
          stage: "stage",
          end: "check",
          pr: "pr",
          start: "play",
          done: "check",
          add: "plus",
          note: "note",
        }[e.kind] || "pulse";
      const label = e.kind === "pr" ? "Pull request" : e.kind === "stage" ? "Delivery stage" : e.label;
      return `<li class="event ${shape}"><i>${icon(shape)}</i><div>
      <div class="event-top"><strong>${esc(label)}</strong><time title="${esc(stamp(e.at).toLocaleString())}">${date(e.at) === date(issue.at) ? time(e.at) : date(e.at)}</time></div>
      <div class="event-text">${esc(e.text)}</div><small>${esc(e.actor)}</small></div></li>`;
    })
    .join("");
  return `<div class="timeline"><h2>${icon("pulse")} Timeline</h2><ol>${events}</ol>
    ${issue.events.length === historyLimit && historyLimit < 1000 ? '<button id="more">Show earlier activity</button>' : ""}</div>`;
}
function showPanel() {
  const issue = data.issue;
  $("#panel").innerHTML =
    tab === "Tasks" ? tasksView(issue) : tab === "Delivery" ? activity(issue) : pulls(issue);
  document
    .querySelectorAll("[data-tab]")
    .forEach((b) => b.setAttribute("aria-pressed", b.dataset.tab === tab));
}
function render() {
  const issue = data.issue;
  $("#workspace").classList.toggle("demo", data.demo);
  $("#workspace").textContent = data.demo ? "Demo workspace" : "Local workspace";
  $("#mode").textContent = data.demo
    ? "This demo uses sample projects. Run dailies web to see your own work."
    : "This view reads your local Dailies database and checks for changes every two seconds.";
  if (issue) {
    const isNew = $("#detail").dataset.issue !== issue.key;
    setSelection(issue.key);
    if (isNew) {
      folded.clear();
      for (const task of issue.tasks) {
        if (task.children.length && task.total && task.done === task.total) folded.add(task.id);
      }
      $("#detail").dataset.issue = issue.key;
    }
  }
  showList();
  if (!issue) {
    $("#detail").innerHTML =
      $("#search").value || $("#project").value
        ? '<h1>No matching work</h1><button id="clear">Clear filters</button>'
        : '<h1>Start your first issue</h1><p>In a terminal, create a plan. It will appear here automatically.</p><pre>dailies plan APP-42 "Invite a user" --project Portal</pre><p>Explore sample work with <code>dailies web --demo</code>.</p>';
    return;
  }
  const tabs = [
    ["Tasks", issue.total],
    ["Delivery", issue.stages.length],
    ["Pull requests", issue.prs.length],
  ];
  $("#detail").innerHTML = `
    <div class="heading"><h1>${esc(issue.title)}</h1><span class="status ${tone(issue.status)}"><i class="dot"></i>${esc(issue.status)}</span></div>
    <div class="meta">
      <button id="copy" title="Copy issue key">${icon("link")}${esc(issue.key)}</button>
      <span>${icon("folder")}${esc(issue.project || "Unassigned")}</span>
      ${issue.users.length ? `<span>${icon("people")}${esc(issue.users.join(", "))}</span>` : ""}
      <span>${icon("clock")}${duration(issue.times.elapsed)} elapsed</span>
    </div>
    ${summary(issue)}
    <div class="lower">
      <section class="work"><div class="tabs">${tabs
        .map(
          ([name, count]) => `
        <button data-tab="${name}">${name} <span>${count}</span></button>`,
        )
        .join("")}<button id="jump">Timeline</button></div><div id="panel"></div></section>
      ${timeline(issue)}
    </div>`;
  const end = $(".endpoint");
  if (end) {
    const max = issue.changes.reduce((n, p) => Math.max(n, p[1], p[2]), 1);
    end.style.top = ((121 - (111 * issue.done) / max) / 126) * 100 + "%";
    const annotation = $(".annotation");
    if (annotation) {
      const last = issue.changes.filter((p, i, a) => i && p[2] !== a[i - 1][2]).pop();
      const start = Math.min(issue.changes[0][0], issue.at - 1);
      annotation.style.left =
        Math.min(90, Math.max(10, (100 * (last[0] - start)) / (issue.at - start))) + "%";
    }
  }
  showPanel();
}
async function load(force = false) {
  request?.abort();

  const controller = new AbortController();
  request = controller;
  const params = new URLSearchParams({
    q: $("#search").value,
    project: $("#project").value,
    key: selected,
    page,
    history: historyLimit,
  });
  const query = params.toString();
  const headers = { "X-Dailies": "1" };
  if (!force && query === lastQuery && cachedTag) headers["If-None-Match"] = cachedTag;
  try {
    const response = await fetch("/api/work?" + query, { headers, signal: controller.signal });
    if (response.status !== 304) {
      const next = await response.json();
      if (!response.ok) throw new Error(next.error);
      data = next;
      cachedTag = response.headers.get("ETag");
      lastQuery = query;
      const focus = document.activeElement;
      const restore = focus.dataset.group || focus.dataset.tab || focus.dataset.key;
      render();
      if (restore)
        [...document.querySelectorAll("[data-group],[data-tab],[data-key]")]
          .find((b) => [b.dataset.group, b.dataset.tab, b.dataset.key].includes(restore))
          ?.focus({ preventScroll: true });
    }
    $("#error").hidden = true;
    $("#connection").textContent = "Live";
    $("#connection").className = "connection live";
  } catch (error) {
    if (error.name === "AbortError") return;
    $("#connection").textContent = "Offline";
    $("#connection").className = "connection";

    $("#error").textContent =
      "Updates paused. Check the server and run dailies info to check the database. Retrying automatically.";
    $("#error").hidden = false;
  } finally {
    if (request === controller) request = null;
  }
}
function drawer(open) {
  document.body.classList.toggle("browse", open);
  if (open) $("#search").focus();
}
function filter() {
  selected = "";
  page = 0;
  load();
}
let timer;
$("#search").oninput = () => {
  clearTimeout(timer);
  timer = setTimeout(filter, 150);
};
$("#project").onchange = filter;
$("#refresh").onclick = () => load(true);
$("#help").onclick = () => $("dialog").showModal();
$("#close").onclick = () => $("dialog").close();
$("#menu").onclick = () => drawer(true);
$("#dismiss").onclick = $("#shade").onclick = () => drawer(false);
document.addEventListener("keydown", (e) => {
  if ($("dialog").open || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "/" && e.target !== $("#search")) {
    e.preventDefault();
    drawer(true);
    $("#search").focus();
  }
  if (e.key === "Escape") {
    if ($("#search").value) {
      $("#search").value = "";
      filter();
    } else drawer(false);
  }
});
document.addEventListener("click", async (e) => {
  const button = e.target.closest("button");
  if (!button) return;
  const d = button.dataset;
  if (d.key) {
    setSelection(d.key);
    drawer(false);
    window.scrollTo(0, 0);
    load();
  }
  if (d.page) {
    page += Number(d.page);
    selected = "";
    $("#list").scrollTop = 0;
    load();
  }
  if (button.id === "jump") $(".timeline").scrollIntoView({ block: "start" });
  if (d.tab) {
    tab = d.tab;
    showPanel();
  }
  if (d.group) {
    const id = Number(d.group);
    if (folded.has(id)) folded.delete(id);
    else folded.add(id);
    showPanel();
    document.querySelector('[data-group="' + id + '"]').focus({ preventScroll: true });
  }
  if (button.id === "more") {
    historyLimit = Math.min(1000, historyLimit + 50);
    load();
  }
  if (button.id === "clear") {
    $("#search").value = "";
    $("#project").value = "";
    filter();
  }
  if (button.id === "copy") {
    try {
      await navigator.clipboard.writeText(selected);
      button.textContent = "Copied";
    } catch {
      button.textContent = selected;
    }
    setTimeout(() => (button.innerHTML = icon("link") + esc(selected)), 1200);
  }
});
load();
setInterval(() => {
  if (!document.hidden && !request) load();
}, 2000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) load();
});
