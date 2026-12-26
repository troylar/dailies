(() => {
  "use strict";
  const demo = JSON.parse(document.querySelector("#demo-data").textContent);

  function searchIndex(fields) {
    return fields.flat().join(" ").toLowerCase();
  }

  function matchingRows(project, search) {
    return demo.rows.filter(row => {
      const issue = demo.issues[row.key];
      return (!project || row.project === project) &&
        searchIndex([row.key, row.title, row.project, issue.refs, issue.users]).includes(search);
    });
  }

  function activityWindow(hours, page, keys) {
    const window = demo.activity[hours] || demo.activity[1];
    const matches = window.lanes.filter(lane => keys.has(lane.issue));
    const issues = [...new Set(matches.map(lane => lane.issue))];
    const start = page * demo.activityPageSize;
    const visible = new Set(issues.slice(start, start + demo.activityPageSize));
    const lanes = matches.filter(lane => visible.has(lane.issue));
    const attempts = lanes.flatMap(lane => lane.attempts);
    function totals(filter) {
      const pieces = attempts.filter(filter).flatMap(a => a.pieces).sort((a, b) => a[0] - b[0]);
      let effort = 0, elapsed = 0, end = window.from;
      for (const [from, to] of pieces) {
        effort += to - from;
        elapsed += Math.max(0, to - Math.max(from, end));
        end = Math.max(end, to);
      }
      return {effort, elapsed};
    }
    const {effort, elapsed:activeElapsed} = totals(a => !a.wait && !a.observed);
    const waitElapsed = totals(a => a.wait).elapsed || undefined;
    const toolElapsed = totals(a => a.observed).elapsed || undefined;
    return {
      ...window, lanes, page, more: issues.length > start + demo.activityPageSize,
      attemptCount: attempts.length, omittedLanes: 0, effort, activeElapsed, waitElapsed, toolElapsed,
    };
  }

  function teamBoard(project, person, search) {
    const original = demo.team;
    const items = original.items.map(item => ({...item}));
    const originals = new Map(original.items.map(item => [item.id, item]));
    const nodes = new Map(items.map(item => [item.id, item]));
    const fields = ["done", "total", "disputed"];
    for (const item of original.items) {
      const parent = nodes.get(item.parent);
      if (parent) {
        for (const field of fields) parent[field] -= item[field];
      }
    }
    const totals = {done: 0, total: 0, disputed: 0, blocked: 0};
    const visible = new Set();
    let count = 0, unassigned = 0;
    for (const item of items) {
      const matches = item.records.some(record => (!project || record.project === project) &&
        (!person || record.owner === person) &&
        searchIndex([record.title, item.title, record.key, record.owner, record.project, record.refs]).includes(search));
      if (matches) {
        count++;
        if (!item.parent && !originals.get(item.id).childCount) unassigned++;
        visible.add(item.id);
        for (const field of fields) totals[field] += item[field];
        if (item.blocked) totals.blocked++;
      } else {
        for (const field of fields) item[field] = 0;
        item.context = true;
      }
    }
    for (const item of [...items].reverse()) {
      if (!visible.has(item.id) || !item.parent) continue;
      const parent = nodes.get(item.parent);
      visible.add(parent.id);
      for (const field of fields) parent[field] += item[field];
    }
    return {...original, items: items.filter(item => visible.has(item.id)), totals, count, unassigned};
  }

  // The groups of one list page, cut like dailies/pages.py does.
  function cutGroups(mode, rows, groupOf, labels, params, all) {
    const {short, first, spare, more, closed} = demo.listLimits;
    const chosen = params.get("state") || "";
    const presses = new Map((params.get("open") || "").split(",").filter(Boolean).map(part => {
      const [name, count] = part.split(":");
      return [name, Number(count)];
    }));
    const names = Object.keys(labels).filter(name => rows.some(row => groupOf(row) === name));
    const full = all || rows.filter(row => groupOf(row) !== "done").length <= short;
    const single = chosen || (names.length === 1 ? names[0] : "");
    if (single && !presses.has(single)) presses.set(single, 1);
    const members = name => rows.filter(row => groupOf(row) === name);
    return {
      counts: Object.fromEntries(names.map(name => [name, members(name).length])), chosen: chosen || null, full,
      groups: names.filter(name => !chosen || name === chosen).map(name => {
        const found = members(name);
        let limit = presses.get(name) * more || (full && name !== "done" ? short : closed[mode].includes(name) ? 0 : first);
        if (found.length - limit <= spare) limit = found.length;
        return {id: name, label: labels[name], count: found.length, rows: found.slice(0, limit)};
      }),
    };
  }

  const issueLabels = {needs_you: "Needs you", stuck: "Stuck", working: "Working", waiting: "Waiting", quiet: "Quiet",
    next: "Next up", todo: "Not started", paused: "Paused", done: "Done"};
  const projectLabels = {look: "Needs a look", moving: "Moving", calm: "Quiet", done: "Done"};
  const kindLabels = {person: "People", assistant: "Assistants"};

  const drillFields = ["name", "project", "stage", "milestone"];
  function drillPage(mode, params) {
    const {page} = demo.drills.find(drill => drill.view === mode && drillFields.every(field => (drill[field] || "") === (params.get(field) || "")));
    return {...page, ...cutGroups("issues", page.groups.flatMap(group => group.rows), row => row.state, issueLabels, params)};
  }

  function listPage(mode, params, included) {
    const q = (params.get("q") || "").trim().toLowerCase();
    const base = mode === "project" ? demo.projectPages[params.get("project")] : demo.lists[mode];
    if (mode === "more") return base;
    let rows = base.groups.flatMap(group => group.rows);
    if (mode === "projects") {
      rows = rows.filter(row => searchIndex([row.name, ...matchingRows(row.name, "").map(item => demo.issues[item.key].users)]).includes(q));
      return {...base, ...cutGroups(mode, rows, row => row.group, projectLabels, params)};
    }
    if (mode === "people") {
      rows = rows.filter(row => searchIndex([row.name, ...row.items.map(item => `${item.key} ${item.title}`)]).includes(q));
      const kinds = Object.fromEntries(Object.keys(kindLabels).map(kind => [kind, rows.filter(row => row.kind === kind).length]).filter(([, count]) => count));
      const kind = params.get("kind") || "";
      const shown = rows.filter(row => !kind || row.kind === kind);
      // The sample is short, so it always reads as people, then their assistants.
      const {groups} = cutGroups(mode, shown, row => row.kind, kindLabels, new URLSearchParams(), true);
      return {...base, groups, kinds, kind: kind || null, asking: rows.filter(row => row.state === "needs_you").length,
        working: rows.filter(row => row.states.includes("working")).length};
    }
    const delivery = params.get("delivery");
    const project = params.get("project") || "";
    const keys = new Set(matchingRows(project, q)
      .filter(row => included(row) && (!delivery || demo.delivery[row.key] === delivery)).map(row => row.key));
    rows = rows.filter(row => keys.has(row.key));
    if (params.get("sort") === "oldest") {
      const order = demo.rows.map(row => row.key);
      rows.sort((a, b) => order.indexOf(b.key) - order.indexOf(a.key));
    }
    if (params.get("sort") === "project") rows.sort((a, b) => a.project.localeCompare(b.project));
    const scope = mode === "issues" && project ? demo.projectPages[project] : base;
    const totals = Object.fromEntries(["done", "total", "open", "issues", "states", "waiting"].map(name => [name, scope[name]]));
    return {...base, ...totals, ...cutGroups("issues", rows, row => row.state, issueLabels, params)};
  }

  function view(params) {
    const mode = params.get("view") || "work";
    const project = params.get("project") || "";
    const q = (params.get("q") || "").trim().toLowerCase();
    const page = Number(params.get("page")) || 0;
    if (mode === "team") {
      return {demo: true, configured: true, team: teamBoard(project, params.get("person") || "", q)};
    }
    if (["person", "pulls", "milestone"].includes(mode)) return drillPage(mode, params);
    const lists = ["issues", "projects", "project", "people", "more"].includes(mode);
    const mine = mode === "work" && params.get("mine") === "1";
    const states=mode==="work"||lists?(params.get("status")||"").split(",").filter(Boolean):[];
    function included(row) {
      const state=row.status.replaceAll(" ","-");
      return states.some(s=>s==="open"?state!=="delivered":s==="done"?state==="delivered":
        s==="in-progress"?["active","workflow-pending","delivery-pending"].includes(state):state===s);
    }
    if (lists) return listPage(mode, params, row => !states.length || included(row));
    const delivery = mode === "work" && params.get("delivery");
    const matches = matchingRows(project, q).filter(row =>
      (!mine || row.mine) && (!states.length || included(row)) &&
      (!delivery || demo.delivery[row.key] === delivery));
    if (params.get("sort") === "oldest") matches.reverse();
    if (params.get("sort") === "project") matches.sort((a,b) => a.project.localeCompare(b.project));
    const rows = matches.slice(page * 60, (page + 1) * 60);
    const key = (mine || delivery || states.length ? rows.find(row => row.key === params.get("key"))?.key : params.get("key")) || rows[0]?.key;
    const issue = demo.issues[key];
    const response = {rows, now:demo.now, count: matches.length, pageSize: 60, projects: demo.projects, viewer:"Riley", waitingCount: demo.rows.filter(row => row.mine).length, demo: true};
    if (mode === "work" && rows.length && issue) {
      response.issue = {...issue, events: issue.events.slice(0, Number(params.get("history")) || 8)};
    }
    if (mode === "portfolio") {
      const taskScope = demo.scopes[project]?.[params.get("milestone")]?.[params.get("taskIssue")];
      response.overview = {...(demo.overview[project] || demo.overview[""]), taskScope};
    }
    if (mode === "briefing") {
      const windows = demo.briefing[project] || demo.briefing[""];
      response.briefing = windows[Number(params.get("days"))] || windows[1];
    }
    if (mode === "activity") {
      response.activity = activityWindow(Number(params.get("hours")), page, new Set(matches.map(row => row.key)));
    }
    if (mode === "forecast" && rows.length && issue) {
      response.forecast = demo.forecast[key][params.get("hypothetical") === "1" ? 1 : 0];
    }
    return response;
  }

  window.dailiesSnapshot = async (url, {headers}) => {
    if (url === "/releases.json") return new Response(JSON.stringify(demo.releases));
    if (headers["If-None-Match"]) return new Response(null, {status: 304});
    const params = new URL(url, "https://offline.invalid").searchParams;
    return new Response(JSON.stringify(view(params)), {
      headers: {"Content-Type": "application/json", ETag: '"offline-demo"'},
    });
  };
  if (!location.hash) history.replaceState(null, "", "#view=team&tour=team");
})();
