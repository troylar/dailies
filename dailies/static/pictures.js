"use strict";
// The pictures of every page: rings, a feed, people's hours, pull requests and arcs. The server counts and
// decides every status, and this file only draws them. Sizes are attributes and classes, because the
// content security policy blocks inline styles.
{
  const esc = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[c]);
  const many = (count, noun) => `${count.toLocaleString()} ${noun}${count === 1 ? "" : "s"}`;
  // 24 by 24 outlines. Each one stands beside its word.
  const icons = {
    chat: '<path d="M4 5h16v11H11l-4.500 4v-4H4zM8 9h8M8 12.500h5"/>',
    alert: '<path d="M12 3.500 21 20H3zM12 9.500v5M12 17v.3"/>',
    branch: '<circle cx="7" cy="5.500" r="2.500"/><circle cx="7" cy="18.500" r="2.500"/><circle cx="17" cy="8.500" r="2.500"/><path d="M7 8v8M17 11c0 3.500-6 3-9.500 5.500"/>',
    search: '<circle cx="10.500" cy="10.500" r="6"/><path d="M15 15l5.500 5.500"/>',
    check: '<path d="M5 12.500l4.500 4.500L19 7.500"/>',
    flag: '<path d="M6 21V4h12l-3 4 3 4H6"/>',
    moon: '<path d="M20 14.500A8.500 8.500 0 1 1 9.500 4 7 7 0 0 0 20 14.500z" fill="currentColor"/>',
    cart: '<path d="M3 4h2.500l2.500 11h10l2-8H6.500"/><circle cx="9.500" cy="19" r="1.500"/><circle cx="16.500" cy="19" r="1.500"/>',
    key: '<circle cx="8" cy="15.500" r="4"/><path d="M11 12.500 19.500 4M16 7.500l3 3M13.500 10l2 2"/>',
    card: '<rect x="3" y="5.500" width="18" height="13" rx="2"/><path d="M3 10h18M6.500 15h4"/>',
    phone: '<rect x="7" y="3" width="10" height="18" rx="2"/><path d="M11 18h2"/>',
    chart: '<path d="M4 20h16M7 20v-7M12 20V5M17 20v-10"/>',
    page: '<path d="M6 3h8.500L19 7.500V21H6zM14 3v5h5M9 12.500h7M9 16.500h5"/>',
    globe: '<circle cx="12" cy="12" r="8.500"/><path d="M3.500 12h17M12 3.500c5 5 5 12 0 17M12 3.500c-5 5-5 12 0 17"/>',
    gear: '<circle cx="12" cy="12" r="3.500"/><path d="M12 3v3.500M12 17.500V21M3 12h3.500M17.500 12H21M5.600 5.600l2.500 2.500M15.900 15.900l2.500 2.500M5.600 18.400l2.500-2.500M15.900 8.100l2.500-2.500"/>',
    people: '<circle cx="9" cy="8" r="3.500"/><path d="M2.500 20c0-4 3-6 6.500-6s6.500 2 6.500 6M16 5a3.500 3.500 0 0 1 0 6.500M18 14.500c2 .8 3.500 2.500 3.500 5.500"/>',
    box: '<path d="M12 3l8.500 4.500v9L12 21l-8.500-4.500v-9zM3.500 7.500 12 12l8.500-4.500M12 12v9"/>',
    mail: '<rect x="3" y="5.500" width="18" height="13" rx="2"/><path d="M3.500 7l8.500 6.500L20.500 7"/>',
    list: '<path d="M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2.500M12 18.500V21M3 12h2.500M18.500 12H21M5.600 5.600l1.800 1.800M16.600 16.600l1.800 1.800M5.600 18.400l1.800-1.800M16.600 7.400l1.800-1.800"/>',
    question: '<circle cx="12" cy="12" r="8.500"/><path d="M9.500 10a2.500 2.500 0 1 1 3.500 2.300q-1 .5-1 1.700M12 16.500v.3"/>',
    star: '<path d="M12 3.500l2.600 5.400 5.900.8-4.300 4.100 1.100 5.900-5.300-2.900-5.300 2.900 1.100-5.900-4.300-4.100 5.900-.8z"/>',
    link: '<path d="M10 14l4-4M8.500 11.500l-3 3a3.500 3.500 0 0 0 5 5l3-3M15.500 12.500l3-3a3.500 3.500 0 0 0-5-5l-3 3"/>',
    disk: '<ellipse cx="12" cy="6" rx="7.500" ry="3"/><path d="M4.500 6v12c0 1.700 3.400 3 7.500 3s7.500-1.300 7.500-3V6M4.500 12c0 1.700 3.400 3 7.500 3s7.500-1.300 7.500-3"/>',
    clock: '<circle cx="12" cy="12" r="8.500"/><path d="M12 7v5.500h4"/>',
  };
  // A project's name often says what it is. Otherwise its ring shows its first letters.
  const meanings = [
    [/\b(check-?out|cart|shop|store|orders?)\b/i, "cart"], [/\b(sign-?in|sign-?up|log-?in|auth\w*|passkeys?|security|access)\b/i, "key"],
    [/\b(pay\w*|billing|invoic\w*|cards?|refunds?)\b/i, "card"], [/\b(mobile|ios|android|phone)\b/i, "phone"],
    [/\b(search|find\w*)\b/i, "search"], [/\b(status|reports?|reporting|analytics|dashboards?|metrics|data)\b/i, "chart"],
    [/\b(docs?|documentation|guides?|content|blog|handbook)\b/i, "page"], [/\b(web\s?site|web|portal|site|landing)\b/i, "globe"],
    [/\b(infra\w*|platform|ops|tools?|tooling|api|build|deploy\w*)\b/i, "gear"], [/\b(team|people|hr|onboarding|customers?|crm)\b/i, "people"],
    [/\b(email|mail|newsletter)\b/i, "mail"], [/\b(notif\w*|chat|support|help|messages?)\b/i, "chat"], [/\b(inventory|warehouse|shipping|packag\w*|release)\b/i, "box"],
  ];
  const icon = (name, extra = "") => `<svg viewBox="0 0 24 24" class="line ${extra}" aria-hidden="true">${icons[name]}</svg>`;
  const initials = (name) => {
    const parts = String(name).split(/[\s._-]+/).filter(Boolean);
    return (parts.length > 1 ? [...parts[0]][0] + [...parts.at(-1)][0] : [...(parts[0] || "?")].slice(0, 2).join("")).toUpperCase();
  };
  const tint = (name) => "tint-" + [...String(name)].reduce((sum, c) => sum + c.codePointAt(0), 0) % 5;
  const face = (name) => `<span class="face ${tint(name)}" title="${esc(name)}" aria-hidden="true">${esc(initials(name))}</span>`;

  // One mark around the ring for each issue or task. A held one is wider, so it shows without color.
  function ring(marks, {name = "", text = "", person = false} = {}) {
    const count = Math.max(1, marks.length);
    const gap = count === 1 ? 0.02 : count > 20 ? 0.05 : 0.09;
    const spot = (turn, radius) => `${(64 + radius * Math.cos(turn)).toFixed(1)} ${(64 + radius * Math.sin(turn)).toFixed(1)}`;
    const arcs = Array.from({length: count}, (_, index) => {
      const kind = marks[index] || "rest";
      const radius = kind === "held" ? 53.5 : 51;
      const from = index / count * 2 * Math.PI - Math.PI / 2 + gap / 2;
      const to = (index + 1) / count * 2 * Math.PI - Math.PI / 2 - gap / 2;
      const d = `M${spot(from, radius)}A${radius} ${radius} 0 ${to - from > Math.PI ? 1 : 0} 1 ${spot(to, radius)}`;
      // Finished tasks that still await their delivery are a hollow mark.
      return `<path class="${kind}" d="${d}"/>${kind === "ended" ? `<path class="ended-gap" d="${d}"/>` : ""}`;
    }).join("");
    const known = !text && !person && meanings.find(([words]) => words.test(name));
    const label = text || initials(name);
    const middle = known ? `<g transform="translate(43 43) scale(1.75)" class="line">${icons[known[1]]}</g>`
      : `<text x="64" y="${label.length > 3 ? 73 : 75}" class="${label.length > 3 ? "long" : ""}">${esc(label)}</text>`;
    return `<svg class="ring" viewBox="0 0 128 128" aria-hidden="true"><circle class="back" cx="64" cy="64" r="63"/>${arcs}<circle class="middle ${
      person ? tint(name) : ""}" cx="64" cy="64" r="39"/>${middle}</svg>`;
  }
  const mark = (state) => `<svg viewBox="0 0 20 20" aria-hidden="true">${shapes[state] || shapes.next}</svg>`;
  const word = (state, text) => `<span class="word">${state ? mark(state) : ""}<span>${esc(text)}</span></span>`;
  // The title opens the same facts in words. These write them out in place, and each page says where the others are.
  const inPlace = ["projects", "people", "pulls"];
  const spoken = new Set();
  // A page that has no words behind its pictures turns this off.
  let readable = true;
  const words = (on) => { readable = on; };
  const fold = () => spoken.clear();
  function toggle(name) {
    if (!inPlace.includes(name)) return false;
    if (!spoken.delete(name)) spoken.add(name);
    return true;
  }
  const tile = (name, title, body, extra = "", side = "") => `<section class="tile ${extra}" data-tile="${name}" aria-labelledby="tile-${name}">
    <header><h2 id="tile-${name}">${readable || inPlace.includes(name) ? `<button type="button" id="words-${name}" data-words="${name}" ${
      inPlace.includes(name) ? `aria-pressed="${spoken.has(name)}" ` : ""}title="${spoken.has(name) ? "Show the picture" : "Read it in words"}">${title}</button>` : `<span>${title}</span>`}</h2>${side}</header>${body}</section>`;
  const spelled = (name, rows) => `<ul class="said">${rows.join("")}</ul><button type="button" class="button" id="picture-${name}" data-words="${name}">Show the picture</button>`;
  const counted = {done: "Delivered", ended: "All tasks finished, delivery not recorded", going: "Being worked on", held: "Needs a look", rest: "Not started"};

  function projects({total, rows}, to) {
    const left = total - rows.length;
    if (spoken.has("projects")) {
      const lines = rows.map((row) => `<li><a id="said-ring-${esc(row.name)}" ${to.project(row.name)}>${esc(row.name || "No project")}</a><span>${esc(row.text)}</span>${
        row.stuck && row.state !== "stuck" ? `<small>${row.stuck.toLocaleString()} stuck</small>` : ""}<small>${
        row.tally.map(([kind, count]) => `${counted[kind]}: ${count.toLocaleString()}`).join(" · ")}</small></li>`);
      if (left > 0) lines.push(`<li><a id="said-ring-more" ${to.projects}>${many(left, "more project")}</a></li>`);
      return tile("projects", "Projects", spelled("projects", lines), "wide");
    }
    const rings = rows.map((row) => `<li><a class="dial" id="ring-${esc(row.name)}" ${to.project(row.name)} title="${esc(row.name)}">${
      ring(row.marks, {name: row.name})}<b>${esc(row.name || "No project")}</b>${word(row.state, row.text)}</a></li>`);
    if (left > 0) rings.push(`<li><a class="dial" id="ring-more" ${to.projects}>${ring([], {text: "+" + left})}<b>More projects</b>${word("", "See them all")}</a></li>`);
    return tile("projects", "Projects", `<ul class="six">${rings.join("")}</ul>${ringKeys(rows)}`, "wide");
  }

  const yesNo = (question) => /^(should|can|could|is|are|do|does|did|may|shall|will|would|ok|okay)\b[^?？]*[?？]\s*$/i.test(question) && !/\bor\b/i.test(question);
  // Questions for the viewer, then stuck work. A press on Yes only fills in the answer, so nothing is sent by mistake.
  function questions(needs, stuck, {to, ask, open, total}) {
    const all = [...needs.map((row) => ({...row, needs: true})), ...stuck];
    if (!all.length) return "";
    const shown = open || all.length <= 4 ? all : all.slice(0, 3);
    const cards = shown.map((row, index) => {
      const who = row.needs ? nameOf(row.who[0]?.actor || row.who[0]?.user) || "Somebody" : "";
      const id = row.needs ? `${row.key}-${row.task}-${row.at}` : row.key;
      const actions = !row.needs ? `<a class="button" id="see-${esc(id)}" ${to.issue(row.key)}>See where</a>`
        : ask ? yesNo(row.question) ? `${ask(row, "yes-" + id, "Yes", "Yes")}${ask(row, "no-" + id, "No", "No")}${ask(row, "say-" + id, "Say more")}`
          : ask(row, "say-" + id) : "";
      return `<li class="question ${row.needs ? index % 2 ? "gold" : "rust" : "clay"}"><div class="side">${icon(row.needs ? "chat" : "alert")}<b>${
        row.needs ? `${esc(who)} ${/[?？]\s*$/.test(row.question) ? "asks" : "says"}${row.team ? " " + esc(nameOf(row.on)) : ""}` : "Stuck"}</b>${
        row.team ? "<small>For someone on the team</small>" : ""}</div><div class="words"><h3>${esc(row.needs ? row.question : row.text)}</h3>
        <a id="about-${esc(id)}" ${to.issue(row.key)}>${esc(row.title)}</a><p class="actions">${actions}</p></div></li>`;
    }).join("");
    const left = total - shown.length;
    const button = all.length > 4 ? `<button type="button" class="button" id="all-questions" aria-expanded="${open}">${
      open ? "Show fewer" : `${left.toLocaleString()} more to look at`}</button>` : "";
    const rest = open && total > all.length ? `<p>${total - all.length} more in Issues.</p>` : "";
    return `<section class="questions" data-tile="questions" aria-label="Questions and stuck work"><ul class="count-${Math.min(3, shown.length)}">${cards}</ul>${rest}${button}</section>`;
  }

  const said = {needs_you: "asks you", stuck: "got stuck", working: "is working", waiting: "is waiting", done: "", merged: ""};
  const alone = {needs_you: "Needs an answer", stuck: "Stuck", working: "Being worked on", waiting: "Waiting"};
  const markOf = {done: "done", merged: "done"};
  function feed({entries, working, more}, {to, when, day, shown = 12, title = "What’s happening", earlierLabel = "Show earlier"}) {
    if (!entries.length) return tile("feed", title, '<p class="none">Nothing was reported in this time.</p>', "feed");
    let last = "";
    let going = 0;
    const rows = entries.slice(0, shown).map((entry) => {
      const heading = day(entry.at) !== last && (last = day(entry.at)) ? `<li class="day">${esc(last)}</li>` : "";
      const everybody = entry.lines.flatMap((part) => part.who);
      // An assistant that worked for two people says for whom, so their lines stay apart.
      const called = (one) => {
        const name = one.actor || one.user;
        return one.user && one.user !== name && everybody.some((other) => (other.actor || other.user) === name && other.user !== one.user) ? `${nameOf(name)} for ${nameOf(one.user)}` : nameOf(name);
      };
      const lines = entry.lines.map((part) => {
        const who = [...new Set(part.who.map(called))].filter(Boolean).join(" and ");
        const asked = part.team ? "asks the team" : said[part.kind];
        const verb = who.includes(" and ") ? asked?.replace("is ", "are ").replace("asks", "ask") : asked;
        const line = part.done ? [who, part.done].filter(Boolean).join(": ") : who ? `${who} ${verb}` : alone[part.kind] || "";
        return `<small>${esc(line)}${entry.lines.length > 1 ? ` · ${part.untimed ? "time unknown" : esc(when(part.at))}` : ""}</small>`;
      }).join("") + (entry.others ? `<small>And ${entry.others.toLocaleString()} more</small>` : "");
      const rest = entry.kind === "working" && entry.lines.length === 1 && ++going === 4 && working
        ? `<li><a class="entry" id="feed-more-working" ${to.people}><span class="badge working">${mark("working")}</span><span><b>${working.toLocaleString()} more being worked on</b></span></a></li>` : "";
      // Work that no issue claims has nowhere to lead.
      const [element, opens] = entry.key ? ["a", `id="feed-${esc(entry.key)}" ${to.issue(entry.key)}`] : ["div", 'id="feed-unlinked"'];
      return `${heading}<li><${element} class="entry" ${opens} title="${esc([entry.title, entry.text].filter(Boolean).join(": "))}">
        <span class="badge ${entry.kind}">${mark(markOf[entry.kind] || entry.kind)}</span><span><b>${esc(entry.title)}</b>${lines}</span>
        ${entry.untimed ? "<span>Time unknown</span>" : `<time datetime="${new Date(entry.at * 1000).toISOString()}">${esc(when(entry.at))}</time>`}</${element}></li>${rest}`;
    }).join("");
    const earlier = entries.length > shown ? `<button type="button" class="button" id="feed-earlier">${earlierLabel}</button>`
      : more ? `<p class="none">${many(more, "earlier update")}. Choose a shorter time to see them.</p>` : "";
    return tile("feed", title, `<ol>${rows}</ol>${earlier}`, "feed");
  }

  const pattern = '<svg class="patterns" aria-hidden="true"><defs><pattern id="hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect class="gap" width="8" height="8"/><rect class="stroke" width="3.500" height="8"/></pattern></defs></svg>';
  const key = (kind, text) => `<span><svg class="piece" viewBox="0 0 24 15" aria-hidden="true"><rect class="block ${kind}" x="1" y="1" width="22" height="13" rx="5"/></svg>${text}</span>`;
  const pieceKeys = `<p class="keys">${key("worked", "Worked")}${key("working", "Going now")}${key("failed", "Failed")}${key("waiting", "Asked and waiting")}</p>`;
  const kinds = {worked: "worked", working: "working now", failed: "failed", waiting: "waiting for an answer"};
  // Each person's hours on one clock, with Now on the right.
  function people({since, total, rows}, {to, now, hour, time, title = "Who’s on what", all = true}) {
    if (!rows.length) return "";
    const span = now - since;
    const spot = (at) => 100 * Math.min(1, Math.max(0, (at - since) / span));
    const firsts = rows.map((row) => nameOf(row.name).split(" ")[0]);
    const short = (name) => {
      const [first, ...rest] = name.split(" ");
      return !rest.length || firsts.filter((one) => one === first).length < 2 ? first : `${first} ${rest.at(-1)[0]}.`;
    };
    const doingOf = (row) => row.working ? row.with ? "with " + row.with : "working" : "not on now";
    const told = (block) => `${block.title}: ${block.text}, ${kinds[block.kind]}, ${time(block.start)} to ${block.end === null ? "now" : time(block.end)}`;
    const seeAll = all && total > rows.length ? `<a class="button" id="all-people" ${to.people}>See all ${total.toLocaleString()} people</a>` : "";
    if (spoken.has("people")) {
      const lines = rows.map((row) => `<li>${to.person ? `<a id="said-lane-${esc(row.name)}" ${to.person(row.name)}>${esc(nameOf(row.name))}</a>` : `<b>${esc(nameOf(row.name))}</b>`}<small>${esc(doingOf(row))}</small><ul>${
        row.blocks.map((block) => `<li><a id="said-${esc(row.name)}-${esc(block.key)}-${Math.round(block.start)}-${block.kind}" ${to.issue(block.key)}>${esc(told(block))}</a></li>`).join("")}</ul></li>`);
      return tile("people", title, spelled("people", lines) + seeAll, "wide");
    }
    // Two people who would be called the same are named in full.
    const labels = rows.map((row) => short(nameOf(row.name)));
    const lanes = rows.map((row, index) => {
      const doing = doingOf(row);
      const label = labels.indexOf(labels[index]) === labels.lastIndexOf(labels[index]) ? labels[index] : nameOf(row.name);
      const blocks = row.blocks.map((block) => {
        const left = spot(block.start);
        const width = Math.max(1, spot(block.end ?? now) - left);
        const words = told(block);
        return `<a id="block-${esc(row.name)}-${esc(block.key)}-${Math.round(block.start)}-${block.kind}" ${to.issue(block.key)} aria-label="${esc(words)}"><title>${esc(words)}</title><rect class="block ${block.kind}" x="${
          Math.min(99, left).toFixed(2)}%" y="10" width="${width.toFixed(2)}%" height="28" rx="8"/></a>`;
      }).join("");
      const who = `${face(nameOf(row.name))}<span><b>${esc(label)}</b><small>${esc(doing)}</small></span>`;
      const link = to.person?.(row.name);
      return `<li>${link ? `<a class="who" id="lane-${esc(row.name)}" ${link} title="${esc(row.name)}">${who}</a>` : `<span class="who" tabindex="0" title="${esc(row.name)}">${who}</span>`}
        <svg class="lane"><line x1="0" x2="100%" y1="24" y2="24"/>${blocks}<line class="present" x1="100%" x2="100%" y1="0" y2="48"/></svg></li>`;
    }).join("");
    const ticks = [0, 1, 2].map((part) => since + part * span / 3);
    const clock = `<svg class="clock" aria-hidden="true">${ticks.map((at, index) => `<text x="${spot(at).toFixed(2)}%" y="16"${index ? ' class="mid" text-anchor="middle"' : ""}>${esc(hour(at))}</text>`).join("")}
      <text class="present" x="100%" y="16" text-anchor="end">Now</text></svg>`;
    return tile("people", title, `${pattern}<ul class="lanes">${lanes}</ul>${clock}${pieceKeys}${seeAll}`, "wide");
  }

  function finished({total, bins: all, step, unknown = 0}, {label, hour, day, to}) {
    // Empty hours before the first finished task say nothing. The heading names the whole period.
    const bins = all.slice(Math.max(0, all.findIndex((bin) => bin.count)));
    const top = Math.max(3, ...bins.map((bin) => bin.count));
    const bars = bins.map((bin, index) => {
      const last = index === bins.length - 1;
      const name = last ? step >= 86400 ? "Today" : "Now" : step >= 86400 ? day(bin.at) : hour(bin.at);
      const height = bin.count ? Math.max(9, 100 * bin.count / top) : 4;
      const inside = `<b>${bin.count ? bin.count.toLocaleString() : ""}</b><svg aria-hidden="true"><rect y="${(100 - height).toFixed(1)}" width="100%" height="${(height + 8).toFixed(1)}" rx="7"/></svg><small>${esc(name)}</small>`;
      const link = bin.count && to.finished?.(bin.at, last ? null : bin.at + step, name);
      const words = `${many(bin.count, "task")} finished, ${name}`;
      return `<li class="${last ? "last" : ""} ${bin.count ? "" : "zero"}">${link ? `<a id="bar-${bin.at}" ${link} aria-label="${esc(words)}">${inside}</a>` : `<div role="img" aria-label="${esc(words)}">${inside}</div>`}</li>`;
    }).join("");
    // A task with no known time is not claimed for the period. It gets its own count beside the total.
    const known = total - unknown;
    const chart = known ? `<ul class="bars ${bins.length > 5 ? "lots" : ""} ${top > 99 ? "big" : ""}">${bars}</ul>` : "";
    const missing = known && unknown ? `<p class="keys">${unknown.toLocaleString()} more with no known time</p>` : "";
    const heading = known ? `${many(known, "task")} finished ${esc(label)}` : `${many(unknown, "task")} finished, time unknown`;
    return tile("finished", `${icon("moon")}${heading}`, chart + missing, "wide dark");
  }

  const stops = {draft: "branch", review: "search", approved: "check", merged: "flag"};
  function pulls(stages, {to}) {
    const most = Math.max(...stages.map((stage) => stage.count));
    if (!most) return "";
    if (spoken.has("pulls")) {
      const lines = stages.map((stage) => {
        const text = `${stage.label}: ${many(stage.count, "pull request")}${stage.asked ? `, changes asked for on ${stage.asked.toLocaleString()}` : ""}`;
        const link = stage.count && to.pulls?.(stage.stage);
        return `<li>${link ? `<a id="said-stage-${stage.stage}" ${link}>${esc(text)}</a>` : `<span>${esc(text)}</span>`}</li>`;
      });
      return tile("pulls", "Pull requests", spelled("pulls", lines));
    }
    const each = most <= 12 ? 1 : Math.ceil(most / 12);
    const columns = stages.map((stage) => {
      const blocks = Math.ceil(stage.count / each);
      const asked = Math.min(blocks, Math.ceil(stage.asked / each));
      const inside = `<b>${stage.count.toLocaleString()}</b><span class="stack ${most <= 6 ? "few" : ""}">${
        Array.from({length: blocks}, (_, index) => `<i class="${index < asked ? "asked" : ""}"></i>`).join("")}</span><span class="stop">${icon(stops[stage.stage])}</span><small>${esc(stage.label)}</small>`;
      const link = stage.count && to.pulls?.(stage.stage);
      return `<li>${link ? `<a id="stage-${stage.stage}" ${link}>${inside}</a>` : `<div>${inside}</div>`}</li>`;
    }).join("");
    const asked = stages.some((stage) => stage.asked);
    const keys = each > 1 || asked ? `<p class="keys">${each > 1 ? `<span>One block is about ${each}</span>` : ""}${asked ? '<span><i class="swatch"></i>Changes asked for</span>' : ""}</p>` : "";
    return tile("pulls", "Pull requests", `<ul class="road">${columns}</ul>${keys}`);
  }

  const arc = (percent, text) => `<svg class="gauge" viewBox="0 0 150 80" aria-hidden="true">${[66, 50, 34].map((radius, index) => {
    const path = `d="M${75 - radius} 76a${radius} ${radius} 0 0 1 ${2 * radius} 0" pathLength="100"`;
    return `<path class="track" ${path}/>${percent ? `<path class="arc-${index}" ${path} stroke-dasharray="${percent} 200"/>` : ""}`;
  }).join("")}<text x="75" y="76">${esc(text)}</text></svg>`;
  function goals(rows, total, {to, day, title, projects: named = true, open = false, note = ""}) {
    if (!rows.length) return note && tile("goals", title, `<p class="none">${esc(note)}</p>`);
    const shown = open ? rows : rows.slice(0, 3);
    const items = shown.map((goal) => {
      const review = goal.percent === null && goal.total;
      const text = goal.percent === null ? goal.total ? "Review" : "0%" : goal.percent + "%";
      const second = [named ? goal.project : "", !goal.total ? "no tasks yet" : review ? "the plan needs a review" : goal.blocked ? `${goal.blocked} stuck` : goal.left ? many(goal.left, "task") + " left" : "all tasks done",
        goal.due ? "due " + day(goal.due) : ""].filter(Boolean).join(", ");
      return `<li><a class="aim" id="goal-${esc(goal.project)}-${esc(goal.id)}" ${to.goal(goal.project, goal.id)} title="${esc(goal.name)}">${arc(goal.percent || 0, text)}<b>${esc(goal.name)}</b><small>${esc(second)}</small></a></li>`;
    }).join("");
    const button = rows.length > 3 ? `<button type="button" class="button" id="all-goals" aria-expanded="${open}">${open ? "Show fewer" : `Show ${rows.length < total ? rows.length + " of " + total : "all " + total}`}</button>` : "";
    return tile("goals", title, `<ul class="goals">${items}</ul>${button}${note ? `<p class="none">${esc(note)}</p>` : ""}`);
  }

  // One ring for each project or person on a list page.
  const dial = (row, link, {person = false, state = row.state} = {}) => `<li><a class="dial" id="ring-${esc(row.name)}" ${link} title="${esc([row.name, row.text].filter(Boolean).join(": "))}">${
    ring(row.marks, {name: row.name, person, text: person ? initials(row.name) : ""})}<b>${esc(row.name || "No project")}</b>${word(state, row.say)}</a></li>`;
  // The key names only the marks that the rings beside it use. A ring with no marks draws one for not started.
  function ringKeys(rows) {
    const used = new Set(rows.flatMap((row) => row.marks.length ? row.marks : ["rest"]));
    return `<p class="keys">${Object.entries(counted).filter(([kind]) => used.has(kind)).map(([kind, text]) =>
      `<span><svg class="sample" viewBox="0 0 30 20" aria-hidden="true"><rect width="30" height="20" rx="6"/><path class="${kind}" d="M6 10h18"/>${
        kind === "ended" ? '<path class="ended-gap" d="M6 10h18"/>' : ""}</svg>${text}</span>`).join("")}</p>`;
  }

  // One issue as a strip with a block for each task.
  const blockNames = {done: "done", going: "going now", held: "failed", asked: "asked and waiting", quiet: "no news", rest: "not started"};
  function strip(row, link, {tags = "", facts = []} = {}) {
    const blocks = row.blocks.map(([kind, name]) => `<i class="${kind}"${name ? ` title="${esc(`${name}, ${blockNames[kind]}`)}"` : ""}></i>`).join("");
    return `<li${row.state === "needs_you" ? ' class="needs"' : ""}><a class="strip" id="strip-${esc(row.key)}" ${link} title="${esc([row.title, row.text].filter(Boolean).join(": "))}"><span class="top">${row.owner ? face(row.owner) : ""}<b>${esc(row.title)}</b></span>
      <span class="blocks" role="img" aria-label="${row.total ? `${row.done} of ${many(row.total, "task")} done` : "No tasks yet"}">${blocks}</span>
      <span class="stand">${word(row.state, row.label)}${tags}<small>${esc([...facts, row.total ? `${row.done} of ${row.total}` : "No tasks yet"].join(", "))}</small></span></a></li>`;
  }
  // One issue across the line: what is done ends at it, what is left starts from it.
  function issueRow(row, link, {tags = "", facts = []} = {}) {
    const blocks = (kinds) => kinds.map(([kind, name]) => `<i class="${kind}"${name ? ` title="${esc(`${name}, ${blockNames[kind]}`)}"` : ""}></i>`).join("");
    const done = row.blocks.filter(([kind]) => kind === "done");
    const left = row.total - row.done;
    const facted = [nameOf(row.owner), row.total ? `${row.done} of ${many(row.total, "task")}` : "No tasks yet", ...facts].filter(Boolean);
    return `<li><a class="r issue" id="strip-${esc(row.key)}" ${link} title="${esc([row.title, row.text].filter(Boolean).join(": "))}">
      <span class="p"><span class="what"><b>${esc(row.title)}</b><small>${word(row.state, row.label)}${tags}<span>${esc(facted.join(" · "))}</span></small></span>
      <span class="blocks did" aria-hidden="true">${blocks(done)}</span></span>
      <span class="f"><span class="blocks" role="img" aria-label="${left ? many(left, "task") + " left" : "Nothing left"}">${blocks(row.blocks.filter(([kind]) => kind !== "done"))}</span></span></a></li>`;
  }
  // The key names only the marks that the issues beside it use, like the key of the rings.
  function stripKeys(rows) {
    const used = new Set(rows.flatMap((row) => row.blocks.map(([kind]) => kind)));
    const keys = Object.entries(blockNames).filter(([kind]) => used.has(kind));
    return keys.length ? `<p class="keys blocks">${keys.map(([kind, text]) =>
      `<span><i class="${kind}"></i>${kind === "done" ? "Task done" : text[0].toUpperCase() + text.slice(1)}</span>`).join("")}</p>` : "";
  }

  // One issue on a clock: who did each task, when, for how long and what stopped it.
  function steps(tasks, now, {span, when}) {
    const starts = tasks.map((task) => task.start).filter(Boolean);
    const first = starts.length ? Math.min(...starts) : now;
    const over = starts.length && tasks.every((task) => task.state === "done");
    const last = over ? Math.max(...tasks.map((task) => task.stop)) : now;
    const range = Math.max(60, last - first);
    const spot = (at) => 100 * Math.min(1, Math.max(0, (at - first) / range));
    const piece = (kind, from, to) => {
      const width = Math.max(1.5, spot(to) - spot(from));
      return `<rect class="block ${kind}" x="${Math.min(100 - width, spot(from)).toFixed(2)}%" y="10" width="${width.toFixed(2)}%" height="28" rx="8"/>`;
    };
    const rows = tasks.map((task) => {
      const kind = {working: "working", stuck: "failed"}[task.state] || "worked";
      const drawn = task.start ? piece(kind, task.start, task.stop) + task.waits.map(([from, to]) => piece("waiting over", from, to ?? now)).join("") : "";
      const names = [...new Set([task.user, task.actor].filter(Boolean).map(nameOf))];
      // The bar holds everybody's time on the task, so a handoff names who had it first.
      const before = (task.before || []).map((one) => [...new Set([one.user, one.actor].filter(Boolean).map(nameOf))].join(" with "));
      const who = [names.join(" with ") || "Nobody yet", ...(before.length ? [`after ${before.join(" and ")}`] : [])].join(", ");
      const facts = [task.state === "done" && task.stop ? when(task.stop) : "",
        task.seconds === null ? "time unknown" : task.seconds >= 60 ? (task.state === "done" ? "took " : "worked ") + span(task.seconds) : ""];
      return `<li class="step" data-focus-task="${task.id}" data-state="${task.state}" tabindex="-1"><span class="who">${names.length ? face(names[0]) : '<span class="face nobody" aria-hidden="true"></span>'}<span><b title="${esc(task.name)}">${esc(task.name)}</b><small>${
        esc(who)}</small></span></span>
        <svg class="lane" aria-hidden="true"><line x1="0" x2="100%" y1="24" y2="24"/>${drawn}</svg>
        <span class="stand">${word(task.state, task.label)}<small>${esc(facts.filter(Boolean).join(", "))}</small></span>${
        task.note || task.action ? `<div class="note">${task.note ? `<p>${esc(task.note)}</p>` : ""}${task.action || ""}</div>` : ""}</li>`;
    }).join("");
    const clock = starts.length ? `<svg class="clock" aria-hidden="true"><text x="0" y="16">${esc(when(first))}</text><text class="present" x="100%" y="16" text-anchor="end">${over ? esc(when(last)) : "Now"}</text></svg>` : "";
    return `${pattern}<ul class="steps">${rows}</ul>${clock}${starts.length ? pieceKeys : ""}`;
  }

  // Where one pull request is on its way in.
  function way(pull, link) {
    // The server places each one, with the same rule as the chart of every stage.
    const at = {draft: 0, review: 1, approved: 2, merged: 3}[pull.place] ?? -1;
    const names = ["Draft", pull.asked ? "Changes asked for" : "In review", "Approved", "Merged"];
    const line = at < 0 ? "<p>Closed without a merge</p>" : `<ol class="way">${Object.values(stops).map((name, index) =>
      `<li class="${index < at ? "past" : index === at ? "here" : ""}"${index === at ? ' aria-current="step"' : ""}><span class="stop">${icon(index < at ? "check" : name)}</span><small>${names[index]}</small></li>`).join("")}</ol>`;
    return `<li><h3>${link}</h3>${line}</li>`;
  }

  // Doors to the other pages: a picture, a name and one line.
  const doors = (rows) => `<ul class="doors">${rows.map(({id, picture, title, line, attributes = ""}) =>
    `<li><button type="button" id="${id}" ${attributes}><span class="plate">${icon(picture)}</span><span><b>${title}</b><small>${line}</small></span></button></li>`).join("")}</ul>`;

  // The pictures sit beside the feed, or in one stack on a narrow screen. The document is written in the order
  // that each layout shows, so a keyboard walks it the way it reads. What just happened comes second there.
  const narrow = window.matchMedia("(max-width: 1180px)");
  function columns(first, rest, feed) {
    const both = Boolean(feed && (first || rest));
    if (both && narrow.matches) return `<div class="spread stacked">${first}${feed}${rest}</div>`;
    return `<div class="spread${both ? "" : " one"}"><div class="tiles">${first}${rest}</div>${feed}</div>`;
  }
  window.pictures = {arc, columns, dial, doors, face, feed, finished, fold, goals, icon, mark, narrow, issueRow, people, projects, pulls, questions, ring, ringKeys, steps, strip, stripKeys, tile, toggle, way, word, words};
}
