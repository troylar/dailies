"use strict";
// The promise pages: what was promised to you, and where one stands. Everything here is drawn from records.
{
  const DAY = 86400000;
  const at = (iso) => new Date(iso);
  const midnight = (date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
  /** Whole days from one calendar day to another, as the reader's clock has them. */
  const daysBetween = (from, until) => Math.round((midnight(until) - midnight(from)) / DAY);
  const day = (value) => {
    const [year, month, date] = value.split("-").map(Number);
    return new Date(year, month - 1, date);
  };
  const format = (date, options) => date.toLocaleDateString("en-US", options);
  const clock = (iso) => at(iso).toLocaleTimeString("en-US", {hour: "numeric", minute: "2-digit"}).replace(/\u202f/g, " ");
  const calendar = (date, now) => format(date, {month: "long", day: "numeric", ...(date.getFullYear() !== now.getFullYear() && {year: "numeric"})});
  /** "today", "yesterday", "Tuesday" or "January 5". */
  function dayWord(iso, now) {
    const ago = daysBetween(at(iso), at(now));
    if (ago === 0) return "today";
    if (ago === 1) return "yesterday";
    return ago > 1 && ago < 7 ? format(at(iso), {weekday: "long"}) : calendar(at(iso), at(now));
  }
  const capital = (words) => words.charAt(0).toUpperCase() + words.slice(1);
  const moment = (iso, now) => (daysBetween(at(iso), at(now)) === 0 ? clock(iso) : capital(dayWord(iso, now)));
  /** "at 2:11 AM", or "yesterday at 2:11 AM" for another day. */
  const atTime = (iso, now) => `${daysBetween(at(iso), at(now)) ? `${dayWord(iso, now)} ` : ""}at ${clock(iso)}`;
  const stamp = (iso, now) => {
    const ago = daysBetween(at(iso), at(now));
    const label = ago === 0 ? "Today" : ago < 7 && ago > 0 ? format(at(iso), {weekday: "short"}) : calendar(at(iso), at(now));
    return `${label} ${clock(iso)}`;
  };
  /** "8:58 AM", or "yesterday at 8:58 AM" for another day. */
  const sinceTime = (iso, now) => atTime(iso, now).replace(/^at /, "");
  const plural = (count, noun) => `${count} ${noun}${count === 1 ? "" : "s"}`;
  const TASK_WORDS = {active: "Working", waiting: "Waiting", failed: "Stuck", suspended: "Paused"};
  const everyTask = (count) => count === 1 ? "the task" : count === 2 ? "both tasks" : `all ${count} tasks`;
  function span(seconds) {
    const minutes = Math.max(0, Math.round(seconds / 60));
    if (minutes < 60) return `${minutes} min`;
    const hours = Math.round(minutes / 60);
    return hours < 48 ? plural(hours, "hour") : plural(Math.round(hours / 24), "day");
  }
  const seconds = (from, until) => (from && until ? Math.max(0, (at(until) - at(from)) / 1000) : 0);
  const joined = (words) => (words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`);

  /** Where an update came from, as words and perhaps a link. A part that was not recorded is left out. */
  function source(part) {
    const from = part?.from;
    if (!from) return null;
    const named = [["tool", ""], ["repo", "repository "], ["worktree", "worktree "], ["branch", "branch "], ["commit", "commit "], ["session", "session "]];
    const words = named.filter(([key]) => from[key]).map(([key, label]) => `${label}${from[key]}`).join(" · ");
    let url = null;
    try {
      url = from.link ? new URL(from.link) : null;
    } catch (_) {
      // Words that are not an address are not a link.
    }
    const link = url && (url.protocol === "https:" || url.protocol === "http:") ? {href: url.href, host: url.host} : null;
    return words || link ? {words, link} : null;
  }

  function view(answer) {
    // The server sends display names where its records hold people.
    const name = (value) => value || "somebody";
    const agent = (who) => {
      if (who.type === "ci") return "CI";
      const person = name(who.for.name);
      return who.type === "agent" ? `${person}’s agent` : person;
    };
    const {promise, now} = answer;
    const {issues} = answer;
    const several = issues.length > 1;
    const by = name(promise.by);
    const history = promise.history || [];
    const made = history.find((row) => row.kind === "promise.made" || row.kind === "promise.proposed");
    const done = !promise.withdrawn && issues.length > 0 && issues.every((issue) => issue.step?.meaning === "done");
    const unplaced = issues.filter((issue) => !issue.step);
    const removed = issues.filter((issue) => issue.step && !issue.step.meaning);
    const known = issues.length > 0 && !unplaced.length && !removed.length;
    const doneLabel = joined([...new Set(issues.map((issue) => issue.step?.label))]);

    let headline = "Not ready yet";
    if (promise.withdrawn) headline = "Withdrawn";
    else if (!known) headline = "We can’t tell yet";
    else if (done) headline = doneLabel;

    const open = !promise.withdrawn && !done;
    const running = open ? issues.flatMap((issue) => issue.running.map((run) => ({...run, issue}))) : [];
    const quiet = running.filter((run) => run.quiet);
    const heard = running.filter((run) => !run.quiet);
    const results = issues.flatMap((issue) => issue.results.map((result) => ({...result, issue})));
    const failed = open ? results.filter((result) => result.result === "failed") : [];
    const doubted = open ? issues.filter((issue) => issue.step_doubt) : [];
    const doneAt = done ? issues.map((issue) => issue.since).filter(Boolean).sort().at(-1) : null;

    // The reader's calendar day. A promise is late only once its due day has ended for them.
    const today = at(now);
    const date = promise.date ? day(promise.date) : null;
    const late = Boolean(date) && !done && !promise.withdrawn && daysBetween(today, date) < 0;
    const margin = date && doneAt ? daysBetween(at(doneAt), date) : null;
    const early = margin === null || margin === 0 ? "" : margin > 0
      ? `, ${margin === 1 ? "a day" : `${margin} days`} early`
      : `, ${margin === -1 ? "a day" : `${-margin} days`} after it was due`;
    function due() {
      if (!date) return "No date was given.";
      const left = daysBetween(today, date);
      if (late) return `It was due ${format(date, {weekday: "long"})}, ${calendar(date, today)}, and is ${plural(-left, "day")} late.`;
      if (left === 0) return "Due today.";
      if (left === 1) return "Due tomorrow.";
      if (left > 1 && left < 7) return `Due ${format(date, {weekday: "long"})}.`;
      return `Due ${calendar(date, today)}.`;
    }
    const since = (issue) => (issue.since ? ` since ${dayWord(issue.since, now)}` : "");
    const title = (issue) => (several ? `${issue.title}: ` : "");

    /** The one or two sentences under the headline. The list leaves out clock times. */
    function tell(short) {
      if (promise.withdrawn) {
        const row = history.findLast((entry) => entry.kind === "promise.withdrawn");
        return row ? `${capital(name(row.by))} withdrew it ${dayWord(row.at, now)}.` : "It was withdrawn.";
      }
      if (done) return `${doneLabel}${doneAt ? ` ${dayWord(doneAt, now)}` : ""}${early}.`;
      const said = [due()];
      if (!promise.confirmed) said.push("Not confirmed yet.");
      if (!issues.length) return [...said, "No issue is linked to it."].join(" ");
      if (unplaced.length) return [...said, `${joined(unplaced.map((issue) => issue.key))} ${unplaced.length > 1 ? "are" : "is"} not on a step.`].join(" ");
      if (removed.length) return [...said, `${joined(removed.map((issue) => issue.key))} is on a step that was removed.`].join(" ");
      const checks = failed.length === 1 ? "One check failed" : `${failed.length} checks failed`;
      const when = !short && failed.length === 1 && failed[0].finished ? ` ${atTime(failed[0].finished, now)}` : "";
      if (quiet.length) {
        const run = quiet[0];
        if (failed.length) said.push(`${checks}${when}.`);
        said.push(`No word since ${sinceTime(run.last_heard, now)} from ${agent(run.who)}.`);
      } else if (failed.length) {
        const run = heard.find((item) => item.issue.results.some((result) => result.result === "failed"));
        said.push(run ? `${checks}${when}, and ${agent(run.who)} is working on it.` : `${checks}${when}.`);
      } else if (doubted.length) {
        const {step_doubt: doubt, step} = doubted[0];
        const count = `${everyTask(doubt.tasks)} ${doubt.tasks === 1 ? "was" : "were"}`;
        const finished = doubt.at ? ` ${atTime(doubt.at, now)}` : "";
        said.push(`The step says ${step.label}, but ${count} finished${finished}. ${capital(by)} needs to check it.`);
      } else if (heard.length) {
        said.push(`${capital(agent(heard[0].who))} is working on it.`);
      } else {
        said.push(`${title(issues[0])}${issues[0].step.label}${since(issues[0])}.`);
      }
      return said.join(" ");
    }

    function strip(issue) {
      const {steps, steps_to_come: ahead} = issue;
      const lengths = steps.map((step, index) => seconds(step.at, steps[index + 1]?.at ?? now));
      // A step that means done has no end, so it takes an ordinary length instead of growing for ever.
      if (steps.at(-1)?.meaning === "done") {
        const before = lengths.slice(0, -1);
        lengths[lengths.length - 1] = before.length ? before.reduce((sum, value) => sum + value, 0) / before.length : 1;
      }
      const past = steps.map((step, index) => {
        const current = index === steps.length - 1;
        let small = step.at ? format(at(step.at), {weekday: "short"}) : "";
        if (step.at && daysBetween(at(step.at), at(now)) > 6) small = format(at(step.at), {month: "short", day: "numeric"});
        if (current && step.at && step.meaning !== "done") {
          const lasted = seconds(step.at, now);
          small = lasted < DAY / 1000 ? `For ${span(lasted)}` : `Since ${dayWord(step.at, now)}`;
        }
        const wrong = current && issue.results.some((result) => result.result === "failed") && !done;
        return {label: step.label, small, current, wrong, seconds: lengths[index] || 1};
      });
      const next = ahead.map((step, index) => ({
        label: step.label,
        small: index === ahead.length - 1 && date ? `Due ${daysBetween(today, date) < 7 && date >= today ? format(date, {weekday: "long"}) : calendar(date, today)}` : "",
      }));
      return {name: several ? issue.title : "", past, next};
    }

    const line = (issue, small) => [several ? issue.title : "", small].filter(Boolean).join(" · ");
    const detail = (when, strong, small = "", part = null, quote = "") => ({time: when ? stamp(when, now) : "", strong, small, quote, source: source(part)});
    const first = [];
    // A view-only person is sent no run ID, so a row is known by what the run is.
    const runKey = (run) => [run.issue.key, run.started, run.what].join(" ").replace(/\s+/g, "_");
    for (const run of quiet) {
      first.push({
        key: `quiet-${runKey(run)}`, icon: "quiet", line: `No word from ${agent(run.who)} since ${sinceTime(run.last_heard, now)}`, about: line(run.issue),
        when: `${span(seconds(run.last_heard, now))} ago`,
        details: [detail(run.started, `Started ${run.what}`, agent(run.who), run), detail(run.last_heard, "Last heard", "", run)],
      });
    }
    if (failed.length) {
      const newest = failed.map((result) => result.finished).filter(Boolean).sort().at(-1);
      first.push({
        key: "failed", icon: "failed", line: failed.length === 1 ? "One automatic check failed" : `${failed.length} automatic checks failed`,
        about: line(failed[0].issue), when: newest ? moment(newest, now) : "",
        details: failed.map((result) => detail(result.finished, `${result.name} failed`,
          [line(result.issue, result.sentence === `${result.name} failed` ? "" : result.sentence), result.corrected_by.length ? "Corrected later" : ""].filter(Boolean).join(" · "), result)),
      });
    }
    for (const issue of doubted) {
      const doubt = issue.step_doubt;
      first.push({
        key: `doubt-${issue.key}`, icon: "alert", line: "The step may be out of date", about: line(issue),
        when: doubt.at ? `Since ${daysBetween(at(doubt.at), at(now)) ? dayWord(doubt.at, now) : clock(doubt.at)}` : "",
        details: [
          detail(issue.since, `Moved to ${issue.step.label}`, "Nobody has changed it since.", issue),
          detail(doubt.at, `${capital(everyTask(doubt.tasks))} ${doubt.tasks === 1 ? "was" : "were"} finished`, "Dailies shows both and doesn’t change the step itself"),
        ],
      });
    }
    const working = heard.map((run) => ({
      key: `working-${runKey(run)}`, icon: "working", line: `${capital(agent(run.who))} is working on it`, about: line(run.issue),
      when: `Heard ${span(seconds(run.last_heard, now))} ago`,
      details: [detail(run.started, `Started ${run.what}`, agent(run.who), run)],
    }));
    const rest = [];
    for (const issue of issues) {
      const {finished} = issue;
      if (finished) {
        rest.push({
          key: `finished-${issue.key}`, at: finished.at, icon: "done", line: `${capital(agent(finished.by))} says the code is finished`,
          about: line(issue), when: finished.at ? moment(finished.at, now) : "",
          details: [detail(finished.at, `Finished ${everyTask(finished.tasks)}`, "", finished)],
        });
      }
      const passed = issue.results.filter((result) => result.result !== "failed");
      if (passed.length) {
        const newest = passed.map((result) => result.finished).filter(Boolean).sort().at(-1);
        const all = passed.every((result) => result.result === "passed") && passed.length === issue.results.length;
        rest.push({
          key: `passed-${issue.key}`, at: newest, icon: "done", line: all ? "Every automatic check passed" : passed.every((result) => result.result === "passed") ? "The other automatic checks passed" : "Other automatic checks", about: line(issue),
          when: newest ? moment(newest, now) : "",
          details: passed.map((result) => detail(result.finished,
            result.result === "passed" ? `${result.name} passed` : `${result.name} never reported back`,
            [result.kind === "test.finished" ? "Measured" : "Reported", result.sentence === `${result.name} ${result.result}` ? "" : result.sentence, result.corrected_by.length ? "Corrected later" : ""].filter(Boolean).join(" · "), result)),
        });
      }
      if (issue.step) {
        rest.push({
          key: `step-${issue.key}`, at: issue.since, icon: "step", line: `The step is ${issue.step.label}`, about: line(issue),
          when: issue.since ? moment(issue.since, now) : "",
          details: issue.steps.map((step) => detail(step.at, step.label, "", step)),
        });
      }
    }
    rest.sort((a, b) => (b.at || "").localeCompare(a.at || ""));
    const verbs = {"promise.made": "promised it", "promise.proposed": "proposed it", "promise.confirmed": "confirmed the promise",
      "promise.changed": "changed the promise", "promise.withdrawn": "withdrew the promise"};
    const promised = {
      key: "promise", icon: "promise", about: "",
      line: `${capital(by)} ${promise.confirmed ? "promised it" : "is said to have promised it"}${date ? ` for ${daysBetween(today, date) < 7 && date >= today ? format(date, {weekday: "long"}) : calendar(date, today)}` : ""}`,
      when: made ? moment(made.at, now) : "",
      details: history.map((row) => detail(row.at, `${capital(name(row.by))} ${verbs[row.kind] || "added to it"}`,
        [row.date ? `Due ${calendar(day(row.date), today)}` : "", row.corrected_by.length ? "Corrected later" : ""].filter(Boolean).join(" · "), row, row.what || "")),
    };
    if (promise.meeting) promised.details.push(detail(null, "From a meeting", promise.meeting));

    const left = [];
    if (open) {
      for (const issue of issues) {
        const broken = issue.results.filter((result) => result.result === "failed");
        const run = running.find((item) => item.issue.key === issue.key);
        if (broken.length) {
          // A run that is open does not say who took this on, so nobody is named.
          const note = run ? "" : "Nobody is on it";
          left.push({title: broken.length === 1 ? "Fix the failed check" : `Fix ${broken.length} failed checks`, note: line(issue, note)});
        }
        if (issue.step_doubt) left.push({title: "Check the step", note: line(issue, by)});
        for (const task of issue.tasks_left) {
          left.push({title: task.name, note: line(issue, TASK_WORDS[task.status] || "Not started")});
        }
        const more = issue.tasks_left_total - issue.tasks_left.length;
        if (more > 0) left.push({title: `${plural(more, "more task")}`, note: line(issue)});
        if (!issue.step) left.push({title: "Put it on a step", note: line(issue, issue.key)});
        for (const [index, step] of issue.steps_to_come.entries()) {
          const last = index === issue.steps_to_come.length - 1;
          left.push({title: step.label, note: line(issue, last && date ? capital(due().replace(/\.$/, "").replace(/^It was d/, "D")) : "Not started")});
        }
      }
    }

    const madeBy = made ? `${capital(by)} ${promise.confirmed ? "promised" : "proposed"} it ${daysBetween(at(made.at), at(now)) > 1 ? "on " : ""}${dayWord(made.at, now)}` : `${capital(by)} promised it`;
    const [leading] = issues;
    let sub = due().replace(/\.$/, "");
    if (done) sub = `${capital(doneAt ? dayWord(doneAt, now) : "")}${early}`;
    else if (promise.withdrawn) sub = tell(true).replace(/\.$/, "");
    else if (leading?.step) sub = `${due()} ${leading.step.label}${since(leading)}`;

    return {
      id: promise.promise, title: promise.what, by, headline, done, withdrawn: promise.withdrawn,
      quiet: quiet.length > 0, sentence: tell(false), short: tell(true),
      strips: issues.map(strip).filter((item) => item.past.length || item.next.length),
      how: [...first, ...working, ...rest, promised],
      left,
      nothing: done ? `Nothing. It’s ${doneLabel.toLowerCase()}.` : promise.withdrawn ? "Nothing. It was withdrawn." : "Nothing is listed.",
      row: {by: madeBy, sub},
    };
  }

  /** Put labels as near their bars as they go without touching, on as many rows as that takes. */
  function place(items, width, gap = 8) {
    const rows = [];
    return items.map(({x, w}) => {
      const left = Math.max(0, Math.min(x, width - w));
      let row = rows.findIndex((end) => left >= end + gap);
      if (row < 0) row = rows.push(0) - 1;
      rows[row] = left + w;
      return {x: left, row, end: left < x};
    });
  }

  /** When to ask again, and when what is shown is too old to pass for current. Times are in ms. */
  const pace = (now, seen, tried) => ({ask: now - tried >= 30000, stale: seen > 0 && now - seen > 45000});

  window.promisePages = {view, source, place, pace};

  // Everything below draws, and only on the page itself.
  const main = globalThis.document?.getElementById?.("promises");
  if (main) {
    const $ = (id) => document.getElementById(id);
    // Build elements from text only, so nobody's words can become markup.
    function h(tag, options, ...children) {
      const element = document.createElement(tag);
      for (const [key, value] of Object.entries(options || {})) {
        if (key.startsWith("on")) element[key] = value;
        else if (value !== null && value !== undefined && value !== false) element.setAttribute(key, value);
      }
      element.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false && child !== ""));
      return element;
    }
    const icons = {
      done: ["M4 11.6l4.6 4.6L18 6.4"], failed: ["M5 5l12 12M17 5L5 17"], promise: ["M5 19V4h11l-2.4 4L16 12H5"],
      working: ["M11 3.4a7.6 7.6 0 1 0 0 15.2a7.6 7.6 0 1 0 0-15.2", "M11 3.4a7.6 7.6 0 0 1 0 15.2z"],
      step: ["M3 11h11M10 6l5 5-5 5M19 5v12"], quiet: ["M11 3.4a7.6 7.6 0 1 0 0 15.2a7.6 7.6 0 1 0 0-15.2"],
      alert: ["M11 3.5L19.5 18.5h-17zM11 9v4.2M11 16v.1"], more: ["M6 3l5 5-5 5"],
    };
    function icon(kind, box = 22) {
      const drawing = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      drawing.setAttribute("viewBox", `0 0 ${box} ${box}`);
      drawing.setAttribute("aria-hidden", "true");
      drawing.setAttribute("class", `icon ${kind}`);
      for (const d of icons[kind]) {
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", d);
        drawing.append(path);
      }
      return drawing;
    }
    const address = (id) => `/promises/${encodeURIComponent(id)}`;

    function list(found) {
      const page = Number(new URLSearchParams(location.search).get("page")) || 0;
      const shown = found.promises.map(view);
      const lead = page ? null : shown.find((item) => !item.done && !item.withdrawn);
      const rows = shown.filter((item) => item !== lead).sort((a, b) => Number(a.done) - Number(b.done));
      document.title = "Dailies · Promised to you";
      return [
        h("div", {class: "two"}, h("h1", {}, "Promised to you")),
        !shown.length && h("p", {class: "plain"}, page ? "No more promises." : "Nothing has been promised to you yet."),
        lead && h("a", {class: `slab go${lead.quiet ? " off" : ""}`, href: address(lead.id), "data-key": lead.id, "data-focus": lead.id},
          h("span", {}, h("span", {class: "k"}, lead.title), h("strong", {}, lead.headline)),
          h("span", {class: "p"}, lead.short)),
        rows.length > 0 && h("ul", {class: "rows", "aria-label": lead ? "Other promises" : "Promises"}, rows.map((item) => h("li", {"data-key": item.id},
          h("a", {href: address(item.id), "data-focus": item.id},
            h("span", {class: "a"}, h("strong", {}, item.title), h("span", {class: "m"}, item.row.by)),
            h("span", {class: "b"}, h("b", {}, item.headline), h("span", {class: "m"}, item.row.sub)))))),
        (page > 0 || found.next !== null) && h("p", {class: "paging"},
          page > 0 && h("a", {href: page > 1 ? `/promises?page=${page - 1}` : "/promises", "data-focus": "earlier"}, "Earlier in the list"),
          found.next !== null && h("a", {href: `/promises?page=${found.next}`, "data-focus": "more"}, "More promises")),
      ];
    }

    const bar = (step, ahead) => h("li", {"aria-current": step.current ? "step" : null},
      h("i", {class: ahead ? "ahead" : step.current ? "cur" : null, "aria-hidden": "true"}, step.wrong && icon("failed")),
      h("span", {}, h("b", {}, step.label), step.small && h("small", {}, step.small)));
    function strip(item) {
      const past = h("ol", {class: "past", "aria-label": "Steps so far"}, item.past.map((step) => bar(step, false)));
      // Lengths are set through the style object, which the content security policy allows.
      item.past.forEach((step, index) => { past.children[index].style.flexGrow = step.seconds; });
      const next = item.next.length > 0 && h("ol", {class: "next", "aria-label": "Steps to come"}, item.next.map((step) => bar(step, true)));
      return [item.name && h("h2", {class: "name"}, item.name), h("div", {class: "strip"}, past, next)];
    }
    function labels() {
      for (const row of main.querySelectorAll(".strip ol")) {
        const items = [...row.children];
        row.classList.remove("tall");
        row.style.height = "";
        for (const item of items) {
          item.lastChild.style.left = item.lastChild.style.top = item.lastChild.style.width = "";
          item.firstChild.style.width = "";
        }
        if (!items.length) continue;
        const width = row.clientWidth;
        // A step to come has room of its own, so its label wraps inside it.
        for (const item of items) {
          item.lastChild.style.width = row.classList.contains("next") && item.offsetWidth >= 80 ? `${item.offsetWidth - 6}px` : "";
        }
        const boxes = items.map((item) => ({x: item.offsetLeft, w: item.lastChild.offsetWidth}));
        // On a computer the yellow line is at the right of what has happened. Labels stop 10px short of it.
        const clear = row.classList.contains("past") && !window.matchMedia("(max-width: 820px)").matches ? 10 : 0;
        const places = place(boxes, width - clear);
        const height = Math.max(...items.map((item) => item.lastChild.offsetHeight));
        const count = Math.max(...places.map((spot) => spot.row)) + 1;
        if (count > 3) {
          // Too many to sit under their bars: one line each, with the length as the bar's width.
          const longest = Math.max(...items.map((item) => Number(item.style.flexGrow) || 1));
          row.classList.add("tall");
          for (const item of items) item.firstChild.style.width = `${Math.max(2, (Number(item.style.flexGrow) || 1) / longest * 100)}%`;
          continue;
        }
        items.forEach((item, index) => {
          const label = item.lastChild;
          label.style.left = `${places[index].x - boxes[index].x}px`;
          label.style.top = `${36 + places[index].row * (height + 6)}px`;
          label.classList.toggle("end", places[index].end);
        });
        row.style.height = `${36 + count * (height + 6)}px`;
      }
    }

    function reason(item) {
      const id = `how-${item.key}`;
      const details = h("ol", {class: "h", id, hidden: ""}, item.details.map((row) => h("li", {},
        h("span", {class: "t"}, row.time),
        h("span", {},
          row.quote && h("q", {}, row.quote),
          h("b", {}, row.strong),
          row.small && h("small", {}, row.small),
          row.source && h("span", {class: "from"}, row.source.words,
            row.source.link && h("a", {href: row.source.link.href, rel: "noopener noreferrer", "data-focus": `${id} ${row.source.link.href}`}, `Open on ${row.source.link.host}`))))));
      // A refresh keeps these elements, so the handler finds its list by name.
      const button = h("button", {type: "button", "aria-expanded": "false", "aria-controls": id, "data-focus": id, onclick: () => {
        const list = $(id);
        list.hidden = !list.hidden;
        button.setAttribute("aria-expanded", String(!list.hidden));
      }},
        icon(item.icon),
        h("span", {class: "line"}, h("strong", {}, item.line), item.about && h("span", {class: "about"}, item.about)),
        h("span", {class: "w"}, item.when),
        icon("more", 16));
      return h("li", {class: "l", "data-key": item.key}, button, details);
    }

    function one(found) {
      const item = view(found);
      const copy = async () => {
        const words = `Can you tell me where this stands? ${location.origin}${address(item.id)}`;
        try {
          await navigator.clipboard.writeText(words);
          $("said").textContent = `Copied, with a link to this page: “${words}”`;
        } catch (_) {
          $("said").textContent = `Your browser did not copy it. Copy this: ${words}`;
        }
      };
      document.title = `Dailies · ${item.title}`;
      return [
        h("div", {class: "two"}, h("div", {}, back(), h("h1", {class: "t"}, item.title))),
        h("div", {class: `slab${item.quiet ? " off" : ""}`}, h("p", {class: "head"}, item.headline), h("p", {class: "p"}, item.sentence)),
        item.strips.map(strip),
        h("div", {class: "two cols"},
          h("section", {class: "how", "aria-labelledby": "how-title"}, h("h2", {id: "how-title"}, "How we know"), h("ul", {}, item.how.map(reason))),
          h("section", {class: "left", "aria-labelledby": "left-title"}, h("h2", {id: "left-title"}, "What’s left"),
            item.left.length
              ? h("ul", {}, item.left.map((row) => h("li", {}, h("b", {}, row.title), row.note && h("span", {class: "m"}, row.note))))
              : h("p", {class: "plain"}, item.nothing),
            h("button", {type: "button", class: "copy", "data-focus": "copy", onclick: copy}, `Copy a question for ${item.by}`),
            h("p", {class: "m", id: "said", role: "status"}))),
      ];
    }

    const back = () => h("a", {class: "back", href: "/promises", "data-focus": "back"}, "Everything promised to you");
    const sorry = (words) => [h("p", {class: "plain"}, words), h("p", {}, back())];

    // Change what is on the page into what is new, keeping every element that can be kept. Open rows,
    // focus and the copied message stay with their elements.
    const kept = new Set(["style", "hidden", "aria-expanded"]);
    const same = (old, fresh) => old.nodeName === fresh.nodeName && old.dataset?.key === fresh.dataset?.key;
    function morph(old, fresh) {
      if (old.nodeType === Node.TEXT_NODE) {
        if (old.data !== fresh.data) old.data = fresh.data;
        return;
      }
      for (const {name} of [...old.attributes]) if (!kept.has(name) && !fresh.hasAttribute(name)) old.removeAttribute(name);
      for (const {name, value} of fresh.attributes) if (!kept.has(name) && old.getAttribute(name) !== value) old.setAttribute(name, value);
      if (fresh.style?.flexGrow) old.style.flexGrow = fresh.style.flexGrow;
      // The copied message is the page's own and no answer holds it.
      if (old.id !== "said") fill(old, [...fresh.childNodes]);
    }
    function fill(parent, children) {
      children.forEach((fresh, index) => {
        const here = parent.childNodes[index];
        const old = [...parent.childNodes].slice(index).find((node) => same(node, fresh));
        if (!old) return parent.insertBefore(fresh, here ?? null);
        if (old !== here) parent.insertBefore(old, here);
        morph(old, fresh);
      });
      while (parent.childNodes.length > children.length) parent.lastChild.remove();
    }
    function show(content) {
      const focused = main.contains(document.activeElement) ? document.activeElement.dataset.focus : null;
      const [x, y] = [window.scrollX, window.scrollY];
      fill(main, content.flat(Infinity).filter(Boolean));
      labels();
      // Moving an element takes its focus away, so give it back.
      if (focused) main.querySelector(`[data-focus="${CSS.escape(focused)}"]`)?.focus({preventScroll: true});
      window.scrollTo(x, y);
    }

    let seen = 0, tried = 0, asking = false, read = "", told = null;
    /** Say that the page is old, and look it. */
    function old(yes) {
      const words = yes ? `Not updated since ${sinceTime(read, new Date().toISOString())}` : "";
      document.body.classList.toggle("stale", yes);
      if ($("stale").textContent !== words) $("stale").textContent = words;
    }
    /** Tell a screen reader about a new headline or sentence, and about nothing else. */
    function tell() {
      const words = [".slab .k", ".slab strong, .slab .head", ".slab .p"].map((part) => main.querySelector(part)?.textContent).filter(Boolean).join(". ");
      if (told !== null && words !== told) $("news").textContent = words;
      told = words;
    }

    async function ask() {
      if (asking) return;
      asking = true;
      tried = Date.now();
      const [, root, id] = location.pathname.match(/^\/promises(\/([\w-]+))?\/?$/) || [];
      const page = new URLSearchParams(location.search).get("page");
      const path = id ? `/api/promise?${new URLSearchParams({promise: id})}` : `/api/promises${page ? `?${new URLSearchParams({page})}` : ""}`;
      try {
        if (location.pathname !== "/promises" && !root) return show(sorry("There is no page at this address."));
        const reply = await fetch(path, {headers: {"X-Dailies": "1"}, cache: "no-store", signal: AbortSignal.timeout(10000)});
        const found = await reply.json();
        if (found.signed_out) return location.replace("/sign-in");
        // Not there, or not this person's: what was shown goes. Anything else may pass, so it stays, marked old.
        if ([400, 403, 404].includes(reply.status)) {
          read = "";
          old(false);
          return show(sorry(id ? "There is no promise here that you can see." : "There is no page at this address."));
        }
        if (!reply.ok) throw new Error(found.error);
        $("who").textContent = found.viewer;
        $("views").hidden = !found.team;
        $("out").hidden = found.team; // A view-only reader has no other page to sign out from.
        show(id ? one(found) : list(found));
        read = id ? found.now : found.promises[0]?.now ?? new Date().toISOString();
        seen = Date.now();
        old(false);
        tell();
      } catch (_) {
        if (read) old(true);
        else show(sorry("The server did not answer. This page will try again."));
      } finally {
        asking = false;
        window.showPage?.();
      }
    }
    function tick() {
      if (document.hidden) return;
      const now = pace(Date.now(), seen, tried);
      if (now.stale && read) old(true);
      if (now.ask) ask();
    }
    /** Somebody is looking again: what is old says so at once, and is asked for again. */
    function looking() {
      if (document.hidden) return;
      if (read && pace(Date.now(), seen, tried).stale) old(true);
      ask();
    }
    $("out").addEventListener("click", async () => {
      const headers = {"X-Dailies": "1", "Content-Type": "application/json"};
      const reply = await fetch("/api/sign-out", {method: "POST", headers, body: "{}"}).catch(() => null);
      if (reply?.ok) return location.replace("/sign-in");
      $("news").textContent = "Sign out did not work. Try again.";
      $("out").textContent = "Sign out did not work. Try again";
    });
    document.addEventListener("visibilitychange", looking);
    window.addEventListener("pageshow", (event) => event.persisted && looking());
    window.addEventListener("resize", labels);
    window.setInterval(tick, 1000);
    ask();
  }
}
