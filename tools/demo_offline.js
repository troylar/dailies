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
    const pieces = attempts.flatMap(attempt => attempt.pieces).sort((a, b) => a[0] - b[0]);
    let effort = 0, activeElapsed = 0, end = window.from;
    for (const [from, to] of pieces) {
      effort += to - from;
      activeElapsed += Math.max(0, to - Math.max(from, end));
      end = Math.max(end, to);
    }
    return {
      ...window, lanes, page, more: issues.length > start + demo.activityPageSize,
      attemptCount: attempts.length, omittedLanes: 0, effort, activeElapsed,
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

  function view(params) {
    const mode = params.get("view") || "work";
    const project = params.get("project") || "";
    const q = (params.get("q") || "").trim().toLowerCase();
    const page = Number(params.get("page")) || 0;
    if (mode === "team") {
      return {demo: true, configured: true, team: teamBoard(project, params.get("person") || "", q)};
    }
    const matches = matchingRows(project, q);
    const rows = matches.slice(page * 60, (page + 1) * 60);
    const key = params.get("key") || rows[0]?.key;
    const issue = demo.issues[key];
    const response = {rows, count: matches.length, pageSize: 60, projects: demo.projects, demo: true};
    if (mode === "work" && rows.length && issue) {
      response.issue = {...issue, events: issue.events.slice(0, Number(params.get("history")) || 8)};
    }
    if (mode === "portfolio") {
      const taskScope = demo.scopes[project]?.[params.get("milestone")]?.[params.get("taskIssue")];
      response.overview = {...(demo.overview[project] || demo.overview[""]), taskScope};
    }
    if (mode === "briefing") response.briefing = demo.briefing[project] || demo.briefing[""];
    if (mode === "activity") {
      response.activity = activityWindow(Number(params.get("hours")), page, new Set(matches.map(row => row.key)));
    }
    if (mode === "forecast" && rows.length && issue) {
      response.forecast = demo.forecast[key][params.get("hypothetical") === "1" ? 1 : 0];
    }
    return response;
  }

  window.dailiesSnapshot = async (url, {headers}) => {
    if (headers["If-None-Match"]) return new Response(null, {status: 304});
    const params = new URL(url, "https://offline.invalid").searchParams;
    return new Response(JSON.stringify(view(params)), {
      headers: {"Content-Type": "application/json", ETag: '"offline-demo"'},
    });
  };
  if (!location.hash) history.replaceState(null, "", "#view=team&tour=team");
})();
