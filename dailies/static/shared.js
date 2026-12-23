"use strict";
// The parts that every page shares: links to the sister tools and the Ask bar.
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
