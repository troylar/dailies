"use strict";
// The Split look's shared parts: today's lanes, the line and its time tag, and the empty and loading states.
// The server decides every status and every segment. This file only places them. Sizes are SVG attributes,
// because the content security policy blocks inline styles. Every name and title is escaped.
{
  const esc = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
  const many = (count, noun, plural = noun + "s") => `${count.toLocaleString()} ${count === 1 ? noun : plural}`;
  const HOUR = 3600;
  const AHEAD = 60; // Minutes across the blank side. They are drawn larger than the hours behind.
  const open = new Set(); // Lanes somebody opened.
  const shut = new Set(); // Issues somebody folded.
  const view = {who: "", lanes: 50};
  const CROWDED = 10; // With more issues than this, those where everyone is quiet or done are folded.
  let calmOpen = false;
  const SMALL = 8; // Up to this many rows, Now folds nothing.
  const STUCK_ROWS = 3; // Stuck rows in sight on Now. Every other state folds to one line.
  const unfolded = new Set(); // Folds somebody opened.
  let before = null; // What was stuck when the page was first folded.
  const filed = new Map(); // The state each issue was filed under at the last drawing.
  // Stuck within the last hour, or not there when the page opened, is never folded.
  const fresh = (id, at, now) => now - at < HOUR || Boolean(before && !before.has(id));
  const stamp = (at) => new Date(at * 1000);
  const time = (at) => stamp(at).toLocaleTimeString("en-US", {hour: "numeric", minute: "2-digit"});
  const minutes = (seconds) => Math.max(1, Math.ceil(seconds / 60));
  const past = (at, now) => {
    const m = Math.max(1, Math.floor((now - at) / 60));
    return m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h` : many(Math.floor(m / 1440), "day");
  };
  const percent = (value) => Math.max(0, Math.min(100, value)).toFixed(2) + "%";

  // The six shapes of DESIGN.md. Quiet is a dashed circle, the shape Dailies already uses for it.
  const shapes = {
    needs: '<path d="M10 0 20 10 10 20 0 10z" fill="currentColor"/><path d="M10 5v6M10 13v2" class="cut" stroke-width="2.2"/>',
    working: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 2a8 8 0 0 1 0 16z" fill="currentColor"/>',
    waiting: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 5v5h4" fill="none" stroke="currentColor" stroke-width="2"/>',
    stuck: '<path d="M10 1.5 19 18H1z" fill="none" stroke="currentColor" stroke-width="2"/><path d="M10 7v5M10 14v1.8" stroke="currentColor" stroke-width="2"/>',
    done: '<circle cx="10" cy="10" r="9" fill="currentColor"/><path d="M5.8 10.3l2.9 2.9 5.6-6" fill="none" class="cut" stroke-width="2.2"/>',
    quiet: '<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="3 3"/>',
  };
  const words = {needs: "Needs you", working: "Working", waiting: "Waiting", stuck: "Stuck", done: "Done", quiet: "Quiet"};
  const kinds = {work: "Worked", now: "Going on now", gap: "No word", wait: "Waiting, not work", ask: "Waiting for you"};
  const shape = (state) => `<svg class="shape" viewBox="0 0 20 20" aria-hidden="true">${shapes[state]}</svg>`;
  const laneId = (row) => [row.key, row.user, row.actor].join("\u001f");

  // Every bar of one lane, on a track whose right end is now.
  function track(row, day) {
    const span = day.until - day.since;
    const x = (at) => (at - day.since) / span * 100;
    const bars = row.bars.filter(([, end]) => end > day.since).map(([start, end, kind]) => {
      const from = Math.min(99.4, Math.max(0, x(start)));
      return `<rect class="seg ${kind}" x="${percent(from)}" y="10" width="${percent(Math.max(0.6, x(end) - from))}" height="14"${
        kind === "gap" ? ' fill="url(#split-fade)"' : kind === "wait" ? ' fill="url(#split-wait)"' : ""}/>`;
    }).join("");
    const marks = row.marks.filter(([at]) => at >= day.since).map(([at, kind]) => kind === "commit"
      ? `<circle class="commit" cx="${percent(x(at))}" cy="5" r="3.5"/>`
      : `<circle class="pull" cx="${percent(x(at))}" cy="5" r="4"/>`).join("");
    return `<svg class="tk" width="100%" height="28" aria-hidden="true">${bars}${marks}</svg>`;
  }
  // The same bars in words, for a screen reader and for anybody who opens the lane.
  const spoken = (row) => row.bars.slice(-6).map(([start, end, kind]) => `${kinds[kind]}, ${time(start)} to ${time(end)}`).join(". ");

  // Stuck work says where to look, one press away.
  const see = (row, id, to) => `<a class="link" id="${esc(id)}" ${to.issue(row.key)}>See where</a>`;
  function ahead(row, day, to, terse) {
    if (terse && row.state === "working" && !row.eta && !row.untimed) return "";
    if (row.state === "stuck") return `<span class="say"><b>Stuck</b> ${see(row, "see-" + laneId(row), to)}</span>`;
    if (row.state === "working" && row.eta) {
      const [low, high] = row.eta.map(minutes);
      const label = high <= low ? `About ${high} min` : row.eta[0] <= 0 ? `Up to ${high} min` : `${low} to ${high} min`;
      const x = (m) => percent(Math.min(m, AHEAD * 0.62) / AHEAD * 100);
      const wide = (from, until) => percent((Math.min(until, AHEAD * 0.62) - Math.min(from, AHEAD * 0.62)) / AHEAD * 100);
      const sure = row.eta[0] <= 0 ? 0 : low;
      return `<span class="say short">${esc(label)}</span><svg class="eta" width="100%" height="28" role="img" aria-label="${esc(label + " left, from past tasks on this issue")}">
        <rect class="sure" x="0" y="7" width="${x(sure)}" height="14"/>
        <rect class="may" x="${x(sure)}" y="7" width="${wide(sure, high)}" height="14" fill="url(#split-may)"/>
        <text x="${x(high)}" dx="8" y="19">${esc(label)}</text></svg>`;
    }
    // Work with no known start gets no clock. What is known is when the server last heard of it.
    const text = row.state === "working" ? row.untimed ? `Last heard ${time(row.heard)}` : "No estimate"
      : row.state === "quiet" ? `Last heard ${time(row.heard)}`
      : row.state === "waiting" ? row.on ? `Waiting for ${nameOf(row.on)}` : "Waiting"
      : row.state === "done" ? row.untimed ? "Done, time unknown" : "Done" : "";
    return `<span class="say">${esc(text)}</span>`;
  }

  // Yes and No only where the question can be answered that way. Every question takes a written answer.
  function actions(request, id, ask) {
    if (!ask) return "";
    const yesNo = /^(should|can|could|is|are|do|does|did|may|shall|will|would|ok|okay)\b[^?？]*[?？]\s*$/i.test(request.question)
      && !/\bor\b/i.test(request.question);
    return yesNo ? ask(request, "yes-" + id, "Yes", "Yes") + ask(request, "no-" + id, "No", "No") + ask(request, "say-" + id, "Say more")
      : ask(request, "say-" + id);
  }
  function question(row, options) {
    const id = `${row.key}-${row.ask.task}-${row.ask.at}-${row.actor}`;
    const request = {key: row.key, project: row.project, task: row.ask.task, task_name: row.ask.name, at: row.ask.at, question: row.ask.question,
      who: [{actor: row.actor, user: row.user}]};
    return `<div class="fq"><p><b>${esc(row.ask.question)}</b></p><span>${actions(request, id, options.ask)}</span></div>`;
  }
  // What needs you, leading the page across both sides: the oldest question large, the rest under it.
  function lead(needs, total, {to, ask, open, now, rows = 50}) {
    if (!needs.length) return "";
    const [first, ...rest] = needs;
    const id = (row) => `${row.key}-${row.task}-${row.at}`;
    const who = (row) => nameOf(row.who[0]?.actor || row.who[0]?.user) || "Somebody";
    // A wait that names nobody who may answer is shown to everyone who may, with the name it used.
    const about = (row) => `${row.team ? "For someone on the team. " : ""}${esc(who(row))} ${/[?？]\s*$/.test(row.question) ? "asks" : "says"}${row.team ? " " + esc(nameOf(row.on)) : ""}, on
      <a id="about-${esc(id(row))}" ${to.issue(row.key)}>${esc(row.title)}</a>, ${row.untimed ? "time unknown" : `${past(row.at, now)} ago`}`;
    const shown = open ? rest.slice(0, rows - 1) : needs.length <= 4 ? rest : rest.slice(0, 2);
    const list = shown.map((row) => `<li><span><b>${esc(row.question)}</b><small>${about(row)}</small></span><div>${actions(row, id(row), ask)}</div></li>`).join("");
    const more = open && needs.length > rows ? `<button type="button" class="button fold" id="more-questions">Show ${Math.min(50, needs.length - rows)} more</button> ` : "";
    const fold = needs.length > 4 ? `${more}<button type="button" class="button fold" id="all-questions" aria-expanded="${open}">${
      open ? "Show fewer" : `Show all ${total.toLocaleString()}`}</button>` : "";
    return `<section class="lead" aria-label="Needs you"><div class="card-now"><h2>${esc(first.question)}</h2><p>${about(first)}</p>
      <div class="acts">${actions(first, id(first), ask)}</div>${list ? `<ul>${list}</ul>` : ""}${fold}</div></section>`;
  }

  function lane(row, day, options) {
    const id = laneId(row);
    const shown = open.has(id);
    const name = `lane-${id}`;
    const asking = row.state === "needs";
    // The server words a wait with the address it was asked of. Pages show the account name.
    const told = row.on ? row.text.replace(`Waiting for ${row.on}:`, () => `Waiting for ${nameOf(row.on)}:`) : row.text;
    const second = asking ? `${row.ask.team ? `For the team, asked ${nameOf(row.ask.on)}: ` : ""}${row.title}, ${row.untimed ? "time unknown" : past(row.ask.at, day.until)}` : told;
    // The shape says the state on sight. The word is there for a screen reader and in the open row.
    const state = asking ? "" : `<span class="sr">${words[row.state]}: </span>`;
    const behalf = row.user && row.user !== row.actor && !row.actor.startsWith(row.user) ? ` for ${nameOf(row.user)}` : "";
    const said = row.said.map(([at, text]) => `<li><small>${at === null ? "Time unknown" : esc(time(at))}</small><span>${esc(text)}</span></li>`).join("");
    const basis = row.state === "needs" ? "Nothing more happens on this until you answer."
      : row.eta ? "The time left comes from finished tasks on this issue."
      : row.state === "quiet" ? "The bar fades where nothing was heard. Nothing says this is still running."
      : row.state === "working" ? row.untimed ? "Its start time is unknown, so there is no estimate." : "Not enough finished tasks on this issue to say how long." : "";
    return `<li class="ln ${row.state}" data-lane-row="${esc(id)}">
      <div class="r">
        <div class="p"><button type="button" class="nm" id="${esc(name)}" data-lane="${esc(id)}" aria-expanded="${shown}" title="${esc(`${nameOf(row.actor)}${behalf}: ${asking ? "" : words[row.state] + ". "}${second}`)}">
          ${shape(row.state)}<b>${esc(nameOf(row.actor))}</b><small>${state}${esc(second)}</small></button>${track(row, day)}</div>
        <div class="f">${row.ask ? question(row, options) : ahead(row, day, options.to, options.terse)}</div>
      </div>
      <div class="r op" data-op="${esc(id)}"${shown ? "" : " hidden"}>
        <div class="p"><p class="st"><b>${words[row.state]}</b> ${esc(told)}</p>${said ? `<ol>${said}</ol>` : "<p>Nothing was written down for this.</p>"}
          ${row.gaps ? "<p>Some of this work has no known time, so no bar is drawn for it.</p>" : ""}<p class="src">${esc(spoken(row))}</p></div>
        <div class="f">${basis ? `<p>${esc(basis)}</p>` : ""}
          <p class="src">${esc(row.kind === "assistant" ? "Assistant" : "Person")}${esc(behalf)}. Times come from Dailies on this computer. Pull request times are when Dailies was told.</p>
          <a class="bt" id="go-${esc(id)}" ${options.to.issue(row.key)}>Open the issue</a></div>
      </div></li>`;
  }

  function axis(day, now) {
    const span = day.until - day.since;
    const step = [1, 2, 3, 4, 6].find((hours) => span / (hours * HOUR) <= 6) || 6;
    const first = new Date(stamp(day.since).setMinutes(0, 0, 0));
    const labels = [];
    for (let at = first.getTime() / 1000; at < day.until; at += step * HOUR) {
      const x = (at - day.since) / span * 100;
      if (x < 0 || x > 90) continue;
      const hour = stamp(at).getHours();
      const label = hour === 12 ? "12 PM" : !labels.length || hour === 0 ? `${hour % 12 || 12} ${hour < 12 ? "AM" : "PM"}` : String(hour % 12 || 12);
      labels.push(`<text x="${percent(x)}" y="15">${label}</text>`);
    }
    const estimates = [...day.asks, ...day.groups.flatMap((group) => group.lanes)].some((row) => row.state === "working" && row.eta);
    const later = estimates ? [10, 20, 30, 40].map((m) => `<text x="${percent(m / AHEAD * 100)}" y="15" text-anchor="middle">+${m}${m === 10 ? " min" : ""}</text>`).join("") : "";
    return `<div class="r hours"><div class="p"><span></span><svg class="ax" width="100%" height="22" aria-hidden="true">${labels.join("")}</svg></div>
      <div class="f"><svg class="ax" width="100%" height="22" role="img" aria-label="${estimates ? "Minutes ahead, drawn larger than the hours behind" : "Ahead"}">${later}</svg></div>
      <em class="nowtag">${esc(time(now))}</em></div>`;
  }

  const patterns = `<svg class="defs" width="0" height="0" aria-hidden="true"><defs>
    <linearGradient id="split-fade"><stop class="from" offset="0"/><stop class="to" offset="1"/></linearGradient>
    <pattern id="split-wait" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect class="hatch" width="2.5" height="6"/></pattern>
    <pattern id="split-may" width="5" height="6" patternUnits="userSpaceOnUse"><rect class="hatch may-hatch" width="2.2" height="6"/></pattern>
  </defs></svg>`;
  const key = `<div class="key"><div class="p">
    <span><i class="k work"></i>Work</span><span><i class="k now"></i>Going on now</span><span><i class="k gap"></i>Fades where nothing was heard</span>
    <span><i class="k wait"></i>Waiting, not work</span><span><i class="k commit"></i>Commit</span><span><i class="k pull"></i>Pull request, as reported</span>
    </div><div class="f"><span><i class="k sure"></i>At least</span><span><i class="k may"></i>Maybe</span></div></div>`;

  // A lane carries one question and one failure. Any other one stays on the page, with its buttons.
  function others(found, needs, stuck, options) {
    const lanes = [...found.asks, ...found.groups.flatMap((group) => group.lanes)];
    const failing = new Set(found.failing);
    const asked = found.counts.needs > found.asks.length ? [] : needs.filter((row) => !found.asks.some((lane) =>
      lane.key === row.key && lane.ask.task === row.task && lane.ask.at === row.at));
    const failed = stuck.filter((row) => !failing.has(row.key) && !lanes.some((lane) => lane.key === row.key && lane.state === "stuck"));
    const line = (row, state, text, actions) => `<li class="ln ${state}${state === "stuck" ? " loose" : ""}"><div class="r"><div class="p"><div class="nm">${shape(state)}<b>${esc(row.title)}</b></div></div>
      <div class="f">${actions}</div></div></li>`;
    const questions = asked.map((row) => {
      const mine = {key: row.key, project: row.project, title: row.title, actor: row.who[0]?.actor || "", user: row.who[0]?.user || "",
        ask: {task: row.task, name: row.task_name, at: row.at, question: row.question}};
      return line(row, "needs", row.question, question(mine, options));
    }).join("");
    const stuckRows = failed.map((row) => ({key: row.key, at: row.at, html: line(row, "stuck", row.text,
      `<span class="say"><b>Stuck</b> ${esc(row.text)} ${see(row, "see-" + row.key, options.to)}</span>`)}));
    return {questions, stuck: stuckRows};
  }

  const styled = () => getComputedStyle(document.documentElement).getPropertyValue("--split-ready").trim() === "1";
  let retried = false;
  function retry() {
    if (retried) return;
    retried = true;
    const sheet = document.createElement("link");
    Object.assign(sheet, {rel: "stylesheet", href: "/split.css?again",
      onload: () => document.dispatchEvent(new CustomEvent("split:reload"))});
    document.head.append(sheet);
  }
  // What needs you still shows, as plain words and buttons.
  function unstyled(found, options) {
    retry();
    return `<section class="today" aria-label="${esc(options.label || "Today")}"><p role="alert">Part of this page did not load. <button type="button" data-reload>Reload the page</button></p></section>${
      options.led ? "" : lead(options.needs || [], found.counts.needs, {to: options.to, ask: options.ask, open: false, now: found.until})}`;
  }

  const heading = (text) => `<li class="gr pin"><div class="r"><div class="p"><h3>${text}</h3></div><div class="f"></div></div></li>`;
  // One line that says what it holds and opens in place.
  const fold = (id, says, inside) => `<li class="gr rest"><div class="r"><div class="p">
      <button type="button" class="gb" id="more-${id}" data-more="${id}" aria-expanded="${unfolded.has(id)}"><b>${says}</b></button></div><div class="f"></div></div>
      <ul data-more-list="${id}"${unfolded.has(id) ? "" : " hidden"}>${inside}</ul></li>`;
  // A state gets a quarter of the lanes asked for, so 200 more of them bring about 50 more of it.
  const unloaded = (state, count, more) => count > 0 ? `<li class="gr"><div class="r"><div class="p"><button type="button" class="bt line" id="load-${state}" data-lanes="${more.shown + 200}">Load ${
    Math.min(50, count).toLocaleString()} more of ${count.toLocaleString()}</button></div><div class="f"></div></div></li>` : "";
  const FOLDED = {waiting: "Waiting on someone else", working: "Working", quiet: "Quiet"};
  const ORDER = ["needs", "stuck", "waiting", "working", "quiet", "done"];
  const leading = (group) => ORDER[Math.min(...group.lanes.map((row) => ORDER.indexOf(row.state)))];
  const lanesIn = (groups, state) => groups.reduce((sum, group) => sum + group.lanes.filter((row) => row.state === state).length, 0);

  // Stuck first with a few rows open, then one line for each other state.
  function folded(found, loose, draw) {
    const now = found.until;
    const tally = new Map(found.tally.map(([state, count]) => [state, count]));
    const focused = document.activeElement?.closest?.("[data-group-row]")?.dataset.groupRow;
    // An issue somebody is in does not vanish into a closed fold when its state changes.
    for (const group of found.groups) {
      const state = leading(group);
      const inside = group.key === focused || group.lanes.some((row) => open.has(laneId(row)));
      if (inside && state !== "stuck" && filed.get(group.key) !== state) unfolded.add(state);
      filed.set(group.key, state);
    }
    const stuck = found.groups.filter((group) => leading(group) === "stuck");
    const newly = loose.filter((row) => fresh(`stuck:${row.key}`, row.at, now));
    const older = loose.filter((row) => !newly.includes(row));
    const inSight = [];
    for (const group of stuck) {
      // As on the server, any lane of the issue heard from lately keeps it in sight.
      const urgent = group.lanes.some((row) => fresh(`stuck:${group.key}`, row.heard, now));
      // A group somebody is in stays where they left it, unless they opened the fold that holds it.
      const held = group.key === focused && !unfolded.has("stuck");
      if (urgent || held || inSight.length + newly.length < STUCK_ROWS) inSight.push(group);
    }
    const room = Math.max(0, STUCK_ROWS - inSight.length - newly.length);
    const lines = [...newly, ...older.slice(0, room)];
    let rest = older.slice(room);
    let rows = stuck.filter((group) => !inSight.includes(group));
    // A fold that would hold one row shows it instead.
    if (rest.length + rows.length === 1) {
      lines.push(...rest);
      inSight.push(...rows);
      [rest, rows] = [[], []];
    }
    const all = (tally.get("stuck") || 0) + loose.length;
    const behind = (tally.get("stuck") || 0) - lanesIn(inSight, "stuck") + rest.length;
    const top = !all ? "" : heading(`Stuck · ${all.toLocaleString()}`) + lines.map((row) => row.html).join("") + inSight.map(draw).join("")
      + (behind > 0 ? fold("stuck", `${behind.toLocaleString()} more stuck`, rest.map((row) => row.html).join("") + rows.map(draw).join("")
        + unloaded("stuck", behind - rest.length - lanesIn(rows, "stuck"), found.more)) : "");
    return top + Object.entries(FOLDED).map(([state, name]) => {
      const mine = found.groups.filter((group) => leading(group) === state);
      // A lane drawn with a more urgent issue is shown there, so it is not counted or offered again.
      const elsewhere = lanesIn(found.groups.filter((group) => !mine.includes(group)), state);
      const count = (tally.get(state) || 0) - elsewhere;
      return count > 0 ? fold(state, `${name} · ${count.toLocaleString()}`, mine.map(draw).join("")
        + unloaded(state, count - lanesIn(mine, state), found.more)) : "";
    }).join("");
  }

  // Today's lanes. Options: {to, ask, label, extra, projects, filters, fold}.
  function day(found, options) {
    if (!styled()) return unstyled(found, options);
    const {counts, groups, more} = found;
    const led = options.led && !found.who;
    // Up to four that need you are shown. With five or more, three are, and a button shows the rest.
    const asks = led ? [] : found.who !== "needs" && counts.needs > 4 ? found.asks.slice(0, 3) : found.asks;
    const filters = [["", "Everyone", counts.everyone], ...(options.led ? [] : [["needs", "Needs you", counts.needs]]), ["quiet", "Quiet", counts.quiet], ["agents", "Agents", counts.agents]]
      .map(([value, label, count]) => `<button type="button" id="who-${value || "all"}" data-who="${value}" aria-pressed="${found.who === value}">${label} ${count.toLocaleString()}</button>`).join("");
    const bar = `<div class="r filters"><div class="p"><h2>${esc(options.label || "Today")}</h2><span class="flt" role="group" aria-label="Show">${filters}</span></div>
      <div class="f"></div></div>`;
    if (!counts.everyone) return `<section class="today" aria-label="${esc(options.label || "Today")}">${quiet(found, options)}</section>`;
    const waiting = asks.length ? `<li class="gr pin"><div class="r"><div class="p"><h3>${asks.some((row) => row.ask.team) ? "Waiting for you or your team" : "Waiting for you"}</h3></div><div class="f"></div></div></li>
      ${asks.map((row) => lane(row, found, options)).join("")}
      ${counts.needs > asks.length ? `<li class="gr"><div class="r"><div class="p"><button type="button" class="link" id="more-needs" data-who="needs">Show all ${counts.needs} that need you</button></div><div class="f"></div></div></li>` : ""}` : "";
    const draw = (group, how = options) => {
      const closed = shut.has(group.key);
      const working = group.lanes.filter((row) => row.state === "working").length;
      return `<li class="gr" data-group-row="${esc(group.key)}"><div class="r"><div class="p">
          <button type="button" class="gb" id="fold-${esc(group.key)}" data-fold="${esc(group.key)}" aria-expanded="${!closed}">
          <b>${esc(group.title)}</b><small>${group.done} of ${many(group.total, "task")}${options.projects ? esc(" · " + (group.project || "No project")) : ""}</small></button></div>
        <div class="f"><small class="gs">${closed ? many(group.count, "lane") + (working ? `, ${working} working` : "") : ""}</small></div></div>
        <ul data-group-lanes="${esc(group.key)}"${closed ? " hidden" : ""}>${group.lanes.map((row) => lane(row, found, how)).join("")}</ul></li>`;
    };
    // Lanes are ordered most urgent first, so the first one says whether anybody in the group needs a look.
    const calm = !found.who && groups.length > CROWDED ? groups.filter((group) => ["quiet", "done"].includes(group.lanes[0].state)) : [];
    const calmRows = calm.length ? `<li class="gr calm"><div class="r"><div class="p">
        <button type="button" class="gb" id="calm" data-calm aria-expanded="${calmOpen}"><b>${many(calm.length, "quiet or done issue")} folded</b><small>${
        many(calm.reduce((sum, group) => sum + group.count, 0), "lane")}</small></button></div><div class="f"></div></div>
        <ul data-calm-list${calmOpen ? "" : " hidden"}>${calm.map((group) => draw(group)).join("")}</ul></li>` : "";
    const extra = others(found, led ? [] : options.needs || [], options.stuck || [], options);
    const size = () => found.tally.reduce((sum, row) => sum + row[1], 0) + asks.length + extra.stuck.length;
    const calmly = Boolean(options.fold) && !found.who && size() > SMALL;
    let loose = extra.stuck.map((row) => row.html).join("");
    let rows = groups.filter((group) => !calm.includes(group)).map((group) => draw(group)).join("") + calmRows;
    // A page small enough to stay as it is keeps its order: working before waiting.
    if (options.fold && !calmly) {
      const place = (row) => ["needs", "stuck", "working", "waiting", "quiet", "done"].indexOf(row.state);
      const first = (group) => Math.min(...group.lanes.map(place));
      const last = (group) => Math.max(...group.lanes.map((row) => row.heard));
      rows = [...groups].sort((a, b) => first(a) - first(b) || last(b) - last(a) || a.key.localeCompare(b.key))
        .filter((group) => !calm.includes(group))
        .map((group) => draw({...group, lanes: [...group.lanes].sort((a, b) => place(a) - place(b))})).join("") + calmRows;
    }
    if (calmly) {
      rows = folded(found, extra.stuck, (group) => draw(group, {...options, terse: true}));
      loose = "";
      before ??= new Set([...found.groups.filter((group) => group.lanes.some((row) => row.state === "stuck")).map((group) => `stuck:${group.key}`),
        ...extra.stuck.map((row) => `stuck:${row.key}`)]);
    }
    const rest = more.lanes && !calmly ? `<div class="r end"><div class="p"><b>${many(more.issues, "more issue")}</b> <span>${many(more.lanes, "more person or assistant", "more people and assistants")}</span>
      <button type="button" class="bt line" id="more-lanes" data-lanes="${more.shown + 50}">Show 50 more</button></div><div class="f"></div></div>` : "";
    const none = waiting || rows || extra.questions || loose ? "" : `<li class="gr"><div class="r"><div class="p"><p>${found.who ? "Nobody matches this." : "Nobody is working."}</p></div><div class="f"></div></div></li>`;
    return `<section class="today" aria-label="${esc(options.label || "Today")}">${patterns}${bar}${axis(found, found.until)}
      <ul class="lns">${extra.questions}${waiting}${loose}${rows}${none}</ul>${rest}${options.extra || ""}${key}</section>`;
  }
  // Nothing today: say when the last word came, and that new work shows up by itself.
  function quiet(found, options) {
    return `<div class="r hours"><div class="p"><span></span><span></span></div><div class="f"></div><em class="nowtag">${esc(time(found.until))}</em></div>
      <div class="r em"><div class="p"><h2>${found.heard ? `Quiet since ${esc(time(found.heard))}` : "Nothing yet today"}</h2><p>No work has been reported today.</p></div>
      <div class="f"><h2>Nobody is working</h2><p>New work shows up by itself.</p></div></div>${options.extra || ""}`;
  }

  const bones = (widths) => widths.map((w) => `<rect y="${w[0]}" width="${w[1]}" height="13"/>`).join("");
  const skeleton = () => `<div class="r sk" role="status" aria-label="Loading your work"><div class="p"><svg width="100%" height="100">${bones([[0, "70%"], [25, "56%"], [50, "43%"], [75, "57%"]])}</svg></div>
    <div class="f"><svg width="100%" height="100">${bones([[0, "70%"], [25, "52%"], [50, "34%"], [75, "54%"]])}</svg></div></div>`;
  // When the data stops arriving, the line is dashed and the tag says how old the page is.
  function stale(at) {
    document.body.classList.toggle("stale", Boolean(at));
    const tag = document.querySelector(".today .nowtag");
    if (!tag) return;
    tag.textContent = at ? `As of ${time(at)}` : tag.textContent.replace(/^As of /, "");
  }
  function stopped(at, problem) {
    return `<section class="today broke" aria-label="Out of date"><div class="r hours"><div class="p"><span></span><span></span></div><div class="f"></div>
      <em class="nowtag">${esc(time(at))}</em></div><div class="r em"><div class="p"><h2>Stopped at ${esc(time(at))}</h2><p>${esc(problem)} Nothing is lost.</p></div>
      <div class="f"><h2>Can’t see past here</h2><button type="button" class="bt" id="retry">Try again</button></div></div></section>`;
  }

  // A fold or an opened lane changes the page in place, and stays that way through a refresh.
  document.addEventListener("click", ({target}) => {
    const button = target.closest("button");
    if (!button) return;
    if (button.dataset.reload !== undefined) return location.reload();
    if (button.dataset.calm !== undefined) {
      calmOpen = !calmOpen;
      button.setAttribute("aria-expanded", calmOpen);
      button.closest("li").querySelector("[data-calm-list]").hidden = !calmOpen;
      return;
    }
    const {lane: id, fold, who, lanes, more} = button.dataset;
    if (more !== undefined) {
      const shown = !unfolded.delete(more) && Boolean(unfolded.add(more));
      button.setAttribute("aria-expanded", shown);
      button.closest("li").querySelector("[data-more-list]").hidden = !shown;
    } else if (id !== undefined) {
      const shown = !open.delete(id) && Boolean(open.add(id));
      button.setAttribute("aria-expanded", shown);
      button.closest("li").querySelector(".op").hidden = !shown;
    } else if (fold !== undefined) {
      const closed = !shut.delete(fold) && Boolean(shut.add(fold));
      button.setAttribute("aria-expanded", !closed);
      const list = button.closest("li").querySelector("[data-group-lanes]");
      list.hidden = closed;
      const working = list.querySelectorAll(".ln.working").length;
      button.closest(".r").querySelector(".gs").textContent = closed ? many(list.children.length, "lane") + (working ? `, ${working} working` : "") : "";
    } else if (who !== undefined || lanes !== undefined) {
      // This button goes away with the reload, so focus moves to the filter that now says the same.
      if (button.id === "more-needs") document.getElementById("who-needs")?.focus({preventScroll: true});
      if (who !== undefined) Object.assign(view, {who, lanes: 50});
      else view.lanes = Number(lanes);
      document.dispatchEvent(new CustomEvent("split:reload"));
    }
  });
  // What to ask the server for. Every question can be asked for only while nobody is filtered out,
  // and the answer says whether it was.
  function params(into, every = false) {
    if (view.who) into.set("who", view.who);
    else if (every) into.set("who", "every");
    if (view.lanes > 50) into.set("lanes", view.lanes);
    return !view.who;
  }
  const reset = () => {
    calmOpen = false;
    unfolded.clear();
    filed.clear();
    before = null;
    Object.assign(view, {who: "", lanes: 50});
  };

  // Asking for every question shows everyone again, so a filter gives way to it.
  const unfiltered = () => Object.assign(view, {who: ""});
  window.split = {day, lead, skeleton, stale, stopped, params, reset, time, unfiltered};
}
