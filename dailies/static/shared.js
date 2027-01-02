"use strict";
// Update a page in place. Only what changed is replaced, so hover, focus and an open list stay as they are.
{
  const scopes = new WeakMap();
  // What an element stands for. A row stands for the first thing in it that has a name.
  const marks = (node) => [...node.attributes].filter(({name}) => name === "id" || name === "href" || name.startsWith("data-"))
    .map(({name, value}) => `${name}=${value}`).sort().join("\n");
  const key = (node) => {
    if (node.nodeType !== Node.ELEMENT_NODE) return node.nodeName;
    const own = marks(node);
    const named = !own && node.matches("li, section, tr") && node.querySelector("[id], [data-key], [href]");
    return node.localName + "\n" + (named ? marks(named) : own);
  };
  const chosen = (node) => node.type === "checkbox" || node.type === "radio" ? node.checked : node.value;
  function update(old, next) {
    if (old.nodeType !== Node.ELEMENT_NODE) {
      if (old.data !== next.data) old.data = next.data;
      return;
    }
    if (old.matches("select, input, textarea")) {
      // A control that is in use keeps the choice in it. Any other one shows what is saved.
      if (!old.isEqualNode(next) || (old !== document.activeElement && chosen(old) !== chosen(next))) old.replaceWith(next);
      return;
    }
    // Whether a list is open belongs to the person who opened it, not to the new drawing.
    for (const {name} of [...old.attributes]) {
      if (!next.hasAttribute(name) && !(name === "open" && old.localName === "details")) old.removeAttribute(name);
    }
    for (const {name, value} of next.attributes) if (old.getAttribute(name) !== value) old.setAttribute(name, value);
    // Another function draws what is inside this one.
    if (!next.hasAttribute("data-own")) children(old, next);
  }
  function children(old, next) {
    const coming = [...next.childNodes].map((node) => [node, key(node)]);
    const left = new Map();
    for (const [, name] of coming) left.set(name, (left.get(name) || 0) + 1);
    let at = old.firstChild;
    for (const [node, name] of coming) {
      while (at && key(at) !== name && !left.get(key(at))) {
        const gone = at;
        at = at.nextSibling;
        gone.remove();
      }
      left.set(name, left.get(name) - 1);
      if (at && key(at) === name) {
        const same = at;
        at = at.nextSibling;
        update(same, node);
      } else old.insertBefore(node, at);
    }
    while (at) {
      const gone = at;
      at = at.nextSibling;
      gone.remove();
    }
  }
  // Another scope is another page or issue, so nothing of the last one carries over.
  window.redraw = (box, html, scope = "") => {
    const page = document.createElement("template");
    page.innerHTML = html;
    if (scopes.get(box) === scope) children(box, page.content);
    else box.replaceChildren(page.content);
    scopes.set(box, scope);
  };
  // Say nothing again, because a screen reader would read it out again.
  window.setText = (node, text) => {
    if (node.textContent !== text) node.textContent = text;
  };
}
// The parts that every page shares: links to the sister tools, the Ask bar and the Answer dialog.
{
  // The same marks and order in all three tools.
  const marks = {
    sightline: ["Sightline", '<path d="M4 15a8 8 0 0 1 16 0z"/><path d="M2 17.5h20v3H2z"/>'],
    flightdeck: ["Flightdeck", '<path d="M3 16h18v4H3zM9 10h12v4H9zM15 4h6v4h-6z"/>'],
    dailies: ["Dailies", '<path d="M3 9h4v11H3zM10 3h4v17h-4zM17 12h4v8h-4z"/>'],
  };
  const linkable = ["sightline", "flightdeck"];
  const send = (path, body) => fetch(path, {
    method: "POST", headers: {"Content-Type": "application/json", "X-Dailies": "1"}, body: JSON.stringify(body),
  });
  const say = (text) => {
    const box = document.querySelector("#tool-links-message");
    if (box) box.textContent = text;
  };
  let drawn = "";
  let revisions = {};
  let saved = {};

  // The tools install separately, so the switcher shows only the ones somebody linked.
  window.showTools = (settings) => {
    const links = linkable.map((tool) => [tool, settings?.[tool + "-link"]]).filter(([, link]) => link);
    revisions = Object.fromEntries(links.map(([tool, link]) => [tool, link.revision]));
    saved = Object.fromEntries(links.map(([tool, link]) => [tool, link.value]));
    const form = document.querySelector("#tool-links");
    if (form) form.hidden = !links.length;
    const state = JSON.stringify(links);
    if (state === drawn) return;
    drawn = state;
    const address = Object.fromEntries(links.map(([tool, link]) => [tool, link.value === "none" ? "" : link.value]));
    for (const tool of linkable) {
      const field = form?.elements[tool];
      if (field && field !== document.activeElement) field.value = address[tool] || "";
    }
    const nav = document.querySelector("#tools");
    const focused = nav.contains(document.activeElement) ? document.activeElement.dataset.tool : "";
    nav.hidden = !Object.values(address).some(Boolean);
    nav.replaceChildren(...Object.entries(marks).filter(([tool]) => tool === "dailies" || address[tool]).map(([tool, [name, mark]]) => {
      // A web page cannot open a file on this computer, so Dailies opens that one itself.
      const file = address[tool]?.startsWith("file:");
      const tile = document.createElement(tool === "dailies" ? "span" : file ? "button" : "a");
      tile.dataset.tool = tool;
      tile.title = tool === "dailies" ? "You’re in Dailies" : "Open " + name;
      tile.setAttribute("aria-label", tile.title);
      if (tool === "dailies") tile.setAttribute("role", "img");
      else if (file) {
        tile.type = "button";
        tile.onclick = async () => {
          const reply = await send("/api/open", {tool}).catch(() => null);
          if (reply?.ok) return;
          const problem = await reply?.json().catch(() => null);
          tile.title = problem?.error || `Couldn’t open ${name}. Check that Dailies is running.`;
          tile.setAttribute("aria-label", tile.title);
          document.querySelector("#asked").textContent = tile.title;
        };
      } else {
        tile.href = address[tool];
        tile.target = "_blank";
        tile.rel = "noopener noreferrer";
      }
      tile.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${mark}</svg>`;
      return tile;
    }));
    if (focused) nav.querySelector(`[data-tool="${focused}"]`)?.focus();
  };

  const esc = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
  // The shared server sends the account name for each email. Local pages send none.
  let names = {};
  window.setNames = (found) => { names = found || {}; };
  window.nameOf = (value) => Object.hasOwn(names, String(value ?? "").toLowerCase()) ? names[String(value).toLowerCase()] : value;
  // A wait can be a question or a plain statement, so the verb follows the text.
  window.asks = (who, text, full = text) => who ? `${who} ${/[?？]\s*$/.test(full) ? "asks" : "says"}: ${text}` : text;
  // One request, on every page: {key, task, name, at, question, actor, user, viewer, can}.
  // Fill is an answer to start from, such as Yes. Nothing is sent before somebody saves it.
  // Only a question is answered. Somebody who is blocked and asked nothing gets a reply.
  const answerWord = (question) => /[?？]\s*$/.test(question) ? "Answer" : "Reply";
  window.answerWord = answerWord;
  window.answerButton = (id, ask, label = answerWord(ask.question), fill = "") => `<button type="button" class="answer" id="answer-${esc(id)}" data-ask="${
    esc(JSON.stringify(ask))}"${fill ? ` data-fill="${esc(fill)}"` : ""} aria-label="${esc(`${label}: ${ask.question}`)}">${esc(label)}</button>`;
  const box = document.createElement("dialog");
  box.id = "answer-box";
  box.setAttribute("aria-labelledby", "answer-title");
  document.body.append(box);
  const drafts = new Map(); // Text typed for a question and not saved yet.
  const requests = () => [...document.querySelectorAll("[data-ask]")];
  let opener = {};
  const quote = (text) => "'" + text.replaceAll("'", "'\\''") + "'";
  const line = (text) => text.trim().split(/\s+/).join(" ");
  async function copy(text, done) {
    const status = box.querySelector("[role=status]");
    try {
      await navigator.clipboard.writeText(text);
      status.textContent = done;
    } catch (_) {
      status.textContent = "Couldn’t copy. Select the text above instead.";
    }
  }
  // Fill is the answer somebody pressed. Next question only moves on, and keeps what was typed.
  function openAnswer(button, fill) {
    const ask = JSON.parse(button.dataset.ask);
    const draft = [ask.key, ask.task, ask.at].join("\n");
    const word = answerWord(ask.question);
    const noun = word.toLowerCase();
    if (fill) drafts.set(draft, fill);
    opener = {id: button.id, index: requests().indexOf(button)};
    const who = ask.actor || ask.user;
    // Whose assistant it is says nothing about who may answer, so it stays out of the title.
    const behalf = ask.user && ask.user !== who && ask.user !== ask.viewer ? ` · ${nameOf(who)} works for ${nameOf(ask.user)}` : "";
    box.innerHTML = `<form>
      <h2 id="answer-title">${word === "Answer" ? word : "Reply to"} ${esc(nameOf(who))}</h2>
      <blockquote>${esc(ask.question)}</blockquote>
      <p>${esc(ask.key)} · #${ask.task} ${esc(ask.name + behalf)}</p>
      ${ask.other ? `<p>This was asked of ${esc(nameOf(ask.on))}. Your ${noun} is saved under your name.</p>` : ""}
      <label for="answer-text">Your ${noun}</label>
      <textarea id="answer-text" rows="3" maxlength="2000" required>${esc(drafts.get(draft))}</textarea>
      ${ask.can ? "" : "<p>Nothing is saved from this page. Run this command in your terminal.</p><pre></pre>"}
      <p role="status"></p>
      <div class="choices"><button type="submit" class="answer">${ask.can ? "Save " + noun : "Copy command"}</button>
        <button type="button" data-close>Cancel</button></div></form>`;
    const form = box.querySelector("form");
    const field = form.querySelector("textarea");
    const status = form.querySelector("[role=status]");
    const command = () => ["dailies answer", quote(ask.key), ask.task, "--", quote(line(field.value) || "…")].join(" ");
    const typed = () => {
      drafts.set(draft, field.value);
      if (!ask.can) form.querySelector("pre").textContent = command();
    };
    field.oninput = typed;
    typed();
    field.onkeydown = (event) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) form.requestSubmit();
    };
    form.onsubmit = async (event) => {
      event.preventDefault();
      const text = line(field.value);
      if (!text) {
        status.textContent = `Type your ${noun} first.`;
        field.focus();
        return;
      }
      if (!ask.can) return copy(command(), "Copied. Paste it into your terminal.");
      const save = form.querySelector("[type=submit]");
      save.disabled = true;
      status.textContent = "";
      const body = {key: ask.key, task: ask.task, asked: ask.at, text, ...(ask.project ? {project: ask.project} : {})};
      let reply = await send("/api/answer", body).catch(() => null);
      let problem = reply?.ok ? null : await reply?.json().catch(() => null);
      // The shared server asks an owner for their passkey before a change.
      if (problem?.passkey && await passkey()) {
        reply = await send("/api/answer", body).catch(() => null);
        problem = reply?.ok ? null : await reply?.json().catch(() => null);
      }
      if (problem?.signed_out) return location.replace("/sign-in");
      if (!reply?.ok) {
        status.textContent = problem?.error || "Couldn’t save. Check that Dailies is running. Your text is still here.";
        save.disabled = false;
        return;
      }
      drafts.delete(draft);
      await load(true);
      answered(ask, text, who);
    };
    if (!box.open) box.showModal();
    // Somebody who pressed Yes only has to confirm it.
    if (fill) form.querySelector("[type=submit]").focus(); else field.focus();
  }
  async function passkey() {
    try {
      const asked = await (await send("/api/passkey/ask", {})).json();
      const credential = await navigator.credentials.get({publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(asked.options)});
      return (await send("/api/passkey/use", {step: asked.step, credential: credential.toJSON()})).ok;
    } catch (_) {
      return false;
    }
  }
  function answered(ask, text, asker) {
    // Dailies cannot wake an assistant. It can hand over the words that do.
    const mine = !ask.user || ask.user.toLowerCase() === ask.viewer.toLowerCase();
    const person = asker === ask.user;
    const who = nameOf(asker);
    const message = `${nameOf(ask.viewer)} ${answerWord(ask.question) === "Answer" ? "answered your question" : "replied"} on ${ask.key}, task #${ask.task} (${ask.name}): “${text}” Check it with: dailies show ${quote(ask.key)}. Then carry on.`;
    // A shared server has no Inbox, and saves the answer under this person's name.
    const reach = ask.project ? `Saved as ${nameOf(ask.viewer)}. ${who} finds it the next time it opens ${ask.key}.`
      : person ? mine ? "It’s on the issue." : `${who} sees it in the Inbox.`
        : mine ? `${who} finds it the next time it opens ${ask.key}. To get it going now, paste this into ${who}.`
          : `${nameOf(ask.user)} sees it in the Inbox, and ${who} the next time it opens ${ask.key}.`;
    const next = requests().length;
    box.innerHTML = `<h2 id="answer-title">${answerWord(ask.question) === "Answer" ? "Answer" : "Reply"} saved</h2>
      <blockquote>${esc(text)}</blockquote>
      <p>${esc(reach)}</p>
      ${mine && !person ? `<pre>${esc(message)}</pre>` : ""}
      <p role="status"></p>
      <div class="choices">${mine && !person ? '<button type="button" class="answer" data-copy>Copy message</button>' : ""}
        ${next ? '<button type="button" data-next>Next question</button>' : ""}
        <button type="button" data-close>Done</button></div>`;
    box.querySelector("[data-copy]")?.addEventListener("click", () => copy(message, `Copied. Paste it into ${who}.`));
    box.querySelector("[data-next]")?.addEventListener("click", () => openAnswer(nearest()));
    box.querySelector(".choices button").focus();
  }
  // A saved request is gone from the page, so the one that took its place comes next.
  const nearest = () => requests()[Math.min(opener.index, requests().length - 1)];
  // A change that cannot be undone is asked about here. Cancel has the focus, and a press in the first
  // half second does not count, so the second half of a double-click cannot confirm it.
  window.confirmFirst = (title, action, detail = "") => new Promise((resolve) => {
    opener = {from: document.activeElement};
    box.innerHTML = `<h2 id="answer-title">${esc(title)}</h2>${detail ? `<p>${esc(detail)}</p>` : ""}<div class="choices">
      <button type="button" class="answer" data-yes>${esc(action)}</button><button type="button" data-close>Cancel</button></div>`;
    const since = performance.now();
    let sure = false;
    box.querySelector("[data-yes]").onclick = (event) => {
      if (event.detail > 1 || performance.now() - since < 500) return;
      sure = true;
      box.close();
    };
    box.addEventListener("close", () => resolve(sure), {once: true});
    box.showModal();
    box.querySelector("[data-close]").focus();
  });
  box.addEventListener("click", ({target}) => { if (target.closest("[data-close]")) box.close(); });
  box.addEventListener("close", () => {
    if (opener.from) return opener.from.focus();
    const back = document.getElementById(opener.id) || nearest() || document.querySelector("h1");
    if (back.localName === "h1") back.tabIndex = -1;
    back.focus();
  });
  document.addEventListener("click", ({target}) => {
    const button = target.closest("[data-ask]");
    if (button) openAnswer(button, button.dataset.fill);
  });

  document.addEventListener("submit", async (event) => {
    const form = event.target;
    if (form.id === "tool-links") {
      event.preventDefault();
      try {
        for (const tool of linkable) {
          const value = form.elements[tool].value.trim() || "none";
          if (value === saved[tool]) continue;
          const reply = await send("/api/settings", {name: tool + "-link", value, revision: revisions[tool]});
          const {setting, error} = await reply.json();
          if (!reply.ok) {
            say(error);
            form.elements[tool].focus();
            return;
          }
          revisions[tool] = setting.revision;
          saved[tool] = setting.value;
          form.elements[tool].value = setting.value === "none" ? "" : setting.value;
        }
        say("Saved. Linked tools appear in the top corner.");
      } catch (_) {
        say("Could not save the links. Check that Dailies is running.");
      }
    } else if (form.id === "ask") {
      event.preventDefault();
      const field = form.elements.question;
      const question = field.value.trim();
      const status = document.querySelector("#asked");
      if (!question) {
        status.textContent = "Type a question first.";
        field.focus();
        return;
      }
      try {
        await navigator.clipboard.writeText(`Use the dailies skill. ${question}\n\nFor the current facts, run: dailies now --json`);
        status.textContent = "Copied. Paste it into your assistant.";
      } catch (_) {
        status.textContent = "Couldn’t copy. Ask your assistant to run dailies now --json.";
      }
    }
  });
}

// Data an earlier release saved. The server sends the words, the same ones the terminal prints.
function showUpgrade(guide, host) {
  const key = JSON.stringify(guide);
  if (!document.body.classList.contains("needs-upgrade")) document.body.dataset.title = document.title;
  if (document.body.dataset.look !== "split") document.body.dataset.borrowed = document.body.dataset.look = "split";
  document.body.classList.add("needs-upgrade");
  document.querySelector("#headline").textContent = guide.title;
  document.title = "Dailies · " + guide.title;
  // Rebuilding on every retry would lose the focus and the copy message.
  if (document.querySelector("#upgrade")?.dataset.guide === key) return;
  document.querySelector("#upgrade")?.remove();
  const add = (parent, tag, text = "") => {
    const node = parent.appendChild(document.createElement(tag));
    node.textContent = text;
    return node;
  };
  const section = document.createElement("section");
  section.id = "upgrade";
  section.className = "upgrade";
  section.dataset.guide = key;
  add(section, "p", guide.problem).setAttribute("role", "alert");
  add(section, "p", guide.safe).className = "safe";
  add(section, "p", guide.before);
  const list = add(section, "ol");
  for (const step of guide.steps) {
    const item = add(list, "li");
    add(item, "span", step.text);
    const code = add(add(item, "pre"), "code", step.command);
    const button = add(item, "button", "Copy");
    button.type = "button";
    button.setAttribute("aria-label", "Copy " + step.command);
    const status = add(item, "span");
    status.setAttribute("role", "status");
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(step.command);
        status.textContent = "Copied.";
      } catch (_) {
        getSelection().selectAllChildren(code);
        status.textContent = "Couldn’t copy. Select the command above instead.";
      }
    });
  }
  for (const note of guide.notes) add(section, "p", note);
  add(section, "p", guide.after);
  host.prepend(section);
}
function hideUpgrade() {
  if (!document.body.classList.contains("needs-upgrade")) return;
  document.body.classList.remove("needs-upgrade");
  if (document.body.dataset.borrowed) {
    delete document.body.dataset.borrowed;
    delete document.body.dataset.look;
  }
  document.querySelector("#upgrade")?.remove();
  document.title = document.body.dataset.title;
}
