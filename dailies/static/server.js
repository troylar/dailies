"use strict";
// The shared server's pages. The server decides what each person may see or do. This file only draws it.
{
  const $ = (id) => document.getElementById(id);
  // Build elements from text only, so nobody's words can become markup.
  function h(tag, options, ...children) {
    const element = document.createElement(tag);
    for (const [name, value] of Object.entries(options || {})) {
      if (name.startsWith("on") || ["value", "checked", "selected", "required", "disabled"].includes(name)) element[name] = value;
      else if (value !== null && value !== undefined && value !== false) element.setAttribute(name, value);
    }
    element.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
    return element;
  }
  const to = (options) => "/#" + new URLSearchParams(options);
  const plural = (count, noun) => `${count} ${noun}${count === 1 ? "" : "s"}`;
  const when = (at) => new Date(typeof at === "number" ? at * 1000 : at).toLocaleString([], {dateStyle: "medium", timeStyle: "short"});
  const states = {todo: "Not started", active: "In progress", done: "Done", blocked: "Waiting", passed: "Passed", failed: "Failed", dropped: "Not needed"};
  const word = (status) => states[status] || status.replaceAll("_", " ");

  async function send(path, body) {
    const reply = await fetch(path, body === undefined
      ? {headers: {"X-Dailies": "1"}, cache: "no-store"}
      : {method: "POST", headers: {"Content-Type": "application/json", "X-Dailies": "1"}, body: JSON.stringify(body)});
    const answer = await reply.json();
    if (reply.ok) return answer;
    throw Object.assign(new Error(answer.error), answer);
  }
  async function passkey() {
    const {step, options} = await send("/api/passkey/ask", {});
    const credential = await navigator.credentials.get({publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(options)});
    await send("/api/passkey/use", {step, credential: credential.toJSON()});
  }
  /** Ask the server. An owner's change may need a passkey first, and is then sent once more. */
  async function ask(path, body) {
    try {
      return await send(path, body);
    } catch (error) {
      if (error.signed_out || (error.passkey && body === undefined)) {
        location.replace("/sign-in");
        return new Promise(() => {});
      }
      if (!error.passkey) throw error;
      await passkey();
      return send(path, body);
    }
  }
  const get = (path, options = {}) => ask(path + "?" + new URLSearchParams(options));
  const explain = (error) => error.name === "NotAllowedError" ? "The passkey step was canceled. Nothing was changed."
    : error instanceof TypeError ? "Can’t reach the server. Nothing was confirmed as changed." : error.message;

  const said = () => h("p", {class: "said", role: "status"});
  function button(label, run, box, kind = "small") {
    const element = h("button", {type: "button", class: "button " + kind}, label);
    element.onclick = async () => {
      element.disabled = true;
      box.className = "said";
      box.textContent = "";
      try {
        await run();
      } catch (error) {
        box.className = "said problem";
        box.textContent = explain(error);
      }
      element.disabled = false;
    };
    return element;
  }
  /** A change that cannot be undone asks once more on the same button. */
  function careful(label, question, run, box) {
    let sure = false;
    const element = button(label, async () => {
      if (sure) return run();
      sure = true;
      element.textContent = question;
      setTimeout(() => { sure = false; element.textContent = label; }, 6000);
    }, box);
    return element;
  }
  function form(fields, label, run) {
    const box = said();
    const submit = h("button", {class: "button main"}, label);
    const element = h("form", {}, fields, submit);
    element.onsubmit = async (event) => {
      event.preventDefault();
      submit.disabled = true;
      box.className = "said";
      box.textContent = "";
      try {
        await run(element.elements, box);
      } catch (error) {
        box.className = "said problem";
        box.textContent = explain(error);
      }
      submit.disabled = false;
    };
    return [element, box];
  }
  const field = (label, options) => h("label", {}, label, h("input", {autocomplete: "off", ...options}));
  const pick = (label, name, choices, value) => h("label", {}, label, h("select", {name},
    choices.map(([key, text]) => h("option", {value: key, selected: key === value}, text))));
  const row = (title, text, ...actions) => h("li", {class: "row"},
    h("div", {}, h("h3", {}, title), text ? h("p", {class: "quiet"}, text) : null), h("div", {class: "actions"}, actions));
  const list = (rows, none) => rows.length ? h("ul", {class: "list"}, rows) : h("p", {class: "quiet"}, none);

  async function projects() {
    const [{projects: rows}, me] = await Promise.all([get("/api/projects"), get("/api/session")]);
    return ["Projects",
      list(rows.map(({name, can}) => row(h("a", {href: can.includes("read") ? "/now#" + new URLSearchParams({project: name}) : to({view: "portfolio"})}, name), null,
        can.includes("read") ? [h("a", {href: to({view: "work", project: name})}, "Issues"), h("a", {href: to({view: "portfolio", project: name})}, "Milestones")] : [])),
      me.owner ? "No projects yet." : "You are not on a project yet. Ask a manager to add you."),
      ...(me.owner ? [h("h2", {}, "Add a project"), ...form([field("Name", {name: "name", required: true, maxlength: 100})], "Add project", async ({name}) => {
        await ask("/api/projects", {name: name.value});
        draw();
      })] : [])];
  }
  async function readable() {
    return (await get("/api/projects")).projects.filter(({can}) => can.includes("read"));
  }
  async function issues(route) {
    const rows = await readable();
    if (!rows.length) return ["Issues", h("p", {}, "You are not on a project yet. Ask a manager to add you.")];
    const project = route.get("project") || rows[0].name;
    const query = route.get("query") || "";
    const status = route.get("status") || "";
    const offset = Number(route.get("offset")) || 0;
    const found = await get("/api/issues", {project, query, status, offset});
    const choices = [["", "Any status"], ["open", "Open"], ["in-progress", "In progress"], ["blocked", "Blocked"], ["done", "Done"]];
    if (!choices.some(([name]) => name === status)) choices.push([status, word(status)]);
    const [search, box] = form([
      pick("Project", "project", rows.map(({name}) => [name, name]), project),
      pick("Status", "status", choices, status),
      field("Words in the key or title", {name: "query", type: "search", value: query}),
    ], "Find", async (fields) => go({view: "work", project: fields.project.value, status: fields.status.value, query: fields.query.value}));
    return ["Issues", search, box, h("p", {class: "quiet"}, plural(found.total, "issue")),
      list(found.issues.map((issue) => row(h("a", {href: to({view: "work", project, issue: issue.key})}, issue.title),
        [issue.key, word(issue.status), `${issue.tasks.done} of ${plural(issue.tasks.total, "task")}`].join(" · "))), "Nothing matches."),
      found.next_offset ? h("a", {class: "all", href: to({view: "work", project, status, query, offset: found.next_offset})}, "Show more") : null];
  }
  async function issue(route) {
    const project = route.get("project") || (await readable())[0]?.name || "";
    const key = route.get("issue");
    const [found, rows] = await Promise.all([get("/api/issue", {project, issue: key, offset: Number(route.get("offset")) || 0}), readable()]);
    const change = rows.find(({name}) => name === project)?.can.includes("change");
    const box = said();
    const act = (task, action, label) => button(label, async () => {
      await ask("/api/task", {project, issue: key, task: String(task.id), action});
      draw();
    }, box);
    const note = crypto.randomUUID();
    return [found.title,
      h("p", {class: "quiet"}, [found.key, project, word(found.status), found.next_step ? "Next: " + found.next_step : null].filter(Boolean).join(" · ")),
      found.description ? h("p", {}, found.description) : null,
      h("h2", {}, "Tasks"), box,
      list(found.task_list.map((task) => row(task.name, [`#${task.id}`, word(task.status), task.result].filter(Boolean).join(" · "),
        change && task.status === "todo" ? [act(task, "start", "Start"), act(task, "done", "Done")] : null,
        change && task.status === "active" ? [act(task, "done", "Done"), act(task, "pause", "Pause")] : null)), "No tasks yet."),
      found.next_task_offset ? h("a", {class: "all", href: to({view: "work", project, issue: key, offset: found.next_task_offset})}, "More tasks") : null,
      ...(change ? [h("h2", {}, "Add a note"), ...form([h("label", {}, "Note", h("textarea", {name: "text", required: true, maxlength: 2000}))], "Add note", async ({text}) => {
        await ask("/api/note", {project, issue: key, text: text.value, id: note});
        draw();
      })] : []),
      h("h2", {}, "Recent"), list(found.recent.map((item) => row(item.text || word(item.kind), `${item.by || "Unknown"} · ${when(item.at)}`)), "Nothing yet.")];
  }
  async function plan(route) {
    const project = route.get("project");
    const [{current, draft, history}, rows] = await Promise.all([get("/api/plan", {project}), readable()]);
    const approve = rows.find(({name}) => name === project)?.can.includes("approve");
    const goals = (report) => list(report.milestones.map((goal) => row(goal.name,
      [goal.goal, `${goal.done} of ${plural(goal.total, "task")}`, goal.percent === null ? "needs a review" : goal.percent + "%"].filter(Boolean).join(" · "))), "No milestones.");
    const box = said();
    const names = new Map([...(current?.milestones || []), ...(draft?.milestones || [])].map((goal) => [goal.id, goal.name]));
    const changed = draft && [["Added", draft.changes.created], ["Removed", draft.changes.removed], ["Edited", draft.changes.edited.map(({id}) => id)]]
      .filter(([, ids]) => ids.length).map(([label, ids]) => `${label}: ${ids.map((id) => names.get(id) || id).join(", ")}.`)
      .concat(draft.changes.moves.length ? `${plural(draft.changes.moves.length, "task")} moved.` : []).join(" ");
    return [project + " milestones",
      h("h2", {}, "Approved plan"), current ? goals(current) : h("p", {class: "quiet"}, "No approved plan yet."),
      ...(draft ? [h("h2", {}, `Draft ${draft.draft}`), h("p", {}, changed || "No differences."), goals(draft),
        draft.stale_draft ? h("p", {}, "This draft is out of date. Draft it again before approval.")
          : approve ? h("div", {class: "actions"}, button(`Approve ${draft.draft}`, async () => {
            await ask("/api/plan/approve", {project, draft: draft.draft});
            draw();
          }, box, "main")) : h("p", {class: "quiet"}, "A manager or owner approves it."), box] : []),
      h("h2", {}, "History"), list(history.map((item) => row(item.draft,
        `By ${item.author} · ${when(item.created)}${item.approved ? ` · Approved by ${item.approver}` : ""}`)), "No drafts yet.")];
  }
  async function people() {
    const [{people: rows}, me, {projects: all}] = await Promise.all([get("/api/people"), get("/api/session"), get("/api/projects")]);
    const places = all.filter(({can}) => can.includes("people")).map(({name}) => [name, name]);
    if (!places.length && !me.owner) return ["People", h("p", {}, "Managers and owners see people here.")];
    const box = said();
    const link = h("div");
    const invite = (email) => button("Invite link", async () => {
      const made = await ask("/api/people/invite", {email});
      link.replaceChildren(h("p", {}, `Send this link to ${email} yourself. It works once, for that address only.`), h("code", {class: "secret"}, made.link));
      link.scrollIntoView({block: "nearest"});
    }, box);
    const roles = [["member", "Member"], ["client", "Client"], ...(me.owner ? [["manager", "Manager"]] : [])];
    return ["People", box, link,
      list(rows.map((person) => row(person.name === person.email ? person.email : `${person.name} (${person.email})`,
        person.owner ? "Owner" : person.project ? `${person.role} on ${person.project}` : "No projects",
        person.email === me.email ? null : [invite(person.email),
          person.project ? careful("Take off project", `Take off ${person.project}?`, async () => {
            await ask("/api/people/remove", {email: person.email, project: person.project});
            draw();
          }, box) : null,
          me.owner ? careful("Remove", "Remove everywhere?", async () => {
            await ask("/api/people/remove", {email: person.email, everywhere: true});
            draw();
          }, box) : null])), "Nobody yet."),
      ...(places.length ? [h("h2", {}, "Add someone or change a role"), ...form([
        field("Email", {name: "email", type: "email", required: true}), field("Name", {name: "name", maxlength: 100}),
        pick("Project", "project", places), pick("Role", "role", roles),
      ], "Save", async ({email, name, project, role}) => {
        await ask("/api/people", {email: email.value, name: name.value, project: project.value, role: role.value});
        draw();
      })] : [])];
  }
  async function more() {
    const [me, {keys, now}, rows] = await Promise.all([get("/api/session"), get("/api/keys"), readable()]);
    const box = said();
    const shown = h("div");
    return ["More", h("p", {}, `You are signed in as ${me.email}.`),
      h("div", {class: "actions"}, button("Sign out", async () => {
        await ask("/api/sign-out", {});
        location.replace("/sign-in");
      }, box, ""), me.owner ? h("a", {href: to({view: "activity"})}, "Activity log") : null), box,
      h("h2", {}, "Look"), h("label", {}, "Colors ", h("select", {onchange: ({target}) => {
        try { localStorage.setItem("dailies.appearance", target.value); } catch (_) {
          // The choice still applies until the page closes.
        }
        if (target.value === "system") delete document.documentElement.dataset.theme;
        else document.documentElement.dataset.theme = target.value;
      }}, [["system", "Same as this device"], ["light", "Light"], ["dark", "Dark"]].map(([value, label]) =>
        h("option", {value, selected: value === (document.documentElement.dataset.theme || "system")}, label)))),
      h("h2", {}, "Keys for assistants"),
      list(keys.map((key) => row(key.name, [key.projects.join(", ") || "No projects now", key.read_only ? "read only" : "can change work",
        (key.expires <= now ? "expired " : "until ") + when(key.expires), key.mine ? null : "someone else’s"].filter(Boolean).join(" · "),
        careful("Remove", "Remove this key?", async () => {
          await ask("/api/keys/remove", {id: key.id});
          draw();
        }, box))), "No keys yet."), shown,
      ...(rows.length ? form([field("What is it for?", {name: "name", required: true, maxlength: 100, placeholder: "laptop-claude"}),
        pick("Project", "project", rows.map(({name}) => [name, name])),
        field("Days (empty for the usual length)", {name: "days", type: "number", min: 1, max: 365}),
        h("label", {class: "check"}, h("input", {type: "checkbox", name: "readonly"}), "Can only read"),
      ], "Make a key", async ({name, project, days, readonly}) => {
        const made = await ask("/api/keys", {name: name.value, projects: [project.value], read_only: readonly.checked, ...(days.value ? {days: Number(days.value)} : {})});
        shown.replaceChildren(h("p", {}, "Copy this key now. It is not shown again."), h("code", {class: "secret"}, made.secret));
      }) : []),
      h("h2", {}, "Passkeys"), list(me.passkeys.map((key) => row(key.name, "Added " + when(key.created))), me.owner ? "No passkeys." : "Only owners need a passkey."),
      ...(me.can_add_passkey ? form([field("Name", {name: "name", required: true, maxlength: 100})], "Add a passkey", async ({name}) => {
        const {step, options} = await ask("/api/passkey/offer", {});
        const credential = await navigator.credentials.create({publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options)});
        await ask("/api/passkey/add", {step, name: name.value, credential: credential.toJSON()});
        draw();
      }) : me.owner ? [h("div", {class: "actions"}, button("Confirm to add a passkey", async () => {
        await passkey();
        draw();
      }, box, ""))] : [])];
  }
  async function activity(route) {
    const refused = route.get("refused") === "1";
    const {entries, names, words} = await get("/api/log", {before: route.get("before") || "0", ...(refused ? {refused: "1"} : {})});
    const name = (id) => names[id] || "";
    return ["Activity", h("div", {class: "actions"}, h("a", {href: to({view: "activity"}), "aria-current": refused ? null : "page"}, "Everything"),
      h("a", {href: to({view: "activity", refused: "1"}), "aria-current": refused ? "page" : null}, "Refused only")),
    list(entries.map((entry) => row(`${entry.outcome === "refused" ? "Refused: " : ""}${words[entry.action] || entry.action}`,
      [entry.actor ? name(entry.actor) || "Unknown" : "Not signed in", entry.key ? "key " + (name(entry.key) || entry.key) : null, name(entry.subject), name(entry.project), entry.detail, when(entry.at)].filter(Boolean).join(" · "))),
    refused ? "Nothing was refused." : "Nothing yet."),
    entries.length === 200 ? h("p", {}, h("a", {href: to({view: "activity", ...(refused ? {refused: "1"} : {}), before: entries.at(-1).number})}, "Older")) : null];
  }

  const go = (options) => { location.hash = new URLSearchParams(Object.entries(options).filter(([, value]) => value)); };
  let turn = 0;
  async function draw(focus = false) {
    const mine = ++turn;
    const route = new URLSearchParams(location.hash.slice(1));
    const view = route.get("view");
    if (!view) return location.replace("/now");
    const pages = {portfolio: route.get("project") ? plan : projects, work: route.get("issue") ? issue : issues, people, more, activity};
    for (const link of document.querySelectorAll(".views a")) {
      if (link.hash.slice(1) === "view=" + (view === "activity" ? "more" : view)) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    try {
      const [title, ...content] = await (pages[view] || projects)(route);
      if (mine !== turn) return;
      $("title").textContent = title;
      document.title = "Dailies · " + title;
      $("view").replaceChildren(...content.filter(Boolean));
      $("connection").textContent = "";
    } catch (error) {
      if (mine !== turn) return;
      $("title").textContent = "Can’t show this";
      $("view").replaceChildren(h("p", {}, explain(error)));
    }
    showPage();
    if (focus) $("title").focus({preventScroll: true});
  }
  $("skip").onclick = (event) => { event.preventDefault(); $("title").focus(); };
  window.addEventListener("hashchange", () => { scrollTo(0, 0); draw(true); });
  draw();
}
