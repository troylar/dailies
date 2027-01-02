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
  // The same words and shapes as every other page.
  const states = {todo: "Not started", active: "Working", "in progress": "Working", done: "Done", blocked: "Waiting", waiting: "Waiting",
    stale: "Quiet", paused: "Paused", planning: "Planning", ready: "Ready", delivered: "Delivered", "workflow pending": "Workflow pending",
    "delivery pending": "Delivery pending", "tasks done": "Tasks done", passed: "Passed", failed: "Failed", dropped: "Not needed"};
  const word = (status) => states[status] || status.replaceAll("_", " ");
  const shapes = {
    Working: "M10 2a8 8 0 1 0 0 16a8 8 0 1 0 0-16M10 2v16M13 3v14M16 6v8",
    Waiting: "M10 2a8 8 0 1 0 0 16a8 8 0 1 0 0-16M10 5v5h4",
    Stuck: "M10 1.5 19 18H1zM10 7v5M10 14v1.8",
    Done: "M10 2a8 8 0 1 0 0 16a8 8 0 1 0 0-16M6 10.3l2.9 2.9 5.4-6",
    "Not started": "M10 2a8 8 0 1 0 0 16a8 8 0 1 0 0-16",
    Quiet: "M10 2a8 8 0 1 0 0 16a8 8 0 1 0 0-16",
  };
  function state(status) {
    const label = word(status);
    const drawing = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    drawing.setAttribute("viewBox", "0 0 20 20");
    drawing.setAttribute("aria-hidden", "true");
    drawing.setAttribute("class", "shape" + (label === "Quiet" ? " quiet-shape" : ""));
    path.setAttribute("d", shapes[label] || "");
    drawing.append(path);
    // A word with no shape of its own is better alone than beside another word's shape.
    return h("span", {class: "status-word"}, shapes[label] ? drawing : null, label);
  }
  /** A person by the name in their account, with the address on hover. */
  const person = (value) => h("span", {title: nameOf(value) === value ? null : value}, nameOf(value));
  const happened = {start: "Started a task", done: "Finished a task", pause: "Paused", wait: "Asked a question", reopen: "Reopened"};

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
  /** A change that cannot be undone asks first, in the dialog that Answer uses. */
  function careful(label, title, action, run, box, detail) {
    const element = button(label, run, box);
    const go = element.onclick;
    element.onclick = async () => { if (await confirmFirst(title, action, detail)) await go(); };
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
  /** Text is a line, or parts of one that are joined by dots. */
  const dotted = (parts) => parts.filter(Boolean).flatMap((part, index) => index ? [" · ", part] : [part]);
  const row = (title, text, ...actions) => h("li", {class: "row"},
    h("div", {}, h("h3", {}, title), text?.length ? h("p", {class: "quiet"}, text) : null), h("div", {class: "actions"}, actions));
  const list = (rows, none) => rows.length ? h("ul", {class: "list"}, rows) : h("p", {class: "quiet"}, none);

  async function projects() {
    const [{projects: rows, client}, me] = await Promise.all([get("/api/projects"), get("/api/session")]);
    if (client && !rows.length) return showClient(new URLSearchParams());
    return ["Projects",
      list(rows.map(({name, can}) => row(h("a", {href: can.includes("read") ? "/project#" + new URLSearchParams({project: name}) : to({view: "portfolio"})}, name), null,
        can.includes("read") ? [h("a", {href: to({view: "work", project: name})}, "Issues"), h("a", {href: to({view: "portfolio", project: name})}, "Milestones"), can.includes("client-view") ? h("a", {href: to({view: "client", project: name})}, "Client view") : null] : [])),
      me.owner ? "No projects yet." : "You are not on a project yet. Ask a manager to add you."),
      client ? h("p", {}, h("a", {href: to({view: "client"})}, "What is shared with you as a client")) : null,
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
    if (!rows.length) {
      const {owner} = await get("/api/session");
      return ["Issues", owner ? h("p", {}, "You have no projects yet. ", h("a", {href: to({view: "portfolio"})}, "Add your first project"), ".")
        : h("p", {}, "You are not on a project yet. Ask a manager to add you.")];
    }
    const project = route.get("project") || rows[0].name;
    const query = route.get("query") || "";
    const status = route.get("status") || "";
    const offset = Number(route.get("offset")) || 0;
    const found = await get("/api/issues", {project, query, status, offset});
    const choices = [["", "Any status"], ["open", "Open"], ["in-progress", "Working"], ["blocked", "Waiting"], ["done", "Done"]];
    if (!choices.some(([name]) => name === status)) choices.push([status, word(status)]);
    const [search, box] = form([
      pick("Project", "project", rows.map(({name}) => [name, name]), project),
      pick("Status", "status", choices, status),
      field("Words in the key or title", {name: "query", type: "search", value: query}),
    ], "Find", async (fields) => go({view: "work", project: fields.project.value, status: fields.status.value, query: fields.query.value}));
    return ["Issues", search, box, h("p", {class: "quiet"}, plural(found.total, "issue")),
      list(found.issues.map((issue) => row(h("a", {href: to({view: "work", project, issue: issue.key})}, issue.title),
        dotted([issue.key, state(issue.status), `${issue.tasks.done} of ${plural(issue.tasks.total, "task")}`]))), "Nothing matches."),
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
    setNames(found.names);
    const asked = new Set(found.asks.map(({task}) => task));
    // The same button, words and rules as on Now. The oldest question leads the page.
    const answer = (question) => h("button", {type: "button", class: "answer", id: `answer-issue-${question.task}`,
      "aria-label": `${answerWord(question.question)}: ${question.question}`, "data-ask": JSON.stringify({...question, key: found.key, project, viewer: found.viewer, can: true})}, answerWord(question.question));
    const mine = found.asks.filter(({other}) => !other);
    // A manager can answer these too. They wait for somebody else, so they stay out of Needs you.
    const theirs = found.asks.filter(({other}) => other);
    const needs = mine.length ? h("section", {class: "needs-card", "aria-label": "Needs you"}, mine.map((question) => h("div", {},
      h("div", {}, h("h2", {}, question.question),
        h("p", {}, [`${nameOf(question.actor || question.user)} ${/[?？]\s*$/.test(question.question) ? "asks" : "says"}`, `#${question.task} ${question.name}`].join(", on "))),
      answer(question)))) : null;
    return [found.title,
      h("p", {class: "quiet"}, dotted([found.key, project, state(found.status), !needs && found.next_step ? "Next: " + found.next_step : null])),
      needs,
      ...(theirs.length ? [h("h2", {}, "Asked of someone else"), list(theirs.map((question) => row(question.question,
        dotted([h("span", {}, "Asked of ", person(question.on)), `#${question.task} ${question.name}`]), answer(question))))] : []),
      found.description ? h("p", {}, found.description) : null,
      h("h2", {}, "Tasks"), box,
      list(found.task_list.map((task) => row(task.name, dotted([`#${task.id}`, state(task.status), asked.has(task.id) ? null : task.result]),
        change && task.status === "todo" ? [act(task, "start", "Start"), act(task, "done", "Done")] : null,
        change && task.status === "active" ? [act(task, "done", "Done"), act(task, "pause", "Pause")] : null)), "No tasks yet."),
      found.next_task_offset ? h("a", {class: "all", href: to({view: "work", project, issue: key, offset: found.next_task_offset})}, "More tasks") : null,
      ...(change ? [h("h2", {}, "Add a note"), ...form([h("label", {}, "Note", h("textarea", {name: "text", required: true, maxlength: 2000}))], "Add note", async ({text}) => {
        await ask("/api/note", {project, issue: key, text: text.value, id: note});
        draw();
      })] : []),
      h("h2", {}, "Recent"), list(found.recent.map((item) => row(item.text || happened[item.kind] || word(item.kind), dotted([
        item.user && item.user !== item.by ? h("span", {}, person(item.by), " for ", person(item.user)) : item.by ? person(item.by) : "Unknown",
        item.time_unknown ? "Time unknown" : when(item.happened_at || item.at)]))), "Nothing yet.")];
  }
  async function plan(route) {
    const project = route.get("project");
    const [{current, draft, history, names: known}, rows] = await Promise.all([get("/api/plan", {project}), readable()]);
    setNames(known);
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
        dotted([h("span", {}, "By ", person(item.author)), when(item.created),
          item.approved ? h("span", {}, "Approved by ", person(item.approver)) : null]))), "No drafts yet.")];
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
    const roleNames = {member: "Member", client: "Client", manager: "Manager", viewer: "View only"};
    const roles = [["member", "Member"], ["client", "Client"], ["viewer", "View only"], ...(me.owner ? [["manager", "Manager"]] : [])];
    return ["People", box, link,
      list(rows.map((person) => row(person.name, dotted([person.name === person.email ? null : person.email,
        person.owner ? "Owner" : person.project ? `${roleNames[person.role] || person.role} on ${person.project}` : "No projects"]),
        person.email === me.email ? null : [invite(person.email),
          person.project ? careful(`Remove from ${person.project}`, `Remove ${person.name} from ${person.project}?`, `Remove ${person.name}`, async () => {
            await ask("/api/people/remove", {email: person.email, project: person.project});
            draw();
          }, box, person.email) : null,
          me.owner ? careful("Remove from everything", `Remove ${person.name} from every project?`, `Remove ${person.name}`, async () => {
            await ask("/api/people/remove", {email: person.email, everywhere: true});
            draw();
          }, box, person.email) : null])), "Nobody yet."),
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
    onlyClient(!rows.length && !me.owner);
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
      ...(rows.length || keys.length ? [h("h2", {}, "Keys for assistants"),
      list(keys.map((key) => row(key.name, [key.projects.join(", ") || "No projects now", key.read_only ? "read only" : "can change work",
        (key.expires <= now ? "expired " : "until ") + when(key.expires), key.mine ? null : "someone else’s"].filter(Boolean).join(" · "),
        careful("Remove", `Remove the key ${key.name}?`, `Remove ${key.name}`, async () => {
          await ask("/api/keys/remove", {id: key.id});
          draw();
        }, box))), "No keys yet."), shown] : []),
      ...(rows.length ? form([field("What is it for?", {name: "name", required: true, maxlength: 100, placeholder: "laptop-claude"}),
        pick("Project", "project", rows.map(({name}) => [name, name])),
        field("Days (empty for the usual length)", {name: "days", type: "number", min: 1, max: 365}),
        h("label", {class: "check"}, h("input", {type: "checkbox", name: "readonly"}), "Can only read"),
      ], "Make a key", async ({name, project, days, readonly}) => {
        const made = await ask("/api/keys", {name: name.value, projects: [project.value], read_only: readonly.checked, ...(days.value ? {days: Number(days.value)} : {})});
        shown.replaceChildren(h("p", {}, "Copy this key now. It is not shown again."), h("code", {class: "secret"}, made.secret));
      }) : []),
      me.owner || me.can_add_passkey || me.passkeys.length ? h("h2", {}, "Passkeys") : null, (me.owner || me.passkeys.length > 0) && list(me.passkeys.map((key) => row(key.name, (!key.accepted ? "No longer accepted here, added " : key.post_quantum ? "Post-quantum, added " : "Added ") + when(key.created))), "No passkeys."),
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
    const {entries, names, people: known, words} = await get("/api/log", {before: route.get("before") || "0", ...(refused ? {refused: "1"} : {})});
    setNames(known);
    const name = (id) => names[id] ? person(names[id]) : "";
    return ["Activity", h("div", {class: "actions"}, h("a", {href: to({view: "activity"}), "aria-current": refused ? null : "page"}, "Everything"),
      h("a", {href: to({view: "activity", refused: "1"}), "aria-current": refused ? "page" : null}, "Refused only")),
    list(entries.map((entry) => row(`${entry.outcome === "refused" ? "Refused: " : ""}${words[entry.action] || entry.action}`,
      dotted([entry.actor ? name(entry.actor) || "Unknown" : "Not signed in", entry.key ? "key " + (names[entry.key] || entry.key) : null,
        name(entry.subject), names[entry.project], entry.detail, when(entry.at)]))),
    refused ? "Nothing was refused." : "Nothing yet."),
    entries.length === 200 ? h("p", {}, h("a", {href: to({view: "activity", ...(refused ? {refused: "1"} : {}), before: entries.at(-1).number})}, "Older")) : null];
  }

  // An answer is saved by the shared dialog, which then asks the page to draw itself again.
  window.load = () => draw();
  const go = (options) => { location.hash = new URLSearchParams(Object.entries(options).filter(([, value]) => value)); };
  let turn = 0;
  // Clients. The page and its preview are drawn by the same code from the same fields.
  const progress = {waiting: "Not started", started: "Working", checking: "Final checks", finished: "Work finished"};
  const day = (value) => new Date(value + "T12:00:00").toLocaleDateString([], {dateStyle: "long"});
  const clientItems = (page) => [page.summary ? h("p", {}, page.summary) : null,
    h("ul", {class: "list client"}, page.items.map((item) => h("li", {},
      h("div", {}, h("h3", {}, item.title), item.summary ? h("p", {}, item.summary) : null),
      h("p", {class: "quiet"}, `${progress[item.state]} · ${item.date ? day(item.date) : "Date not set yet"}`),
      item.percent === null ? item.state !== "waiting" && h("p", {class: "quiet"}, "Progress is being updated")
        : h("p", {class: "progress"}, h("progress", {max: 100, value: item.percent, "aria-label": item.title}), h("span", {}, `${item.percent}%`))))),
    h("p", {class: "quiet"}, "Up to date at " + when(page.at))];
  /** People who are only clients have no use for the other pages. The server refuses those anyway. */
  function onlyClient(yes) {
    document.documentElement.toggleAttribute("data-client", yes);
  }
  async function showClient(route) {
    const project = route.get("project");
    const [{pages}, rows] = await Promise.all([get("/api/client", project ? {project} : {}), readable()]);
    onlyClient(!rows.length);
    const edit = project && rows.find(({name}) => name === project)?.can.includes("approve")
      ? h("div", {class: "actions"}, h("a", {class: "button", href: to({view: "share", project})}, "Change what clients see")) : null;
    const shown = pages.filter(Boolean);
    if (!shown.length) return [project ? "Client view" : "Your work", h("p", {}, "Nothing is shared yet."), edit];
    const [first, ...others] = shown;
    return [first.title, edit, clientItems(first), others.map((page) => [h("h2", {}, page.title), clientItems(page)])].flat(3);
  }
  async function share(route) {
    const project = route.get("project");
    const {version, view, milestones} = await get("/api/client/edit", {project});
    const box = said();
    const preview = h("section", {class: "preview", "aria-label": "Preview"});
    const saved = new Map((view?.items || []).map((item) => [item.kind + " " + item.id, item]));
    const rows = h("div", {class: "choices"});
    const offer = (kind, id, name) => {
      const item = saved.get(kind + " " + id);
      const about = kind === "issue" ? `Issue ${id}` : `Milestone: ${name}`;
      const input = (label, options) => h("label", {}, label, h("input", {autocomplete: "off", ...options}));
      const element = h("div", {class: "choice", role: "group", "aria-label": about, "data-issue": kind === "issue" && id}, h("h3", {}, about),
        h("label", {class: "check"}, h("input", {type: "checkbox", name: "show", checked: Boolean(item) || kind === "issue"}), "Show to clients"),
        input("Plain title", {name: "title", maxlength: 120, value: item?.title || (kind === "issue" ? "" : name)}),
        input("Plain summary (optional)", {name: "summary", maxlength: 800, value: item?.summary || ""}),
        input("Date (optional)", {name: "date", type: "date", value: item?.date || ""}));
      element.read = () => {
        const [show, title, summary, date] = element.querySelectorAll("input");
        return show.checked ? {kind, id, title: title.value, summary: summary.value, date: date.value || null} : null;
      };
      rows.append(element);
    };
    for (const goal of milestones) offer("milestone", goal.id, goal.name);
    for (const item of view?.items || []) if (item.kind === "issue") offer("issue", item.id);
    const known = new Set(milestones.map(({id}) => id));
    const gone = (view?.items || []).filter((item) => item.kind === "milestone" && !known.has(item.id));
    const waiting = [...new Set(milestones.filter(({id}) => saved.has("milestone " + id)).flatMap(({issues}) => issues))];
    const [main, problem] = form([field("Title of the client view", {name: "page_title", required: true, maxlength: 120, value: view?.title || ""}),
      field("Summary (optional)", {name: "page_summary", maxlength: 800, value: view?.summary || ""}), rows], "Preview", async ({page_title: title, page_summary: summary}) => {
      const chosen = {title: title.value, summary: summary.value, items: [...rows.children].map((row) => row.read()).filter(Boolean)};
      preview.replaceChildren();
      const {page} = await ask("/api/client/preview", {project, view: chosen});
      preview.replaceChildren(...[h("h2", {}, "Preview: " + page.title), clientItems(page), h("div", {class: "actions"}, button("Share this with clients", async () => {
        await ask("/api/client/share", {project, view: chosen, version});
        location.hash = to({view: "client", project}).slice(2);
      }, box, "main"))].flat(3).filter(Boolean));
      preview.scrollIntoView({block: "nearest"});
    });
    // A preview must always match what is about to be shared.
    main.addEventListener("input", () => preview.replaceChildren());
    const [adder, adding] = form([field("Issue key", {name: "key", required: true, maxlength: 100})], "Add an issue", async ({key}) => {
      const found = await get("/api/issue", {project, issue: key.value.trim()});
      const listed = () => [...rows.children].find((row) => row.dataset.issue === found.key);
      if (!listed()) offer("issue", found.key);
      key.value = "";
      preview.replaceChildren();
      listed().querySelector("[name=show]").checked = true;
      listed().querySelector("[name=title]").focus();
    });
    return ["What clients see: " + project,
      h("p", {}, "Choose what to show and describe it in plain words. Clients see only this wording, the dates, and live progress."),
      milestones.length ? null : h("p", {}, "Approve a milestone plan first, or add issues below."),
      gone.length ? h("p", {}, "No longer in the plan, so clients do not see it: " + gone.map(({title}) => title).join(", ") + ".") : null,
      waiting.length ? h("p", {}, `Counted in the progress but not named to clients: ${waiting.slice(0, 20).join(", ")}${waiting.length > 20 ? " and more" : ""}.`) : null,
      main, problem, adder, adding, preview, box,
      view ? h("div", {class: "actions"}, careful("Stop sharing", `Stop sharing ${project} with clients?`, "Stop sharing", async () => {
        await ask("/api/client/share", {project, stop: true, version});
        draw();
      }, box)) : null];
  }
  function fill(title, content) {
    $("title").textContent = title;
    document.title = "Dailies · " + title;
    $("view").replaceChildren(...content.filter(Boolean));
    $("connection").textContent = "";
  }
  /** Keep a client's open page up to date. A failed try leaves the last good page in place. */
  async function refresh() {
    const route = new URLSearchParams(location.hash.slice(1));
    if (document.hidden || route.get("view") !== "client") return;
    const mine = turn;
    try {
      const [title, ...content] = await showClient(route);
      if (mine !== turn) return;
      const link = $("view").contains(document.activeElement) && document.activeElement.getAttribute("href");
      fill(title, content);
      if (link) [...$("view").querySelectorAll("a")].find((each) => each.getAttribute("href") === link)?.focus({preventScroll: true});
    } catch (error) {
      if (mine !== turn) return;
      if (error instanceof TypeError) $("connection").textContent = "Can’t reach the server. This page may be out of date. Trying again.";
      else draw();
    }
  }
  async function draw(focus = false) {
    const mine = ++turn;
    const route = new URLSearchParams(location.hash.slice(1));
    const view = route.get("view");
    if (!view) return location.replace("/now");
    const pages = {client: showClient, share, portfolio: route.get("project") ? plan : projects, work: route.get("issue") ? issue : issues, people, more, activity};
    for (const link of document.querySelectorAll(".views a")) {
      if (link.hash.slice(1) === "view=" + ({activity: "more", client: "portfolio", share: "portfolio"}[view] || view)) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    try {
      const [title, ...content] = await (pages[view] || projects)(route);
      if (mine !== turn) return;
      fill(title, content);
    } catch (error) {
      if (mine !== turn) return;
      $("title").textContent = "Can’t show this";
      $("view").replaceChildren(h("p", {}, explain(error)), h("p", {}, h("a", {href: to({view: "work"})}, "Go to issues")));
    }
    showPage();
    if (focus) $("title").focus({preventScroll: true});
  }
  $("skip").onclick = (event) => { event.preventDefault(); $("title").focus(); };
  document.addEventListener("visibilitychange", refresh);
  setInterval(refresh, 30000);
  window.addEventListener("hashchange", () => { scrollTo(0, 0); draw(true); });
  draw();
}
