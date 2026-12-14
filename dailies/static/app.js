"use strict";
const $ = (selector) => document.querySelector(selector);
const appearance = $("#appearance");
const themes = ["system", "light", "dark"];
function setTheme(value) {
  const theme = themes.includes(value) ? value : "system";
  appearance.value = theme;
  document.documentElement.dataset.theme = theme;
}
try {
  setTheme(localStorage.getItem("dailies.appearance"));
} catch (_) {
  setTheme("system");
}
appearance.addEventListener("change", () => {
  setTheme(appearance.value);
  try {
    localStorage.setItem("dailies.appearance", appearance.value);
  } catch (_) {
    // The current tab can still use the selected theme.
  }
});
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
const pct = (row) => (row.total ? Math.floor((100 * row.done) / row.total) : null);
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

const route = new URLSearchParams(location.hash.slice(1));
let tourIndex = chapters.findIndex((item) => item.id === route.get("tour"));
const validViews = ["portfolio", "work", "briefing", "activity", "forecast", "team"];
let view = validViews.includes(route.get("view")) ? route.get("view") : route.has("issue") ? "work" : "portfolio";
let projectName = route.get("project") || "";
let selected = route.get("issue") || "";
let expanded = route.get("milestone") || "";
let taskIssue = route.get("taskIssue") || "";
let taskPage = 0;
let activityHours = 1;
let activityLane = "";
let forecastHypothetical = false;
const milestoneFolded = new Set();
function resetMilestoneTasks() {
  taskIssue = "";
  taskPage = 0;
  milestoneFolded.clear();
}
function saveRoute() {
  const state = new URLSearchParams();
  state.set("view", view);
  if (tourIndex >= 0) state.set("tour", chapters[tourIndex].id);
  if (view === "team") {
    if (teamProject) state.set("project",teamProject);
    if (teamPerson) state.set("person",teamPerson);
  } else if (projectName) state.set("project", projectName);
  if (selected && (view === "work" || view === "forecast")) state.set("issue", selected);
  if (view === "work" && tab !== "Tasks") state.set("tab", tab);
  if (expanded && view === "portfolio") {
    state.set("milestone", expanded);
    if (taskIssue) state.set("taskIssue", taskIssue);
  }
  history.replaceState(null, "", state.size ? "#" + state : location.pathname);
}
let page = 0,
  tab = ["Delivery", "Pull requests", "Repositories", "Preflight", "Hierarchy"].includes(route.get("tab")) ? route.get("tab") : "Tasks",
  historyLimit = 8,
  hierarchyOffset = 0,
  data,
  cachedTag,
  lastQuery,
  request;
const folded = new Set();
let briefPreview = false;
let renderedProjects;
let renderedList;
function setSelection(key) {
  if (selected !== key) {
    if (tab !== "Preflight" && tab !== "Hierarchy") tab = "Tasks";
    hierarchyOffset = 0;
    historyLimit = 8;
    folded.clear();
    selected = key;
  }
  saveRoute();
}
function showList() {
  const { rows, projects, count, pageSize } = data;
  $("#count").textContent = count;
  const project = $("#project");
  const current = projectName;
  const options =
    '<option value="">All projects</option>' +
    projects.map((p) => '<option value="' + esc(p) + '">' + esc(p) + "</option>").join("");
  if (renderedProjects !== options) {
    project.innerHTML = options;
    renderedProjects = options;
  }
  project.value = current;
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
  const markup =
    groups +
    (count > pageSize
      ? `<div class="pager"><button data-page="-1" ${page ? "" : "disabled"}>Previous</button>
    <span>${page + 1} / ${Math.ceil(count / pageSize)}</span>
    <button data-page="1" ${(page + 1) * pageSize >= count ? "disabled" : ""}>Next</button></div>`
      : "");
  if (renderedList !== markup) {
    $("#list").innerHTML = markup;
    renderedList = markup;
  }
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
function tasksView(issue, scoped = false) {
  const closed = scoped ? milestoneFolded : folded;
  const attribute = scoped ? "data-milestone-group" : "data-group";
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
      const open = !closed.has(t.id);
      items.push(`<button class="group" ${attribute}="${t.id}" aria-expanded="${open}">${indent}
        ${icon(open ? "down" : "right")}<strong>${name}</strong>${scoped ? "" : `<span>${t.done} / ${t.total}</span>`}</button>`);
      if (open) for (const id of [...t.children].reverse()) queue.push([tasks.get(id), depth + 1]);
    } else {
      items.push(`<div class="task ${tone(t.status)}">${indent}${statusMark(t.status)}
        <span title="Task #${t.id}">${name}${t.detail || (scoped && t.user) ? "<small>" + [t.detail, scoped ? t.user : ""].filter(Boolean).map(esc).join(" · ") + "</small>" : ""}</span>
        <small>${scoped ? esc(t.status === "todo" ? "To do" : t.status) : t.status === "todo" ? "" : t.status === "done" ? duration(t.seconds) : esc(t.status)}</small></div>`);
    }
  }
  return items.join("") || '<p class="quiet">No tasks yet. Add one with <code>dailies add</code>.</p>';
}
function reviewChecklist(gate) {
  if (!gate) return "";
  const decisions = gate.prs.map((pr) => `
    <div class="review-checks">
      <h3>${esc(pr.ref)} · ${pr.score}%</h3>
      ${pr.blocked_by_changes ? '<p class="attention">Changes requested</p>' : ""}
      ${pr.checks.map((row) => `<div class="task">
        ${statusMark(row.status === "pass" ? "done" : row.status === "fail" ? "failed" : "todo")}
        <span>${esc(row.check)}<small>${esc(row.source)} · ${row.weight} points${pr.advice[row.check] ? " · AI advice recorded" : ""}</small></span>
        <small>${esc(row.status)}</small>
      </div>`).join("")}
    </div>`).join("");
  return `<p>${esc(gate.stage)} gate · ${gate.passed ? "Passed" : "Pending"}</p>${decisions}`;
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
    reviewChecklist(issue.gate) +
    (stages || '<p class="quiet">No delivery stages configured.</p>') +
    steps
  );
}
function pulls(issue) {
  return (
    issue.prs
      .map(
        (p) => `<div class="task">${icon("pr")}<span>${esc(p.title || p.ref)}
    <small>${esc(p.ref)} · ${esc(p.author)}</small>
    ${p.tasks?.length ? `<small>Tasks ${p.tasks.map((id) => "#" + esc(id)).join(", ")}</small>` : ""}
    </span><small>${esc(p.status)}</small></div>`,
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

const repositoryLabels = {
  available: "Observed", stale: "Stale", offline: "Offline", partial: "Partial response",
  conflict: "Conflicting reports", github: "GitHub", "bitbucket-cloud": "Bitbucket Cloud",
  "bitbucket-data-center": "Bitbucket Data Center",
};

function repositoryReceipt(receipt, state) {
  if (!receipt) return '<p class="quiet">No available observation has been imported for this change.</p>';
  const checks = receipt.checks.length ? receipt.checks.map((check) => `
    <div class="repository-fact"><span>${esc(check.name)}</span>
      <strong>${check.matches ? esc(check.state) : "Previous revision"}</strong></div>`).join("")
    : '<div class="repository-fact"><span>Checks</span><strong>Unknown</strong></div>';
  const branch = (ref) => `<span>${esc(ref.repository)} · ${esc(ref.branch)}</span><code title="${esc(ref.commit)}">${esc(ref.commit.slice(0, 12))}</code>`;
  return `<div class="repository-branches">
    <div><small>Source branch</small>${branch(receipt.head)}</div>
    <div><small>Actual target</small>${branch(receipt.target)}</div>
    </div>
    ${state === "available" ? "" : `<p class="quiet">Last available report · ${esc(new Date(receipt.observed_at).toLocaleString())}</p>`}
    <div class="repository-fact"><span>Reported PR state</span><strong>${receipt.pr_state ? esc(receipt.pr_state) : "Unknown"}</strong></div>
    <div class="repository-fact"><span>Branch difference</span><strong>${receipt.comparison_matches
      ? `${receipt.comparison.ahead} ahead · ${receipt.comparison.behind} behind`
      : "Unknown"}</strong></div>
    <div class="repository-fact"><span>Review</span><strong>${receipt.review
      ? receipt.review_matches ? esc(receipt.review.state.replaceAll("_", " ")) : "Previous revision"
      : "Unknown"}</strong></div>
    ${checks}`;
}

function repositoryView(evidence) {
  if (!evidence?.count) return '<p class="quiet">No repository observations for this issue.</p><p>Import a dated report with <code>dailies repo FEATURE --from FILE</code>.</p>';
  return `<div class="repository-ledger">${evidence.observations.map((item) => `
    <section class="repository-observation">
      <div class="repository-heading"><div>
        <small>${repositoryLabels[item.provider]} · Repository observation</small>
        <h2>${esc(item.repository)} #${item.number}</h2>
      </div><span class="status ${item.state === "available" ? "neutral" : "warning"}">${repositoryLabels[item.state]}</span></div>
      <p class="quiet">Reported ${esc(new Date(item.observed_at).toLocaleString())}</p>
      ${repositoryReceipt(item.last_seen, item.state)}
    </section>`).join("")}
    ${evidence.count > evidence.observations.length ? `<p class="quiet">Showing ${evidence.observations.length} of ${evidence.count} linked changes. See the full list with <code>dailies repo FEATURE</code>.</p>` : ""}
    <p class="quiet">Repository evidence is separate from Dailies review gates and delivery confirmations.</p>
  </div>`;
}


const preflightNames = {
  changed_lines: "Changed line coverage",
  repository_lines: "Repository line coverage",
  repository_branches: "Repository branch coverage",
  unit_tests: "Unit tests",
};
const preflightStates = {
  pass: "Pass", fail: "Below standard", missing: "Needs evidence",
  stale: "Policy changed", not_applicable: "No executable changes",
};
const coveragePercent = ([covered, total]) => total ? `${(100 * covered / total).toFixed(1)}%` : "Unavailable";

function preflightRow(rule, report) {
  const {name, minimum, no_regression: noRegression, mode, state} = rule;
  const ruleParts = [
    mode === "advisory" ? "Advisory" : "Required",
    minimum === undefined ? "" : `Minimum ${minimum}%`,
    noRegression ? "No drop from target" : "",
  ];
  const coverage = report?.coverage?.[name];
  const tests = name === "unit_tests" ? report?.tests : null;
  const metric = coverage
    ? `${coveragePercent(coverage.head)} (${coverage.head[0]} of ${coverage.head[1]})${coverage.target ? ` · target ${coveragePercent(coverage.target)}` : ""}`
    : tests ? `${tests.passed} passed · ${tests.failed} failed · ${tests.skipped} skipped · ${duration(tests.duration_ms / 1000)}` : "";
  const testNote = name === "unit_tests" ? "No test failures" : "";
  const label = preflightNames[name] || name.replaceAll("_", " ");
  const uncovered = name === "changed_lines" ? report?.uncovered : [];
  const stripeCount = coverage?.head[1] ? Math.round(50 * coverage.head[0] / coverage.head[1]) : 0;
  const stripe = name === "changed_lines" && coverage?.head[1]
    ? `<div class="preflight-stripe" aria-hidden="true">${Array.from({length: 50}, (_, i) => `<i class="${i < stripeCount ? "covered" : "uncovered"}"></i>`).join("")}</div>` : "";
  return `<div class="preflight-row">
    <div><strong>${esc(label)}</strong><small>${ruleParts.filter(Boolean).join(" · ")}${testNote ? ` · ${testNote}` : ""}</small></div>
    <span class="status ${state === "pass" ? "neutral" : state === "fail" ? "warning" : "neutral"}">${tests?.failed && state === "fail" ? `${tests.failed} failed` : preflightStates[state]}</span>
    ${metric ? `<small class="preflight-detail">${metric}${coverage ? ` · ${esc(coverage.scope)}` : ""}</small>` : ""}
    ${stripe}
    ${uncovered?.length ? `<details class="preflight-detail"><summary>Inspect reported uncovered lines</summary>
      <ul>${uncovered.map(([path, line]) => `<li><code>${esc(path)}:${line}</code></li>`).join("")}</ul></details>` : ""}
  </div>`;
}

function preflightView(data) {
  if (!data?.configured) return '<p class="quiet">This issue has no Preflight rules. Add Preflight to the shared team profile.</p>';
  const observations = data.observations.length ? data.observations : [data.pending];
  return `<div class="preflight"><div class="preflight-policy"><strong>${esc(data.team)} standards</strong>
    <small>Revision ${esc(data.revision)}${data.policy.rollout === null ? "" : ` · Rollout ${data.policy.rollout}`}</small></div>
    ${observations.map(({report, checks, ready, blocking, hold}) => `<section class="preflight-receipt">
      ${report ? `<small>${esc(report.repository)} · <code>${esc(report.branch)} @ ${esc(report.head.slice(0, 12))}</code></small>
      <small>Target <code>${esc(report.target_ref)} @ ${esc(report.target.slice(0, 12))}</code> · Reported ${esc(new Date(report.observed_at).toLocaleString())}</small>` : ""}
      <div class="preflight-verdict ${ready ? "ready" : ""}"><h2>${hold ? "Policy on hold" : ready ? "Recorded checks pass" : report ? `${blocking} required ${blocking === 1 ? "check" : "checks"} outstanding` : "Waiting for local evidence"}</h2>
      <small>${hold ? esc(hold) : report ? "Check your current worktree with the Preflight CLI before pushing." : "Import a receipt with dailies preflight FEATURE --from FILE."}</small></div>
      ${checks.filter(({mode}) => mode !== "disabled").map((rule) => preflightRow(rule, report)).join("")}
    </section>`).join("")}
    ${data.count > data.observations.length ? `<p>Showing ${data.observations.length} of ${data.count} receipts. Use the CLI to see every branch.</p>` : ""}
    <h3>After pushing</h3><p class="quiet">Open Repositories for hosted checks, and Pull requests for recorded review decisions.</p>
  </div>`;
}

function hierarchyItem(item, role) {
  return `<li><button data-key="${esc(item.key)}" data-cross-project data-issue-project="${esc(item.project)}">
    <span>${esc(item.key)} <small>${esc(item.project)}</small></span>
    <strong>${esc(item.title)}</strong>
    <small>${role || (item.has_children ? "Subfeature" : "Issue")} · ${item.done} of ${item.total} ${role ? "own tasks done" : "tasks done"}</small>
  </button></li>`;
}

function hierarchyView(tree) {
  if (!tree) return "";
  const refs = tree.refs.map((ref) => `<li>${/^https?:\/\//i.test(ref)
    ? `<a href="${esc(ref)}" target="_blank" rel="noopener noreferrer">${esc(ref)}</a>`
    : `<code>${esc(ref)}</code>`}</li>`).join("");
  return `<div class="issue-tree">
    ${tree.parent ? `<h2>Parent feature</h2><ul>${hierarchyItem(tree.parent, "Parent feature")}</ul>` : ""}
    ${refs ? `<details><summary>Linked tracker references</summary><ul class="tree-refs">${refs}</ul></details>` : ""}
    <section class="tree-summary"><h2>Work in this feature</h2>
      <strong>${tree.done} of ${tree.total} tasks complete</strong>
      ${tree.total ? `<progress aria-label="Feature task progress" max="${tree.total}" value="${tree.done}"></progress>` : ""}
      <p>${tree.left} remaining across this issue and ${tree.descendants} ${tree.descendants === 1 ? "linked item" : "linked items"}</p>
    </section>
    ${tree.child_count ? `<h2>Direct children</h2><ul>${tree.children.map((item) => hierarchyItem(item)).join("")}</ul>` :
      '<p>No child issues. Link one with <code>dailies hierarchy CHILD --under PARENT</code>.</p>'}
    ${tree.child_count > tree.limit ? `<div class="pager">
      <button data-tree-page="-1" ${tree.offset ? "" : "disabled"}>Previous issues</button>
      <span>${1 + Math.floor(tree.offset / tree.limit)} of ${Math.ceil(tree.child_count / tree.limit)}</span>
      <button data-tree-page="1" ${tree.offset + tree.limit < tree.child_count ? "" : "disabled"}>Next issues</button>
    </div>` : ""}
  </div>`;
}

function showPanel() {
  const issue = data.issue;
  $("#detail").dataset.selectedTab = tab;
  $("#panel").innerHTML =
    tab === "Tasks" ? tasksView(issue) : tab === "Delivery" ? activity(issue)
    : tab === "Repositories" ? repositoryView(issue.repositories)
    : tab === "Preflight" ? preflightView(issue.preflight)
    : tab === "Hierarchy" ? hierarchyView(issue.hierarchy) : pulls(issue);
  document
    .querySelectorAll("[data-tab]")
    .forEach((b) => b.setAttribute("aria-pressed", b.dataset.tab === tab));
}

function workspaceItems(items) {
  if (!items.length) return '<p class="quiet">No recorded blockers or review requests.</p>';
  return `<div class="workspace-lines">${items.map((item) => `
    <button class="workspace-line" data-cross-project data-issue-project="${esc(item.project)}" data-key="${esc(item.key)}">
      <span><span class="code">${esc(item.key)}</span> <strong>${esc(item.title)}</strong>
        <small>${esc(item.text)}</small></span><span class="quiet">${icon("right")}</span>
    </button>`).join("")}</div>`;
}

function milestoneId(group) {
  return group.id ?? "unassigned";
}

function milestoneTaskTree(scope) {
  if (!scope || scope.milestone !== expanded || scope.issue !== taskIssue)
    return '<p class="quiet" role="status">Loading milestone tasks…</p>';
  if (!scope.total) return '<p class="quiet">No current milestone tasks for this issue.</p>';
  const lastPage = Math.ceil(scope.total / scope.pageSize) - 1;
  const paging = lastPage > 0 ? `<div class="pager">
    <button id="scope-prev" data-scope-page="${scope.page - 1}" ${scope.page ? "" : "disabled"}>Previous</button>
    <span>Page ${scope.page + 1} of ${lastPage + 1}</span>
    <button id="scope-next" data-scope-page="${scope.page + 1}" ${scope.page === lastPage ? "disabled" : ""}>Next</button>
    </div>` : "";
  return tasksView(scope, true) + paging;
}

function milestoneDetail(groups, scope) {
  const group = groups.find((item) => milestoneId(item) === expanded);
  if (!group) return "";
  return `<h3>${esc(group.name)}</h3><p class="quiet">${esc(group.goal)}</p>
    ${group.scopeChanged ? '<p class="attention">Approved scope changed. Review the milestone plan.</p>' : ""}
    <div class="workspace-lines">${group.issues.map((issue) => {
      const open = taskIssue === issue.key;
      return `<div class="milestone-issue">
        <button class="workspace-line milestone-issue-toggle" data-scope-issue="${esc(issue.key)}"
          aria-label="${open ? "Hide" : "Show"} milestone tasks for ${esc(issue.key)}" aria-expanded="${open}"
          ${open ? 'aria-controls="scoped-tasks"' : ""}>
          <span><strong>${esc(issue.key)}</strong><small>${issue.done} of ${issue.total} milestone tasks done</small>
          ${!open && issue.next ? `<small class="${issue.next.rank === 0 ? "attention" : ""}">${esc(issue.next.name)}
            ${issue.next.detail ? " · " + esc(issue.next.detail) : ""}
            ${issue.next.owner ? " · " + esc(issue.next.owner) : ""}</small>` : ""}</span>
          <span class="quiet">${icon(open ? "down" : "right")}</span>
        </button>
        <button class="text-action open-milestone-issue" data-cross-project data-issue-project="${esc(projectName)}"
          data-key="${esc(issue.key)}" aria-label="Open issue ${esc(issue.key)}">Open issue</button>
        ${open ? `<div id="scoped-tasks">${milestoneTaskTree(scope)}</div>` : ""}
      </div>`;
    }).join("")}</div>
    ${group.issueCount > group.issues.length ? `<p class="quiet">Showing the first ${group.issues.length} of ${group.issueCount} issues. Browse the project for more.</p>` : ""}
    ${group.issueCount ? "" : '<p class="quiet">No current tasks in this group.</p>'}`;
}

function milestoneRow(group) {
  const key = milestoneId(group);
  const segments = [
    ["done", group.done],
    ["blocked", group.blocked],
    ["remaining", group.left - group.blocked],
  ];
  return `<button class="milestone-row" data-milestone="${esc(key)}" aria-controls="milestone-detail" aria-expanded="${expanded === key}">
    <strong>${esc(group.name)}${group.scopeChanged ? ' <span class="attention">· Scope changed</span>' : ""}</strong>
    <span class="milestone-track" aria-hidden="true">${segments.filter(([, count]) => count > 0).map(([status, count]) => `
      <progress class="${status}" max="${group.total}" value="${count}"></progress>`).join("")}</span>
    <span>${group.done} / ${group.total}${group.blocked ? ` <small class="attention">· ${group.blocked} blocked</small>` : ""}</span>
    ${icon("right")}
  </button>`;
}

function portfolioView(overview) {
  if (!overview?.projects.length)
    return '<h1>Portfolio</h1><p>Projects will appear here as you create issue plans.</p><pre>dailies plan APP-42 "Invite a user" --project Portal</pre>';
  const current = overview.projects.find((project) => project.name === projectName);
  const total = overview.projects.reduce((n, p) => n + p.total, 0);
  const done = overview.projects.reduce((n, p) => n + p.done, 0);
  const plan = overview.plan;
  return `<div class="overview-heading">
    ${current ? '<button class="text-action" data-project="">All projects</button>' : ""}
    <h1>${esc(current ? current.name : "Portfolio")}</h1>
    <p class="quiet">${current
      ? `${current.done} of ${current.total} tasks done · ${current.total - current.done} left · ${current.delivered} of ${current.issues} issues delivered`
      : `${overview.projects.length} projects · ${done} of ${total} tasks done · ${total - done} left`}</p>
    </div>
    ${plan
      ? `<section class="milestone-ledger"><div class="ledger-title">
          <h2>Milestones</h2><div class="ledger-legend">
            <span>Done</span><span>Blocked</span><span>Left</span>
          </div></div>
          ${plan.approved ? "" : '<p class="quiet">No approved plan yet. Current tasks appear under Unassigned.</p>'}
          ${plan.groups.map(milestoneRow).join("")}</section>
          <section id="milestone-detail" class="milestone-detail">${milestoneDetail(plan.groups, overview.taskScope)}</section>`
      : `<section class="project-ledger" aria-label="Project progress">${overview.projects.map((project) => `
        <button class="project-line" data-project="${esc(project.name)}">
          <span><strong>${esc(project.name || "Unassigned")}</strong>
            <small>${project.issues} issues · ${project.delivered} delivered${project.blocked ? ` · <b class="attention">${project.blocked} blocked</b>` : ""}</small></span>
          <progress aria-label="Task progress" max="${project.total || 1}" value="${project.done}"></progress>
          <span><strong>${project.done} / ${project.total}</strong><small>${project.total - project.done} left</small></span>
          ${icon("right")}
        </button>`).join("")}</section>`}
    <section class="focus-list"><h2>Needs attention</h2>${workspaceItems(overview.focus)}</section>`;
}

function dayChange(counts) {
  return `${counts.finished} finished · ${counts.added} added · ${counts.removed} removed from open work · ${counts.reopened} reopened`;
}

function briefingView(brief) {
  if (!brief) return '<h1>Daily briefing</h1><p>Start tracking work to see a daily update.</p>';
  const counts = brief.counts;
  const scope = projectName || "All projects";
  const summary = `${counts.finished} tasks finished. ${counts.remaining} remain. The opening count was ${counts.opening}.`;
  const baseline = brief.initialPlans
    ? "Includes starting scope for plans created today."
    : "Opening count taken at local midnight.";
  const text = [
    `Dailies · ${scope} · ${brief.day}`,
    summary, dayChange(counts), baseline,
    ...brief.focus.map((item) => `${item.key} · ${item.title} — ${item.text}`),
  ].join("\n");
  return `<div class="overview-heading"><h1>Daily briefing</h1>
      <p class="quiet">${esc(scope)} · ${esc(brief.day)} · Updated ${esc(time(brief.at))}</p></div>
    <section class="brief-lead">
      <p class="brief-headline">${esc(summary)}</p>
      <p>${esc(dayChange(counts))}</p>
      <p class="quiet">${baseline}</p>
      <div class="brief-actions">
        <button class="solid-action" id="copy-brief">Copy standup</button>
        <button class="text-action" id="preview-brief" aria-expanded="${briefPreview}" aria-controls="brief-text">Preview text</button>
        <span id="brief-message" role="status"></span>
      </div>
      <textarea id="brief-text" aria-label="Standup text" readonly${briefPreview ? "" : " hidden"}>${esc(text)}</textarea>
    </section>
    <div class="brief-grid">
      <section><h2>Needs attention</h2>${workspaceItems(brief.focus)}</section>
      <section><h2>Updated today</h2>
        ${brief.changes.length ? `<div class="workspace-lines">${brief.changes.map((item) => `
          <button class="workspace-line" data-cross-project data-issue-project="${esc(item.project)}" data-key="${esc(item.key)}">
            <span><span class="code">${esc(item.key)}</span> <strong>${esc(item.title)}</strong>
              <small>${esc(dayChange(item.counts))}</small></span>
            <span class="quiet">${esc(time(item.updated))}</span>
          </button>`).join("")}</div>` : '<p class="quiet">No issue updates in this view today.</p>'}
      </section>
    </div>`;
}



const attemptLabels = {
  ok: "Passed", failed: "Failed", stopped: "Stopped",
  running: "Running", paused: "Paused", stale: "No recent heartbeat",
};
const laneId = (lane) => JSON.stringify([lane.issue, lane.lane]);

function activityTrack(lane, window) {
  const scale = 100 / (window.to - window.from);
  return `<span class="activity-track" aria-hidden="true">
    ${lane.attempts.flatMap((attempt) => attempt.pieces.map(([start, end]) => `<i
      class="attempt-segment ${esc(attempt.outcome)}" data-offset="${(start - window.from) * scale}"
      data-span="${(end - start) * scale}" title="${esc(attempt.name)} · ${duration(end - start)}"></i>`)).join("")}
  </span>`;
}

function attemptHistory(lane) {
  if (!lane) return "";
  return `<section id="agent-history" class="agent-history">
    <div class="agent-history-head">
      <div><h2>${esc(lane.title)}</h2><p class="quiet">${esc(lane.issue)} · ${esc(lane.lane)}</p></div>
      <button class="text-action" data-cross-project data-issue-project="${esc(lane.project)}" data-key="${esc(lane.issue)}">Open issue</button>
    </div>
    <div class="workspace-lines">${lane.attempts.map((attempt) => `
      <div class="agent-step">
        <span class="attempt-mark ${esc(attempt.outcome)}"></span>
        <div><strong>${esc(attempt.name)}</strong>${attempt.attempt > 1 ? ` <span class="quiet">· Attempt ${attempt.attempt}</span>` : ""}
        <small>${esc([attempt.agent, attempt.user].filter(Boolean).join(" · "))} · ${esc(time(attempt.started))}</small>
        ${attempt.detail ? `<small>${esc(attempt.detail)}</small>` : ""}
        ${attempt.piecesOmitted ? '<small>Earlier intervals omitted from the chart.</small>' : ""}
        </div>
        <div><strong>${attemptLabels[attempt.outcome]}</strong><small>${esc(duration(attempt.seconds))} active in view</small></div>
      </div>`).join("")}</div>
    ${lane.omitted ? `<p class="quiet">${lane.omitted} earlier attempts omitted. Open the issue for its full history.</p>` : ""}
  </section>`;
}

function activityView(window) {
  const choices = [1, 4, 8, 24].map((hours) =>
    `<option value="${hours}"${hours === activityHours ? " selected" : ""}>Last ${hours} hour${hours === 1 ? "" : "s"}</option>`
  ).join("");
  const header = `<div class="overview-heading agent-heading"><div><h1>Agent activity</h1>
    <p class="quiet">${esc(projectName || "All projects")}${window ? ` · ${esc(time(window.from))} to ${esc(time(window.to))}` : ""}</p></div>
    <label class="agent-range">Time window <select id="activity-hours">${choices}</select></label></div>`;
  if (!window) return header + '<p>No workflow activity yet. Start a step with <code>dailies begin</code> to see it here.</p>';
  const selectedLane = window.lanes.find((lane) => laneId(lane) === activityLane) || window.lanes[0];
  const ticks = [0, 1, 2, 3, 4].map((i) => time(window.from + (window.to - window.from) * i / 4));
  const pagination = window.page || window.more ? `<div class="pager">
    <button id="agent-previous" data-page="-1" ${window.page ? "" : "disabled"}>Previous</button>
    <span>Issue page ${window.page + 1}</span>
    <button id="agent-next" data-page="1" ${window.more ? "" : "disabled"}>Next</button>
    </div>` : "";
  const chart = window.lanes.length ? `
    <section class="activity-ledger" aria-label="Workflow timelines">
      <div class="activity-stats">
        <span><strong>${esc(duration(window.effort))}</strong> reported step time</span>
        <span><strong>${esc(duration(window.activeElapsed))}</strong> elapsed with activity</span>
        <span>${window.attemptCount} attempts shown</span>
      </div>
      <div class="activity-axis"><span></span><div>${ticks.map((tick) => `<span>${esc(tick)}</span>`).join("")}</div></div>
      ${window.lanes.map((lane) => {
        const latest = lane.attempts.at(-1);
        return `<button class="activity-lane" data-activity-lane="${esc(laneId(lane))}" aria-controls="agent-history"
          aria-pressed="${lane === selectedLane}">
          <span class="activity-lane-label"><strong>${esc(lane.issue)} · ${esc(lane.lane)}</strong>
            <small>${esc(latest.agent)} · ${attemptLabels[latest.outcome]}</small></span>
          ${activityTrack(lane, window)}
        </button>`;
      }).join("")}
      <div class="activity-legend">${Object.entries(attemptLabels).map(([state, label]) =>
        `<span><i class="attempt-mark ${state}"></i>${label}</span>`).join("")}</div>
      <p class="quiet">Totals cover the intervals shown. Overlapping attempts add to step time and count once toward elapsed activity. Gaps have no plotted step.</p>
      ${window.omittedLanes ? `<p class="quiet">${window.omittedLanes} additional lanes omitted. Open the issue for their history.</p>` : ""}
    </section>` : '<p>No recorded workflow attempts on this page in the selected window.</p>';
  return header + chart + pagination + attemptHistory(selectedLane);
}



const forecastReason = {
  paused: ["Work is paused", "Resume the issue before estimating the remaining active time."],
  stale: ["Timing needs a fresh update", "A task or workflow has a stale timer. Confirm what is running before using an estimate."],
  parallel: ["Multiple steps or tasks are active", "A single workflow estimate cannot account for the work running in parallel."],
  complete: ["Recorded workflow complete", "Check the remaining issue tasks and delivery evidence below."],
  unplanned: ["No remaining workflow to estimate", "Declare the workflow steps and record comparable attempts to build a history."],
  sequence: ["Workflow sequence changed", "The remaining steps do not form the same sequence as the declared workflow."],
  blocked: ["Waiting on a hold", "The active work estimate depends on this hold clearing."],
  learning: ["More comparable runs needed", "The recorded history cannot yet support a range for this checkpoint."],
};

function forecastChart(samples) {
  const ordered = [...samples].sort((a, b) => a.seconds - b.seconds);
  return `<div class="forecast-chart" aria-hidden="true">
    ${ordered.map((sample, index) => `
      <div class="forecast-column ${index === 4 || index === 7 ? "forecast-percentile" : ""}">
        <div class="forecast-bar" data-height="${100 * sample.seconds / ordered.at(-1).seconds}">
          <span>${esc(duration(sample.seconds))}</span>
          ${index === 4 || index === 7 ? `<strong>P${index === 4 ? 50 : 80}</strong>` : ""}
        </div>
      </div>`).join("")}
  </div>
  <p class="quiet">Ten comparable runs, ordered by active time remaining at this checkpoint.</p>`;
}

function forecastView(model, evidenceOpen) {
  if (!model) return '<h1>Remaining effort</h1><p>Select an issue with a workflow to inspect its estimate.</p>';
  const ready = model.reason === "estimated";
  const [title, description] = ready
    ? [
        `${duration(model.p50)} to ${duration(model.p80)} of active work`,
        `Half of the sample runs finished within ${duration(model.p50)}. Eight of ten finished within ${duration(model.p80)}.${model.spent ? ` The estimate accounts for ${duration(model.spent)} already spent at this step.` : ""}`,
      ]
    : forecastReason[model.reason];
  const delivery = model.delivery;
  return `<div class="overview-heading">
      <h1>Remaining effort</h1><p class="quiet">${esc(model.key)} · ${esc(model.title)}</p>
      <p class="quiet">${model.tasksLeft} tasks left${model.testsLeft ? ` · ${model.testsLeft} of them tests` : ""}${model.checkpoint ? ` · ${esc(model.lane)} / ${esc(model.checkpoint)}` : ""}</p>
    </div>
    <section class="forecast-summary">
      <div class="forecast-title"><h2>${esc(title)}</h2>
        ${model.hypothetical ? '<span class="status warning">If the hold clears</span>' : ""}
      </div>
      <p>${esc(description)}</p>
      ${!model.hypothetical && model.blocked.length ? `<p class="attention">${esc(model.blocked.join(" · "))}</p>` : ""}
      ${model.samples ? `<p class="quiet">${model.samples.length} of ${model.required} comparable runs · ${model.screened} recent issue histories checked${model.exhausted ? ` · ${model.exhausted} already exceeded` : ""}</p>` : ""}
      ${ready ? forecastChart(model.samples) : ""}
      ${model.canSimulate ? `<button class="solid-action" id="forecast-scenario" aria-pressed="${model.hypothetical}">
        ${model.hypothetical ? "Return to current status" : "Suppose the hold clears"}
      </button>` : ""}
    </section>
    <div class="brief-grid">
      <section><h2>Delivery</h2>
        <p>${delivery.finished ? "Delivery confirmed." : delivery.next ? `Next stage · ${esc(delivery.next)}${delivery.waiting ? " · waiting" : ""}` : "No delivery stage recorded."}</p>
        <p class="quiet">${delivery.finished ? "See the issue for the release record." : "Review, waiting time, and deployment are outside the active work estimate."}</p>
        <button class="text-action" data-open-forecast-issue="${esc(model.key)}">Open issue</button>
      </section>
      <section><h2>Estimate evidence</h2>
        <details id="forecast-evidence"${evidenceOpen ? " open" : ""}><summary>View method and source issues</summary>
          <p class="quiet">Dailies checks up to 60 recent issue histories in this project. It matches the declared lane and steps, the policy digest when recorded, and the remaining test and task counts at the checkpoint. Stopped attempts and incomplete workflows are excluded.</p>
          <div class="workspace-lines">${(model.samples || []).map((sample) => `
            <button class="workspace-line" data-open-forecast-issue="${esc(sample.key)}">
              <span><strong>${esc(sample.key)}</strong><small>Completed ${esc(date(sample.finished))}</small></span>
              <span>${esc(duration(sample.seconds))}</span>
            </button>`).join("")}</div>
        </details>
      </section>
    </div>`;
}


let teamPerson = route.get("person") || "";
let teamProject = view === "team" ? projectName : "";
let teamSearch = "";
if (view === "team") projectName = "";
const openReports = new Set();

function teamSidebar(board) {
  $("#count").textContent = board.count;
  $("#project").innerHTML = '<option value="">All projects</option>' +
    board.projects.map((name) => `<option>${esc(name)}</option>`).join("");
  $("#project").value = teamProject;
  const sources = board.sources.map((source) => `<button class="issue" data-person="${esc(source.owner)}"
    aria-current="${teamPerson === source.owner}">
    <span class="issue-info"><strong>${esc(source.owner)}</strong>
      <span class="mini">${source.count} items</span></span>
    <small class="${source.stale ? "attention" : ""}">${source.stale ? "Stale · " : ""}Published ${esc(date(source.published))} · ${esc(time(source.published))}</small>
  </button>`).join("");
  $("#list").innerHTML = `<section><h3>Contributors</h3>
    <button class="issue" data-person="" aria-current="${!teamPerson}"><strong>Everyone</strong></button>
    ${sources}</section>`;
  renderedList = renderedProjects = null;
}

function teamReport(record) {
  return `<div class="team-report"><div><strong>${esc(record.owner)}</strong>
    <span>${esc(record.project)} / ${esc(record.key)} · ${record.done} of ${record.total} own tasks</span>
    <span>${esc(record.status)}${record.blockers ? " · " + record.blockers + " blockers" : ""}
      ${record.working.map((activity) => " · " + esc(activity)).join("")}</span>
    <small>Updated ${esc(date(record.updated))} ${esc(time(record.updated))} · Published ${esc(date(record.published))} ${esc(time(record.published))} · Revision ${record.revision}</small>
    ${record.pr_updated != null ? `<small>Last PR update ${esc(date(record.pr_updated))} ${esc(time(record.pr_updated))}</small>` : ""}
    ${record.review_updated != null ? `<small>Last review check ${esc(date(record.review_updated))} ${esc(time(record.review_updated))}</small>` : ""}
    <small>Source ${esc(record.source)}</small></div>
    <div>${record.refs.map((ref) => ref.startsWith("https://")
      ? `<a rel="noopener noreferrer" target="_blank" href="${esc(ref)}">${esc(ref)}</a>`
      : `<code>${esc(ref)}</code>`).join("")}</div></div>`;
}

function teamItem(item) {
  const records = item.records;
  const names = [...new Set(records.map((r) => r.owner))].join(", ");
  const current = [...new Set(records.flatMap((r) => r.working))].join(" · ");
  const status = item.problems.length ? "Review" : records.some((r) => r.stale) ? "Stale"
    : item.blocked ? "Blocked" : item.childCount ? "Feature" : records[0].status;
  const progress = item.total
    ? `<strong>${item.done} / ${item.total}</strong><progress aria-label="Completed tasks" max="${item.total}" value="${item.done}"></progress>`
    : item.disputed ? "Disputed" : "Unplanned";
  const parent = item.parentTitle ? `<small>${esc(item.parentTitle)} › ${esc(records[0].key)}</small>`
    : `<small>${esc(records[0].project)} / ${esc(records[0].key)}</small>`;
  return `<details class="team-item level-${Math.min(4,item.depth)}" data-report="${esc(item.id)}" ${openReports.has(item.id) ? "open" : ""}>
    <summary>
      <div class="team-name">${parent}<strong>${esc(item.title)}</strong>
        ${item.context ? "<small>Parent context</small>" : ""}
        ${current ? `<small>${esc(current)}</small>` : ""}
        ${item.problems.length ? `<small class="attention">${item.problems.join(" · ")}</small>` : ""}
      </div>
      <span class="team-people">${esc(names)}</span>
      <span class="status ${item.problems.length ? "warning" : tone(status.toLowerCase())}">${esc(status)}</span>
      <span class="team-bar">${progress}${item.disputed && item.total ? "<small>Partial</small>" : ""}</span>
    </summary>
    ${records.map(teamReport).join("")}
  </details>`;
}

function teamWorkspace(board) {
  teamSidebar(board);
  const totals = board.totals;
  const filters = [teamProject, teamPerson, teamSearch].filter(Boolean);
  const warnings = board.warnings.map((msg) => `<p class="attention">${esc(msg)}</p>`).join("");
  const incomplete = totals.disputed
    ? `<p class="attention">Totals exclude ${totals.disputed} disputed progress ${totals.disputed === 1 ? "report" : "reports"}. Expand the rows marked Review.</p>` : "";
  const empty = data.configured ? "No published work matches this view." :
    "Open a shared folder with dailies web --team-folder DIR.";
  $("#detail").innerHTML = `<section class="team-board">
    <div class="overview-heading"><h1>Team progress</h1>
    <p>${board.count} items · ${board.unassigned} outside features · ${totals.blocked} blocked</p>
    ${filters.length ? `<button class="text-action" id="clear-team">Clear filters · ${filters.map(esc).join(" / ")}</button>` : ""}
    </div>
    ${warnings}${incomplete}
    ${board.items.length ? `<section class="team-total">
      <div><strong>${totals.done} of ${totals.total} tasks complete</strong>
        <span>${totals.total - totals.done} remaining</span></div>
      ${totals.total ? `<progress aria-label="Team task progress" max="${totals.total}" value="${totals.done}"></progress>` : ""}
    </section>
    <div class="team-head"><span>Features and issues</span><span>Contributors</span><span>Status</span><span>Tasks</span></div>
    ${board.items.map(teamItem).join("")}` : `<p>${empty}</p>`}
    ${board.more || board.page ? `<div class="pager"><button data-page="-1" ${board.page ? "" : "disabled"}>Previous</button>
       <span>Page ${board.page + 1}</span><button data-page="1" ${board.more ? "" : "disabled"}>Next</button></div>` : ""}
  </section>`;
  document.querySelectorAll("[data-report]").forEach((el) => {
    el.ontoggle = () => {
      if (!el.isConnected) return;
      if (el.open) openReports.add(el.dataset.report);
      else openReports.delete(el.dataset.report);
    };
  });
}


function renderTour() {
  const panel = $("#tour");
  const toggle = $("#tour-toggle");
  toggle.hidden = !data.demo;
  const step = chapters[tourIndex];
  panel.hidden = !step;
  toggle.textContent = step ? "End tour" : "Take tour";
  toggle.setAttribute("aria-expanded", String(Boolean(step)));
  if (!step || panel.dataset.step === step.id) return;
  panel.dataset.step = step.id;
  panel.innerHTML = `
    <div class="tour-top"><strong>Demo tour</strong>
      <span>${tourIndex + 1} of ${chapters.length}</span>
    </div>
    <div class="tour-track" aria-hidden="true">${chapters.map((_, i) =>
      `<span class="${i <= tourIndex ? "seen" : ""}"></span>`).join("")}</div>
    <label class="tour-pick"><select id="tour-pick" aria-label="Jump to a feature">
      ${chapters.map((item, i) =>
        `<option value="${i}" ${i === tourIndex ? "selected" : ""}>${esc(item.label)}</option>`).join("")}
    </select>${icon("down")}</label>
    <div class="tour-story" aria-live="polite">
      <h2>${esc(step.title)}</h2>
      <p>${esc(step.story)}</p>
      <p class="tour-try">${icon("right")}<span>${esc(step.try)}</span></p>
    </div>
    ${step.id === "team" ? `<div class="tour-options" aria-label="Filter by contributor">
      <button data-person="">Everyone</button><button data-person="Riley">Riley</button>
      <button data-person="Sam">Sam</button></div>` : ""}
    ${step.id === "preflight" ? `<div class="tour-options" aria-label="Compare check results">
      <button data-example="API-142">Failing</button><button data-example="WEB-87">Passing</button>
      <button data-example="DATA-33">Missing</button></div>` : ""}
    <details class="tour-cli">
      <summary>Terminal examples</summary>
      <p>${esc(step.detail)}</p>
      <pre><code>${esc(step.cli)}</code></pre>
      <small>Illustrations only. The tour runs no commands.</small>
    </details>
    <div class="tour-actions">
      <button id="tour-back" ${tourIndex ? "" : "disabled"}>Back</button>
      <button id="tour-next">${tourIndex + 1 === chapters.length ? "Finish" : "Next"}${icon("right")}</button>
    </div>`;
  panel.scrollTop = 0;
  $("#tour-pick").onchange = (event) => visitChapter(Number(event.target.value), "tour-pick");
  $("#tour-next").onclick = () => visitChapter(tourIndex + 1, "tour-next");
  $("#tour-back").onclick = () => visitChapter(tourIndex - 1, "tour-back");
}

function visitChapter(index, focus) {
  if (!data?.demo) return;
  clearTimeout(timer);
  const step = chapters[index];
  tourIndex = step ? index : -1;
  drawer(false);
  renderTour();
  if (!step) {
    saveRoute();
    $("#tour-toggle").focus({ preventScroll: true });
    return;
  }
  view = step.view || "work";
  selected = step.issue || "";
  projectName = step.project || "";
  expanded = step.milestone || "";
  resetMilestoneTasks();
  taskIssue = step.taskIssue || "";
  tab = step.tab || "Tasks";
  teamSearch = teamProject = teamPerson = activityLane = $("#search").value = "";
  activityHours = 1;
  forecastHypothetical = briefPreview = false;
  page = hierarchyOffset = 0;
  historyLimit = 8;
  delete $("#detail").dataset.issue;
  saveRoute();
  window.scrollTo(0, 0);
  if (focus) {
    const target = document.getElementById(focus);
    (target.disabled ? $("#tour-next") : target).focus({ preventScroll: true });
  }
  load(true);
}
$("#tour-toggle").onclick = () => visitChapter(tourIndex < 0 ? 0 : -1, "tour-next");

function render() {
  const issue = data.issue;
  if (!data.demo) tourIndex = -1;
  renderTour();
  document.querySelectorAll(".tour-options button").forEach((button) => {
    const active = button.hasAttribute("data-person") ? button.dataset.person === teamPerson
      : button.dataset.example === issue?.key;
    button.setAttribute("aria-pressed", String(active));
  });
  $("#workspace").classList.toggle("demo", data.demo);
  $("#workspace").textContent = data.demo ? "Demo workspace" : "Local workspace";
  $("#mode").textContent = data.demo
    ? "Demo times stay at launch so the examples remain available. Run dailies web for live updates to your own work."
    : "This view reads your local Dailies database and checks for changes every two seconds.";
  document.querySelectorAll("[data-view]").forEach((button) => {
    if (button.dataset.view === view) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  $("#list").setAttribute("aria-label",view === "team" ? "Contributors" : "Issues");
  if (view === "team") {
    page = data.team.page;
    teamWorkspace(data.team);
    return;
  }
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
  if (data.forecast) setSelection(data.forecast.key);
  showList();
  if (view !== "work") {
    delete $("#detail").dataset.issue;
    $("#detail").innerHTML = view === "portfolio"
      ? portfolioView(data.overview)
      : view === "activity" ? activityView(data.activity)
      : view === "forecast" ? forecastView(data.forecast, $("#forecast-evidence")?.open)
      : briefingView(data.briefing);
    document.querySelectorAll(".milestone-track progress").forEach((bar) => {
      bar.style.flexGrow = bar.value;
    });
    document.querySelectorAll(".forecast-bar").forEach((bar) => {
      bar.style.height = bar.dataset.height + "%";
    });
    document.querySelectorAll(".attempt-segment").forEach((segment) => {
      segment.style.left = segment.dataset.offset + "%";
      segment.style.width = segment.dataset.span + "%";
    });
    return;
  }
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
    ["Repositories", issue.repositories?.count || 0],
    ["Preflight", null],
    ["Hierarchy", issue.hierarchy?.child_count || null],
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
        <button data-tab="${name}">${name}${count === null ? "" : ` <span>${count}</span>`}</button>`,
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
    project: projectName,
    view,
    key: selected,
    page,
    history: historyLimit,
  });
  if (view === "team") {
    params.set("project",teamProject);
    params.set("person",teamPerson);
    params.set("q",teamSearch);
  }
  if (view === "activity") params.set("hours", activityHours);
  if (view === "work" && hierarchyOffset) params.set("hierarchyOffset", hierarchyOffset);
  if (view === "forecast" && forecastHypothetical) params.set("hypothetical", "1");
  if (view === "portfolio" && expanded && taskIssue) {
    params.set("milestone", expanded);
    params.set("taskIssue", taskIssue);
    params.set("taskPage", taskPage);
  }
  const query = params.toString();
  const headers = { "X-Dailies": "1" };
  if (!force && query === lastQuery && cachedTag) headers["If-None-Match"] = cachedTag;
  try {
    const transport = window.dailiesSnapshot || fetch;
    const response = await transport("/api/work?" + query, { headers, signal: controller.signal });
    if (response.status !== 304) {
      const next = await response.json();
      if (!response.ok) throw new Error(next.error);
      data = next;
      if (next.overview?.taskScope) taskPage = next.overview.taskScope.page;
      cachedTag = response.headers.get("ETag");
      lastQuery = query;
      const focus = document.activeElement;
      const focusAttribute = ["data-group", "data-tab", "data-key", "data-milestone", "data-project", "data-scope-issue", "data-milestone-group", "data-activity-lane"]
        .find((attribute) => focus.hasAttribute(attribute));
      const restore = focusAttribute && focus.getAttribute(focusAttribute);
      const focusId = focus.id;
      render();
      if (focusAttribute) {
        [...document.querySelectorAll("[" + focusAttribute + "]")]
          .find((b) => b.getAttribute(focusAttribute) === restore)
          ?.focus({ preventScroll: true });
      } else if (focusId) {
        document.getElementById(focusId)?.focus({ preventScroll: true });
      }
    }
    $("#error").hidden = true;
    $("#connection").textContent = window.dailiesSnapshot ? "Offline demo" : data?.demo ? "Demo" : "Live";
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
  if (view === "team") teamSearch = $("#search").value;
  forecastHypothetical = false;
  selected = "";
  page = 0;
  load();
}
let timer;
$("#search").oninput = () => {
  clearTimeout(timer);
  timer = setTimeout(filter, 150);
};
$("#project").onchange = (e) => {
  if (view === "team") teamProject = e.target.value;
  else projectName = e.target.value;
  expanded = "";
  resetMilestoneTasks();
  saveRoute();
  filter();
};
document.addEventListener("change", (e) => {
  if (e.target.id !== "activity-hours") return;
  activityHours = Number(e.target.value);
  page = 0;
  load();
});
$("#refresh").onclick = () => load(true);
$("#help").onclick = () => $("dialog").showModal();
$("#close").onclick = () => $("dialog").close();
$("#menu").onclick = () => {
  if (tourIndex >= 0) visitChapter(-1);
  drawer(true);
};
$("#dismiss").onclick = $("#shade").onclick = () => drawer(false);
document.addEventListener("keydown", (e) => {
  if ($("dialog").open || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "/" && !e.target.matches("input,textarea,[contenteditable]")) {
    e.preventDefault();
    if (tourIndex >= 0) visitChapter(-1);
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
  if (button.hasAttribute("data-person") || button.id === "clear-team") {
    teamPerson = d.person || "";
    if (button.id === "clear-team") {
      $("#search").value = "";
      teamProject = "";
    }
    drawer(false);
    saveRoute();
    filter();
  }
  if (d.example && data.demo) {
    tab = "Preflight";
    setSelection(d.example);
    load();
  }
  if (d.view) {
    if (tourIndex >= 0) visitChapter(-1);
    if (d.view !== view && (view === "team" || d.view === "team")) {
      $("#search").value = d.view === "team" ? teamSearch : "";
      drawer(false);
    }
    if (d.view !== view) {
      page = 0;
      forecastHypothetical = false;
    }
    view = d.view;
    saveRoute();
    window.scrollTo(0, 0);
    load();
  }
  if (button.hasAttribute("data-project")) {
    projectName = d.project;
    expanded = "";
    resetMilestoneTasks();
    $("#project").value = projectName;
    $("#search").value = "";
    saveRoute();
    filter();
    window.scrollTo(0, 0);
  }
  if (button.hasAttribute("data-milestone")) {
    expanded = expanded === d.milestone ? "" : d.milestone;
    resetMilestoneTasks();
    saveRoute();
    button.setAttribute("aria-expanded", String(expanded === d.milestone));
    const panel = document.getElementById("milestone-detail");
    panel.innerHTML = expanded ? milestoneDetail(data.overview.plan.groups) : "";
    document.querySelectorAll("[data-milestone]").forEach((other) => {
      other.setAttribute("aria-expanded", String(other.dataset.milestone === expanded));
    });
    load();
  }
  if (d.activityLane) {
    activityLane = d.activityLane;
    const lane = data.activity.lanes.find((item) => laneId(item) === activityLane);
    $("#agent-history").outerHTML = attemptHistory(lane);
    document.querySelectorAll("[data-activity-lane]").forEach((row) => {
      row.setAttribute("aria-pressed", String(row === button));
    });
  }
  if (d.scopeIssue) {
    const open = taskIssue === d.scopeIssue;
    resetMilestoneTasks();
    if (!open) taskIssue = d.scopeIssue;
    saveRoute();
    load();
  }
  if (d.scopePage !== undefined) {
    taskPage = Number(d.scopePage);
    milestoneFolded.clear();
    load();
  }
  if (d.milestoneGroup) {
    const id = Number(d.milestoneGroup);
    if (milestoneFolded.has(id)) milestoneFolded.delete(id);
    else milestoneFolded.add(id);
    $("#scoped-tasks").innerHTML = milestoneTaskTree(data.overview.taskScope);
    document.querySelector('[data-milestone-group="' + id + '"]')?.focus({ preventScroll: true });
  }
  if (button.id === "forecast-scenario") {
    forecastHypothetical = !forecastHypothetical;
    load();
  }
  if (d.openForecastIssue) {
    view = "work";
    $("#search").value = "";
    page = 0;
    setSelection(d.openForecastIssue);
    window.scrollTo(0, 0);
    load();
  }
  if (d.key) {
    if (button.hasAttribute("data-cross-project")) {
      $("#search").value = "";
      projectName = d.issueProject || "";
      $("#project").value = projectName;
      page = 0;
    }
    if (view === "forecast" && button.closest("#list")) {
      forecastHypothetical = false;
    } else {
      view = "work";
    }
    setSelection(d.key);
    drawer(false);
    window.scrollTo(0, 0);
    load();
  }
  if (d.page) {
    page += Number(d.page);
    forecastHypothetical = false;
    selected = "";
    $("#list").scrollTop = 0;
    load();
  }
  if (button.id === "jump") $(".timeline").scrollIntoView({ block: "start" });
  if (d.treePage) {
    hierarchyOffset += Number(d.treePage) * data.issue.hierarchy.limit;
    load();
  }
  if (d.tab) {
    tab = d.tab;
    saveRoute();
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
    $("#project").value = projectName = "";
    saveRoute();
    filter();
  }
  if (button.id === "copy-brief") {
    const text = $("#brief-text");
    try {
      await navigator.clipboard.writeText(text.value);
      if ($("#brief-message")) $("#brief-message").textContent = "Briefing copied.";
    } catch {
      if (view !== "briefing" || !$("#brief-text")) return;
      $("#brief-text").hidden = false;
      briefPreview = true;
      $("#preview-brief").setAttribute("aria-expanded", "true");
      $("#brief-text").select();
      $("#brief-message").textContent = "Text selected. Use your browser’s copy command.";
    }
  }
  if (button.id === "preview-brief") {
    const text = $("#brief-text");
    text.hidden = !text.hidden;
    briefPreview = !text.hidden;
    button.setAttribute("aria-expanded", String(!text.hidden));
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
window.addEventListener("hashchange", () => location.reload());
load();
if (!window.dailiesSnapshot) {
  setInterval(() => {
    if (!document.hidden && !request) load();
  }, 2000);
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) load();
});
