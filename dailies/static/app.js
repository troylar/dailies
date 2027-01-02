"use strict";
const $ = (selector) => document.querySelector(selector);
const protectedWorkspace = document.documentElement.hasAttribute("data-protected");
const appearance = $("#appearance");
const themes = ["system", "light", "dark"];
// Simple or Full, shared with the Now page.
let detail = "simple";
try {
  if (localStorage.getItem("dailies.now.detail") === "full") detail = "full";
} catch (_) {
  // The switch still works when preferences can't be stored.
}
// Name the page on screen. One view can hold a list, or one thing in Simple or Full.
function pageName() {
  if (view === "portfolio") return !projectName ? "projects" : full() ? "portfolio" : expanded ? "milestone" : "project";
  return view === "work" && !selected ? "issues" : view;
}
// A link to a milestone's task, a release or a tab asks for something that only Full shows.
function full() {
  return detail === "full" || (view === "work" ? tab !== "Tasks" : expanded === "unassigned" || Boolean(expanded && (taskIssue || issueAnchor)) || roadmapScope().size > 0);
}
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
  saveSetting("appearance");
});
const paths = {
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  sort: "M3 6h11M3 11h8M3 16h5M18 5v14m-4-4 4 4 4-4",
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
  pin: "M8 4h8l-2 5 3 4v2H7v-2l3-4-2-5Zm4 11v6",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 6v6l4 2",
  check: "m5 12 5 5L20 7",
  play: "M7 4v16l12-8Z",
  plus: "M4 12h16M12 4v16",
  stage: "M5 21V4q3-2 7 0t8 0v10q-4 2-8 0t-7 0",
  pr: "M7 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM7 19a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM21 19a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM5 7v10M19 17V9q0-4-4-4h-4m3-3-3 3 3 3",
  pulse: "M2 12h5l3-8 4 16 3-8h5",
  note: "M4 4h16v13H9l-5 4ZM8 9h8M8 13h4",
  alert: "M12 5v9m0 4v1",
  copy: "M8 8h12v13H8zM16 5V3H3v13h2",
  news: "M3 10v4h4l12 5V5L7 10H3Zm4 0v4m-2 0 2 6h3l-2-6m14-5v6",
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
const watched = new Set(protectedWorkspace ? [] : route.getAll("watch").filter(Boolean).slice(0,25));
let tourIndex = chapters.findIndex((item) => item.id === route.get("tour"));
const validViews = ["portfolio", "people", "more", "work", "briefing", "activity", "forecast", "team", "person", "pulls", "finished"];
// The pages behind a press on a picture, with the choices that their addresses keep.
const drills = {person: ["name"], pulls: ["stage", "since"], finished: ["from", "to"]};
const drillPages = [...Object.keys(drills), "milestone"];
let view = validViews.includes(route.get("view")) ? route.get("view") : route.has("issue") ? "work" : "portfolio";
const statusLabels={planning:"Planning",ready:"Ready",active:"Working",blocked:"Stuck",waiting:"Waiting",paused:"Paused",stale:"Stale","workflow-pending":"Workflow pending","delivery-pending":"Delivery pending","tasks-done":"Tasks done",delivered:"Delivered"};
// Stored names stay the same. The screen says them in the words that the sister tools use.
const words={"in progress":"Working",active:"Working",running:"Working",blocked:"Stuck",todo:"Not started","delivery pending":"Delivery pending"};
function word(status) {
  const text=String(status ?? "");
  return words[text.toLowerCase()] || text.charAt(0).toUpperCase()+text.slice(1);
}
const progressStates=["active","workflow-pending","delivery-pending"];
const statusGroups={open:Object.keys(statusLabels).filter(s=>s!=="delivered"),"in-progress":progressStates,done:["delivered"]};
const deliveryLabels = { unknown: "No stages", pending: "Pending", delivered: "Delivered" };
let deliveryFilter = Object.hasOwn(deliveryLabels, route.get("delivery")) ? route.get("delivery") : "";
let issueStatuses=[...new Set((route.get("status")||"").split(",").filter(s=>Object.hasOwn(statusLabels,s)||Object.hasOwn(statusGroups,s)))];
function showStatuses(){
  const current=$("#current-status");
  current.hidden=pageName()!=="issues" || !(deliveryFilter || issueStatuses.length);
  const statuses=issueStatuses.map(s=>statusLabels[s]||({open:"Open","in-progress":"Working",done:"Done"})[s]).join(", ");
  const label=[statuses,deliveryFilter && "Delivery · "+deliveryLabels[deliveryFilter]].filter(Boolean).join(" · ");
  current.textContent=label+" ×";
  current.setAttribute("aria-label","Clear status filter: "+label);
}
function resetIssueFilters(){
  issueStatuses=[];
  deliveryFilter="";
  shown="";
  pageOpens.clear();
}
function applyStatuses(states, delivery=""){
  deliveryFilter=delivery;
  issueStatuses=states;
  setSelection("");
  showStatuses();
  filter();
}
function pickStatuses(){
  // Native close restores focus before the queued close event runs.
  const previous=$("#status-dialog");
  if(previous?.open) return;
  if(previous) previous.onclose();
  const dialog=document.createElement("dialog");
  dialog.id="status-dialog";
  dialog.setAttribute("aria-labelledby","status-title");
  const chosen=new Set(issueStatuses.flatMap(s=>statusGroups[s]||[s]));
  dialog.innerHTML=`<form method="dialog">
    <h2 id="status-title">Filter by status</h2>
    <p>Show any selected status. Done means delivered. An issue with all tasks done can still be awaiting release.</p>
    <div class="status-picks"><button type="button" class="text-action" data-open-only>All except delivered</button>
      <button type="button" class="text-action" data-reset>Clear</button></div>
    <div class="state-grid">${Object.entries(statusLabels).map(([key,label])=>`<label><input type="checkbox" value="${key}" ${chosen.has(key)?"checked":""}>${label}</label>`).join("")}</div>
    <label class="delivery-filter">Delivery
      <select id="delivery-filter" aria-describedby="delivery-hint">
        <option value="">Any delivery</option>
        ${Object.entries(deliveryLabels).map(([key,label])=>`<option value="${key}">${label}</option>`).join("")}
      </select>
    </label>
    <p id="delivery-hint"></p>
    <div class="status-picks"><button value="cancel">Cancel</button><button value="apply">Apply filters</button></div></form>`;
  const delivery = dialog.querySelector("#delivery-filter");
  const hints = {
    "": "Choose a delivery filter to narrow the selected statuses.",
    unknown: "No stages recorded. You can’t tell whether these issues shipped.",
    pending: "Stages are recorded, but delivery is still open.",
    delivered: "Only issues recorded as delivered."
  };
  function setDelivery(value) {
    delivery.value=value;
    dialog.querySelector("#delivery-hint").textContent=hints[value];
  }
  setDelivery(deliveryFilter);
  delivery.onchange=()=>setDelivery(delivery.value);
  const boxes=[...dialog.querySelectorAll("input")];
  dialog.querySelector("[data-open-only]").onclick=()=>boxes.forEach(b=>b.checked=b.value!=="delivered");
  dialog.querySelector("[data-reset]").onclick=()=>{ boxes.forEach(b=>b.checked=false); setDelivery(""); };
  dialog.onclose=()=>{
    dialog.onclose=null;
    dialog.remove();
    if(dialog.returnValue==="apply"){
      const selected=boxes.filter(b=>b.checked).map(b=>b.value);
      const group=Object.keys(statusGroups).find(k=>statusGroups[k].join()===selected.join());
      applyStatuses(group?[group]:selected.length===boxes.length?[]:selected, delivery.value);
    }
  };
  document.body.append(dialog);
  dialog.showModal();
}
// Which group of a list page to show, or which kind on People. An older link can ask for "mine".
let shown = route.get("show") || (route.get("mine")==="1" ? "needs_you" : "");
let projectName = route.get("project") || "";
const releaseScopes = new Map();
if (projectName && !protectedWorkspace) releaseScopes.set(projectName, new Set(route.getAll("release").filter(Boolean)));
const releaseDrills = new Map();
const remainingRoute = route.get("releaseRemaining") === "1";
if (projectName && !protectedWorkspace && roadmapScope().size &&
    (remainingRoute || Object.hasOwn(deliveryLabels, route.get("releaseDelivery")))) {
  const page = Number(route.get("releasePage"));
  releaseDrills.set(projectName, {filter:remainingRoute ? "remaining" : route.get("releaseDelivery"), page:Number.isSafeInteger(page) && page>0 ? page : 1});
}
function appendReleaseScope(params) {
  roadmapScope().forEach(id => params.append("release", id));
  const drill = releaseDrills.get(projectName);
  if (drill && roadmapScope().size) {
    if (drill.filter === "remaining") params.set("releaseRemaining", "1");
    else params.set("releaseDelivery", drill.filter);
    if (drill.page > 1) params.set("releasePage", drill.page);
  }
}
function roadmapScope() {
  if (!releaseScopes.has(projectName)) releaseScopes.set(projectName, new Set());
  return releaseScopes.get(projectName);
}
let selected = route.get("issue") || "";
let expanded = route.get("milestone") || "";
let drill = Object.fromEntries((drills[view] || []).filter((name) => route.get(name)).map((name) => [name, route.get(name)]));
let taskIssue = route.get("taskIssue") || "";
let issueAnchor = route.get("issueAnchor") || "";
let taskPage = /^\d{1,7}$/.test(route.get("taskPage")) ? Number(route.get("taskPage")) : 0;
let activityHours = 1;
let activityLane = "";
let forecastHypothetical = false;
const milestoneFolded = new Set();
let localDecision = route.get("decision") || "";
const finder = document.createElement("dialog");
finder.id = "finder";
finder.setAttribute("aria-labelledby","find-title");
document.body.append(finder);
async function openThread(key, message="", anchor={}, page=null) {
  if (window.dailiesSnapshot || !data || data.demo || $("dialog[open]")) return;
  const dialog=document.createElement("dialog");
  dialog.id="discussion";
  dialog.setAttribute("aria-labelledby","discussion-title");
  document.body.append(dialog);
  dialog.innerHTML='<button class="text-action" data-close>Close</button><h2 id="discussion-title">Discussions</h2><div role="status">Loading…</div><section></section>';
  const notice=dialog.querySelector("[role=status]");
  dialog.onclose=()=>dialog.remove();
  dialog.querySelector("[data-close]").onclick=()=>dialog.close();
  dialog.showModal();
  const params=new URLSearchParams({view:"thread"});
  if(key) params.set("key",key);
  if(message) params.set("message",message);
  if(page) params.set("page",page);
  try {
    const response=await fetch("/api/work?"+params,{headers:{"X-Dailies":"1"}});
    if(!response.ok) throw new Error();
    const report=await response.json();
    if(!dialog.open) return;
    key=report.key;
    const root=report.thread;
    const canPost=data.editable && !root?.closed;
    const action=(op,label)=>`<button class="text-action" data-op="${op}">${label}</button>`;
    const locationLabel=item=>item.task?"Task #"+item.task:item.file?"File revision "+item.file:"Issue";
    const list=dialog.querySelector("section");
    dialog.querySelector("h2").textContent=root?.title||"Discussions · "+key;
    notice.textContent="";
    list.innerHTML=`
      ${root?`<button data-open="" class="text-action">← All discussions</button>
        <p>${esc(key)} · ${esc(locationLabel(root))} · ${root.closed?"Resolved":"Open"} · ${root.replies} ${root.replies===1?"reply":"replies"} · ${esc(root.subscription==="reset"?"Default":root.subscription)}</p>
        ${data.editable?(root.closed?action("reopen","Reopen"):action("resolve","Resolve"))+action("follow","Follow")+action("mute","Mute")+action("reset","Reset"):""}`:""}
      ${!data.editable?"<p>Read only · Start <code>dailies web --edit</code> to post locally.</p>":""}
      ${report.items.map(m=>`<article ${m.id===message?'class="focused"':""}>
        ${root?"":`<button class="text-action" data-open="${esc(m.id)}">${esc(m.title)}</button><small>${esc(locationLabel(m))} · ${m.closed?"Resolved":"Open"} · ${m.replies} ${m.replies===1?"reply":"replies"}</small>`}
        <small>${esc(m.author)} · ${instant(m.at)} · ${esc(m.origin||"Local")}</small>
        ${m.parent?`<button class="text-action" data-open="${esc(m.parent)}">In reply to ↗</button>`:""}
        <p class="discussion-body">${esc(m.text)}</p>
        ${m.correction?`<small>v${m.revision} · Corrected by ${esc(m.correction.author)} · ${instant(m.correction.at)} · ${esc(m.correction.reason)}</small>`:""}
        ${data.editable?`<details><summary>Correct message</summary><form data-correct="${esc(m.id)}">
          <label>Message<textarea name="body" maxlength="2000" rows="3" required>
${esc(m.text)}</textarea></label>
          <label>Reason<input name="reason" maxlength="300" required></label>
          <small>Earlier versions stay in local history.</small><button type="submit">Save correction</button>
        </form></details>`:""}
        <button class="text-action" data-copy="${esc(m.link)}">Copy local link</button>
        ${root && canPost?`<button class="text-action" data-reply="${esc(m.id)}">Reply</button>`:""}
      </article>`).join("") || "<p>No discussions yet.</p>"}
      ${report.page>1?`<button data-page="${report.page-1}">Previous</button>`:""}
      ${report.more?`<button data-page="${report.page+1}">Next</button>`:""}
      ${canPost?`<form><strong>${root?"Reply to thread":"New discussion · "+esc(locationLabel(anchor))}</strong>
        ${root?"":'<label>Subject<input name="subject" required maxlength="150"></label>'}
        <label>Message<textarea name="body" required maxlength="2000" rows="3"></textarea></label>
        <button type="submit">Post locally</button></form>`:""}`;
    let target=root?.id;
    const form=list.querySelector(":scope > form");
    for(const revisionForm of list.querySelectorAll("[data-correct]")) {
      revisionForm.onsubmit=event=>{
        event.preventDefault();
        const m=report.items.find(item=>item.id===revisionForm.dataset.correct);
        send({op:"correct",target:m.id,revision:m.revision,text:revisionForm.elements.body.value,reason:revisionForm.elements.reason.value});
      };
    }
    const reload=(id,p=null)=>{dialog.close();openThread(key,id,{},p);};
    async function send(payload) {
      if(dialog.hasAttribute("aria-busy")) return;
      dialog.setAttribute("aria-busy","true");
      try {
        const res=await fetch("/api/thread",{method:"POST",headers:{"Content-Type":"application/json","X-Dailies":"1"},body:JSON.stringify({key,...payload})});
        const result=await res.json();
        if(!res.ok) throw new Error(result.error);
        if(dialog.open) reload(result.message);
      } catch(error) {
        notice.textContent=error.message;
        notice.scrollIntoView();
      } finally { dialog.removeAttribute("aria-busy"); }
    }
    list.onclick=async event=>{
      const d=event.target.closest("button")?.dataset;
      if(!d) return;
      if(d.open!==undefined) reload(d.open);
      if(d.page) reload(message,Number(d.page));
      if(d.op) send({op:d.op,target:root.id});
      if(d.reply) {
        target=d.reply;
        form.querySelector("strong").textContent="Reply to "+report.items.find(m=>m.id===target).text.slice(0,90);
        form.elements.body.focus();
      }
      if(d.copy) {
        const url=new URL(d.copy,location.origin+location.pathname).href;
        try { await navigator.clipboard.writeText(url); event.target.textContent="Copied"; }
        catch { notice.textContent=url; }
      }
    };
    if(form) {
      const request_id=crypto.randomUUID();
      form.onsubmit=event=>{
        event.preventDefault();
        send({op:root?"reply":"new",target:target||form.elements.subject.value,text:form.elements.body.value,request_id,...anchor});
      };
    }
    list.querySelector(".focused")?.scrollIntoView({block:"center"});
  } catch { notice.textContent="Discussion unavailable on this device."; }
}

function openFinder(key="", decision="") {
  if (window.dailiesSnapshot || !data || data.demo || $("dialog[open]")) return;
  const scope = key || view === "team" ? "" : projectName;
  finder.innerHTML = `<button class="text-action" id="close-finder">Close</button>
    <h2 id="find-title">${key ? "Decisions · "+esc(key) : "Search local work"}</h2>
    ${key ? "" : '<input type="search" aria-label="Search local work" autocomplete="off" placeholder="Issue, person, reference or decision…">'}
    <p role="status"></p><section></section>
    <div class="pager"><button id="earlier-results">Previous</button><button id="later-results">Next</button></div>`;
  const input = finder.querySelector("input"), results = finder.querySelector("section");
  const status = finder.querySelector("[role=status]");
  const earlier = $("#earlier-results"), later = $("#later-results");
  const opener = document.activeElement;
  let job, delay, index=0;
  function clear() {
    job?.abort();
    clearTimeout(delay);
    results.replaceChildren();
    earlier.disabled = later.disabled = true;
  }
  async function lookup() {
    const term = input?.value.trim() || "";
    if (!key && !term) {
      clear();
      status.textContent = scope ? "Searching within "+scope : "Search all local projects";
      return;
    }
    job?.abort();
    const current = job = new AbortController();
    const params = new URLSearchParams({view:"lookup",key,decision,q:term,project:scope,page:index});
    try {
      const r = await fetch("/api/work?"+params,{headers:{"X-Dailies":"1"},signal:current.signal});
      if (!r.ok) throw new Error();
      const {items,more} = await r.json();
      if (current.signal.aborted || !finder.open) return;
      status.textContent = (scope ? scope+" · " : "") + (items.length ? "Page "+(index+1) : "No matching local records");
      const html = items.map(row => {
        const ref = id => "#" + new URLSearchParams({view:"work",issue:row.key,decision:id});
        const state = !row.id ? "Issue" : row.text === null ? "Withdrawn" : row.replacement ? "Superseded" : "Decision";
        return `<article>
          <small>${esc(row.project)} / ${esc(row.key)} · ${state} · ${esc(when(row.at))}</small>
          <a href="${esc(row.link)}">${esc(row.text ?? "Decision text withdrawn")}</a>
          ${row.id ? `<small>${esc(row.actor)} · ${esc(row.origin || "Unknown source")}</small>` : ""}
          ${row.previous ? `<a href="${esc(ref(row.previous))}">Earlier decision</a>` : ""}
          ${row.replacement ? `<a href="${esc(ref(row.replacement))}">Replacement decision</a>` : ""}
          ${row.id ? `<a href="${esc(ref(""))}">Open issue</a>` : ""}
        </article>`;
      }).join("");
      const candidate = document.createElement("template");
      candidate.innerHTML = html;
      if (results.innerHTML !== candidate.innerHTML) results.replaceChildren(candidate.content);
      earlier.disabled = index === 0;
      later.disabled = !more;
    } catch {
      if (current.signal.aborted) return;
      clear();
      status.textContent = "Local search unavailable. Retrying…";
    }
  }
  if (input) input.oninput = () => {
    clear();
    index=0;
    delay=setTimeout(lookup,170);
  };
  earlier.onclick = () => {index--;clear();lookup();};
  later.onclick = () => {index++;clear();lookup();};
  $("#close-finder").onclick = () => finder.close();
  const refresh = () => document.hidden ? clear() : lookup();
  const timer=setInterval(refresh,2000);
  document.addEventListener("visibilitychange",refresh);
  finder.onclose=()=>{
    clearInterval(timer);
    document.removeEventListener("visibilitychange",refresh);
    clear();
    finder.replaceChildren();
    localDecision="";
    saveRoute();
    if (!opener || opener.isConnected) return;
    // The page can redraw behind the dialog, so go back to the control that took the opener's place.
    redrawn(opener)?.focus({preventScroll:true});
  };
  finder.showModal();
  input?.focus();
  lookup();
}
function find() {
  if ($("dialog[open]")) return;
  if (!window.dailiesSnapshot && data && !data.demo) return openFinder();
  // The demo has no search of its own, so Find opens the list of every issue.
  goTo("work").then(() => $("#search").focus());
}
$("#global-find").onclick=find;
document.addEventListener("keydown",e=>{
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase()==="k" && !window.dailiesSnapshot && data && !data.demo) {
    e.preventDefault();
    openFinder();
  }
});
const dashboardLabels={progress:"Task progress",states:"Issue status",requests:"Needs you",issues:"Work list"};
function deliveryText(group) {
  if (!group.issues) return "No issues in scope";
  if (group.without_stages == null) return "Delivery breakdown unavailable";
  if (group.without_stages === group.issues) return "Delivery unknown · " + group.issues + " without stages";
  return group.delivered + " of " + group.issues + " delivered · " + group.pending_delivery +
    " pending · " + group.without_stages + " unknown (no stages)";
}
function dashboardWidgets(report) {
  const link=item=>"#"+new URLSearchParams({view:"work",issue:item.key,...(item.task?{task:item.task}:{})});
  const sections=report.widgets.map(({type,value:v})=>{
    let html="";
    if(type==="progress") {
      html=`<div class="journey-score"><div><strong>${rateText(v)}</strong><span>Tasks done</span></div>
        <div><b>${v.done} of ${v.total} done · ${v.total-v.done} left</b>
        <progress value="${v.done}" max="${v.total||1}" aria-label="Tasks completed"></progress>
        <small>${esc(deliveryText(v))} · ${v.unplanned} without tasks</small></div></div>`;
    } else if(type==="states") {
      html=Object.entries(v).map(([state,count])=>`<span class="state-count">${esc(state)} <b>${count}</b></span>`).join("")||"No matching issues";
    } else if(type==="issues"||type==="requests") {
      html=v.items.map(item=>`<a class="dashboard-item" href="${esc(link(item))}">
        <span><small>${esc(item.key)} · ${esc(item.project||"Task #"+item.task)}</small>${esc(item.title)}</span>
        ${item.task?"↗":`<span>${item.done}/${item.total} · ${esc(item.status)}<small>${esc([item.roadmap.priority,item.roadmap.due].filter(Boolean).join(" · "))}</small></span>`}</a>`).join("")||"No matching items";
      if(type==="requests" && v.total>v.items.length) html+=`<small>First ${v.items.length} of ${v.total} · Open Inbox to review all requests.</small>`;
      if(type==="issues" && (v.page>1||v.more)) html+=`<div class="pager"><button data-page="${v.page-1}" ${v.page<=1?"disabled":""}>Previous</button>Page ${v.page}<button data-page="${v.page+1}" ${!v.more?"disabled":""}>Next</button></div>`;
    }
    return `<section><h3>${dashboardLabels[type]||"Unavailable widget"}</h3>${html}</section>`;
  });
  return `${report.unmatched?`<p class="partial">Partial scope · ${report.unmatched} selections have no matching work.</p>`:""}${sections.join("")}`;
}
function remainingSnapshot(group) {
  const source = group.dashboard, left = group.total-group.done;
  return `<small>Snapshot · layout v${source.revision} · ${instant(source.captured)}</small>
    <p><b>${left} ${left===1?"task":"tasks"} left</b> · ${group.done} of ${group.total} done · ${esc(deliveryText(group))}</p>
    <div class="journey-time">${watchOrder(group.order, "dashboard-order")}${watchTiming(group)}</div>
    ${group.missing.length ? `<p class="partial">Missing · ${esc(group.missing.join(", "))}</p>` : ""}
    <details class="estimate-items" ${document.querySelector("#dashboards .estimate-items")?.open ? "open" : ""}>
      <summary>Time by issue (${group.issues})</summary>
      ${group.members.map(row=>`<p><b>${esc(row.key)}</b> ${esc(row.title)}
        <small>${esc(word(row.status))} · ${row.eta ? watchRange(row.eta) : esc(row.reason)}</small></p>`).join("")}
    </details>`;
}

function openDashboards(initial="") {
  if (!data || data.demo || window.dailiesSnapshot || $("dialog[open]")) return;
  const modal=document.createElement("dialog");
  modal.id="dashboards";
  modal.setAttribute("aria-label","Saved dashboards");
  document.body.append(modal);
  modal.innerHTML='<button class="text-action" data-close>Close</button><div role="alert"></div><div class="dash-body"></div>';
  const body=modal.querySelector(".dash-body"), warning=modal.querySelector("[role=alert]");
  let current=null,busy=false,page=1;
  const timer=setInterval(async()=>{
    const panel=body.querySelector("[data-live-dashboard]");
    if(!current||busy||!panel||document.hidden||panel.contains(document.activeElement)) return;
    const snapshot=current;
    try {
      const latest=await call({id:snapshot.id,revision:snapshot.revision,page});
      if(!panel.isConnected||busy||snapshot!==current||panel.contains(document.activeElement)) return;
      panel.innerHTML=dashboardWidgets(latest);
      body.querySelector("[data-updated]").textContent=instant(latest.captured);
      body.querySelector("[data-freshness]").textContent=latest.head!==snapshot.head||latest.pin!==snapshot.pin?"Layout changed. Reopen from Dashboards to review.":"";
    } catch {
      if(panel.isConnected) body.querySelector("[data-freshness]").textContent="Refresh failed. Showing the last successful result.";
    }
  },15000);
  modal.querySelector("[data-close]").onclick=()=>modal.close();
  modal.onclose=()=>{clearInterval(timer);modal.remove();};
  modal.showModal();
  async function call(params,payload) {
    const response=await fetch(payload?"/api/views":"/api/work?"+new URLSearchParams({view:"views",...params}),{
      method:payload?"POST":"GET",headers:{"X-Dailies":"1","Content-Type":"application/json"},body:payload?JSON.stringify(payload):undefined});
    if(response.status===204) return;
    const result=await response.json();
    if(!response.ok) throw new Error(result.error||"Dashboard unavailable");
    return result;
  }
  async function run(job) {
    if(busy) return;
    busy=true;
    warning.textContent="";
    try { await job(); }
    catch(error){warning.textContent=error.message; modal.scrollTop=0;}
    finally {busy=false;}
  }
  async function show(id="",revision=null) {
    const report=await call(id?{id,page,...(revision?{revision}:{})}:{});
    if(!modal.open) return;
    current=id?report:null;
    if(!id) {
      body.innerHTML=`<h2>Saved dashboards</h2><p>Personal layouts · Live local work</p>
        ${data.editable?'<button class="text-action" data-new>+ New dashboard</button>':"<small>Use dailies web --edit to save dashboards.</small>"}
        ${report.views.map(row=>`<button class="dashboard-item" data-board="${esc(row.id)}"><span>${esc(row.title)}<small>${esc(row.id)}</small></span><b>${row.pin?"Pinned v"+row.pin:"v"+row.head} ↗</b></button>`).join("")||"<p>No saved dashboards yet.</p>"}`;
    } else {
      const doc=report.definition;
      body.innerHTML=`<button class="text-action" data-board="">← Dashboards</button>
        <h2>${esc(doc.title)}</h2><small>${esc(Object.values(doc.scope)[0].join(" · "))} · ${esc(doc.order)} order</small>
        <p>Layout v${report.revision} of ${report.head}${report.pin?" · Pinned v"+report.pin:""} · Live data as of <time data-updated>${instant(report.captured)}</time></p><small data-freshness role="status"></small>
        <div class="actions">
        ${report.revision>1?`<button data-version="${report.revision-1}">Earlier layout</button>`:""}
        ${report.revision<report.head?`<button data-version="${report.revision+1}">Later layout</button>`:""}
        <button data-version="${report.revision}">Refresh</button>
        ${data.editable?`${report.revision===report.head?'<button data-edit>Edit</button>':'<button data-change="restore">Restore as new</button>'}
        <button data-change="${report.pin===report.revision?"unpin":"pin"}">${report.pin===report.revision?"Unpin":"Pin v"+report.revision}</button>
        <button data-clone>Make a copy</button>`:""}
        </div>
        <button class="text-action" data-remaining aria-controls="dashboard-remaining" aria-expanded="false">Remaining work</button>
        <div id="dashboard-remaining" hidden>
          <button class="text-action" data-recalculate>Update estimate</button>
          <div data-estimate></div>
        </div>
        ${!protectedWorkspace?`<button class="text-action" data-insights>Timing &amp; reports</button><div data-analysis></div>`:""}
        ${!protectedWorkspace?`<details><summary>Share layout</summary><p>Copy this template to reuse the layout. It leaves out titles, project names, issues and results.</p><textarea readonly aria-label="Portable YAML" rows="5">${esc(report.template)}</textarea></details>`:""}
        <div data-live-dashboard>${dashboardWidgets(report)}</div>`;
    }
    modal.scrollTop=0;
  }
  function edit(saved,clone=false) {
    const doc=saved?.definition||{title:"",order:"priority",scope:watched.size?{issues:[...watched]}:{projects:projectName?[projectName]:[]},widgets:["progress","states","issues"]};
    const editing=saved&&!clone;
    body.innerHTML=`<h2>${editing?"Edit":"New"} dashboard</h2>
      <form><label>Dashboard ID<input required name="slug" maxlength="48" pattern="[a-z][a-z0-9\\-]*" placeholder="release-check" value="${editing?esc(saved.id):""}" ${editing?"readonly":""}></label>
      <label>Title<input required name="title" maxlength="100" value="${esc(doc.title)}"></label>
      <label>Scope<select name="scope"><option value="projects">Projects</option><option value="issues" ${doc.scope.issues?"selected":""}>Issues</option></select></label>
      <label>Project names or issue keys · one per line<textarea required name="keys" rows="3" placeholder="Up to 25 selections">${esc(Object.values(doc.scope)[0].join("\n"))}</textarea></label>
      <label>Order<select name="order">${["priority","due","start","roadmap","recent"].map(k=>`<option ${k===doc.order?"selected":""}>${k}</option>`).join("")}</select></label>
      <fieldset><legend>Sections in reading order</legend>${[...doc.widgets,...Object.keys(dashboardLabels).filter(w=>!doc.widgets.includes(w))].map(k=>`<div class="widget-option"><label><input type="checkbox" name="widgets" value="${k}" ${doc.widgets.includes(k)?"checked":""}> ${dashboardLabels[k]}</label><button type="button" data-direction="up" aria-label="Move ${dashboardLabels[k]} up">↑</button><button type="button" data-direction="down" aria-label="Move ${dashboardLabels[k]} down">↓</button></div>`).join("")}</fieldset>
      <button type="submit">Save dashboard</button> <button type="button" data-board="">Cancel</button></form>`;
    body.querySelector("form").onsubmit=event=>{
      event.preventDefault();
      const form=new FormData(event.target);
      const id=form.get("slug");
      const definition={version:1,title:form.get("title"),order:form.get("order"),widgets:form.getAll("widgets"),
        scope:{[form.get("scope")]:form.get("keys").split("\n").map(s=>s.trim()).filter(Boolean)}};
      const base=editing?saved.head:0;
      run(async()=>{await call({},{op:"save",id,base,definition});page=1;await show(id,base+1);});
    };
  }
  body.onclick=event=>{
    const btn=event.target.closest("button");
    if(!btn||busy) return;
    const d=btn.dataset;
    if(d.board!==undefined){page=1;run(()=>show(d.board));}
    if(d.remaining!==undefined || d.recalculate!==undefined) {
      const panel=body.querySelector("#dashboard-remaining");
      if (d.remaining!==undefined) {
        panel.hidden=!panel.hidden;
        btn.setAttribute("aria-expanded", String(!panel.hidden));
        if(panel.hidden) return;
      }
      const target=panel.querySelector("[data-estimate]");
      run(async()=>{
        target.setAttribute("aria-busy","true");
        try {
          const result=await call({id:current.id,revision:current.revision,remaining:1});
          target.innerHTML=remainingSnapshot(result);
        } catch(error) {
          target.replaceChildren();
          throw error;
        } finally {
          target.removeAttribute("aria-busy");
        }
      });
      return;
    }
    if(d.insights!==undefined) run(async()=>{
      const {id,revision}=current;
      const result=await call({view:"insights",id,revision});
      const t=result.timing;
      const value=n=>n==null?"Insufficient data":n.toFixed(2)+" s";
      body.querySelector("[data-analysis]").innerHTML=`
        <h3>Timing evidence</h3><small>Snapshot · ${instant(result.captured)} · Layout v${revision}</small>
        <p><b>${t.timed} of ${result.totals.done} completed tasks measured</b> · ${t.missing} without usable times<br>
        Median active time · ${value(t.median_seconds)}</p>
        <p>Historical backtest · ${t.predictions} comparisons<br>Mean absolute error · ${value(t.mae_seconds)}</p>
        <small>Each comparison uses 3–10 earlier timed completions of the same type on the same issue. A backtest reconstructs estimates after the fact. ${t.omitted_issues} issues omitted from timing.</small>
        <h3>Create a new HTML and Markdown snapshot</h3>
        <p>Review your scope. The report includes all pages of the selected sections and summary metrics. Choose a new local directory in the terminal. The command captures current values when run.</p>
        <code>dailies report ${esc(id)} --revision ${revision} --output ./${esc(id)}-report</code>`;
    });
    if(d.new!==undefined) edit(null);
    if(d.edit!==undefined||d.clone!==undefined) edit(current,d.clone!==undefined);
    if(d.direction){
      const row=btn.closest(".widget-option"),other=d.direction==="up"?row.previousElementSibling:row.nextElementSibling;
      if(other?.classList.contains("widget-option")) {
        if(d.direction==="up") other.before(row); else other.after(row);
        btn.focus();
      }
    }
    if(d.page){page=Number(d.page);run(()=>show(current.id,current.revision));}
    if(d.version){page=1;run(()=>show(current.id,Number(d.version)));}
    if(d.change) run(async()=>{
      const {id,head,revision}=current;
      await call({},{id,op:d.change,base:head,revision});
      page=1;
      await show(id,d.change==="restore"?head+1:null);
    });
  };
  run(()=>show(initial));
}

let inboxReady=false, inboxLine="Updates and requests for you";
let inboxChecked=0, inboxVersion=0;
let activePhoto;
function monogram(p) {
  return `<span class="monogram" aria-hidden="true">${esc(p.initials)}</span>`;
}
async function paintPhoto(target,encoded) {
  if(!encoded) return;
  const paint=Symbol();
  target.photoPaint=paint;
  const bytes=Uint8Array.from(atob(encoded),x=>x.charCodeAt(0));
  const bitmap=await createImageBitmap(new Blob([bytes],{type:"image/png"}));
  const canvas=document.createElement("canvas");
  canvas.width=canvas.height=256;
  canvas.getContext("2d").drawImage(bitmap,0,0);
  bitmap.close();
  if(target.photoPaint===paint) target.replaceChildren(canvas);
}
function showPhoto(target,p) {
  if(!p.has_photo || p.photo_mode==="initials") {activePhoto=null;return;}
  const identity=JSON.stringify([p.viewer,p.revision]);
  if(activePhoto?.identity!==identity) {
    const request=fetch("/api/work?view=photo",{headers:{"X-Dailies":"1"}}).then(r=>r.json());
    activePhoto={identity,request};
  }
  const pending=activePhoto, mark=Symbol();
  target.photoPaint=mark;
  pending.request.then(({image})=>target.photoPaint===mark && paintPhoto(target,image)).catch(()=>{
    if(activePhoto===pending) activePhoto=null;
  });
}
function photoControls(p) {
  if(!data.editable || !protectedWorkspace) return "";
  const enabled=p.photo_mode!=="initials";
  if(!enabled && !p.has_photo) return "";
  return `<section class="portrait">
    <div data-portrait>${monogram(p)}</div><div><b>Workspace photo</b>
    <small>Only in this protected workspace and its backups.</small>
    ${enabled?`<label class="choose-photo">${p.has_photo?"Replace photo":"Choose photo"}<input type="file" accept="image/jpeg,image/png" data-local></label><small>JPEG or PNG · up to 5 MiB</small>`:""}
    ${p.has_photo?'<button class="text-action" data-remove>Remove photo</button>':""}
    ${p.photo_mode==="gravatar"?`<details><summary>Import from Gravatar</summary>
      <small>Gravatar receives your email’s SHA-256 hash and your network address. This can identify you. Each click requests one image.</small>
      <label>Email for this lookup<input type="email" required autocomplete="off" data-email></label>
      <button data-lookup>Send hash once and preview</button></details>`:""}
    <div data-confirm hidden><button data-save>Save photo</button>
      <button class="text-action" data-discard>Discard</button></div>
    <small role="status"></small></div></section>`;
}
function editPhoto(root,p,done) {
  if(!root) return;
  const find=selector=>root.querySelector(selector);
  const tile=find(".monogram"), file=find("[data-local]"), confirm=find("[data-confirm]");
  const status=find("[role=status]");
  let preview=null;
  function clear() {
    preview=null;
    confirm.hidden=true;
    if(file) file.value="";
    tile.photoPaint=null;
    tile.textContent=p.initials;
    if(p.has_photo) showPhoto(tile,p);
    status.textContent="";
  }
  clear();
  async function request(op,prepare) {
    const buttons=root.querySelectorAll("input,button");
    buttons.forEach(button=>button.disabled=true);
    status.textContent="Working…";
    try {
      const values=await prepare();
      if(!root.isConnected) return;
      const reply=await fetch("/api/photo",{method:"POST",headers:{"Content-Type":"application/json","X-Dailies":"1"},
        body:JSON.stringify({op,revision:p.revision,...values})});
      const result=await reply.json();
      if(!reply.ok) throw new Error(result.error);
      if(result.image) {
        await paintPhoto(tile,result.image);
        preview=result.image;
        confirm.hidden=false;
        status.textContent="Preview only · centered crop";
      } else {
        activePhoto=null;
        await done();
      }
    } catch(error) {
      clear();
      status.textContent=error.message;
    } finally {buttons.forEach(button=>button.disabled=false);}
  }
  if(file) file.onchange=()=>{
    const source=file.files[0];
    if(!source) return;
    request("preview",async()=>{
      if(source.size>5242880) throw new Error("Choose a file up to 5 MiB.");
      const image=await new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result.split(",")[1]);
        reader.onerror=()=>reject(new Error("Could not read this image."));
        reader.readAsDataURL(source);
      });
      file.value="";
      return {image};
    });
  };
  const lookup=find("[data-lookup]");
  if(lookup) lookup.onclick=()=>{
    const email=find("[data-email]");
    if(!email.reportValidity()) return;
    request("gravatar",async()=>{
      const bytes=new TextEncoder().encode(email.value.trim().toLowerCase());
      email.value="";
      const hash=await crypto.subtle.digest("SHA-256",bytes);
      return {digest:Array.from(new Uint8Array(hash),x=>x.toString(16).padStart(2,"0")).join(""),consent:true};
    });
  };
  const remove=find("[data-remove]");
  if(remove) remove.onclick=()=>request("remove",()=>({}));
  find("[data-save]").onclick=()=>request("save",()=>({image:preview}));
  find("[data-discard]").onclick=clear;
}
function inboxBadge(report) {
  const p=report.profile;
  inboxLine=p.quiet_now ? "Quiet hours. Alerts are paused" : report.alerts ? `${report.alerts} waiting for you` : "Updates and requests for you";
  const line=$("#more-inbox small");
  if(line) line.textContent=inboxLine;
}
async function getInbox(filter,page) {
  const params=new URLSearchParams({view:"inbox",filter,page});
  const reply=await fetch("/api/work?"+params,{headers:{"X-Dailies":"1"}});
  if(!reply.ok) throw new Error("Inbox unavailable. Check this workspace and retry.");
  return reply.json();
}
async function checkInbox() {
  if(!inboxReady || document.hidden || Date.now()-inboxChecked<30000) return;
  inboxChecked=Date.now();
  const version=++inboxVersion;
  try {
    const report=await getInbox("unread",1);
    if(version===inboxVersion) inboxBadge(report);
  } catch {
    if(version===inboxVersion) inboxLine="Couldn’t check for updates. Open it to try again";
  }
}
function openInbox() {
  if (!inboxReady || $("dialog[open]")) return;
  const modal=document.createElement("dialog");
  modal.id="personal-inbox";
  modal.setAttribute("aria-labelledby","inbox-heading");
  document.body.append(modal);
  modal.innerHTML=`<button class="text-action" data-close>Close</button><h2 id="inbox-heading">Inbox</h2>
    <div role="alert"></div><section>Loading…</section>`;
  const panel=modal.querySelector("section"), warning=modal.querySelector("[role=alert]");
  modal.querySelector("[data-close]").onclick=()=>modal.close();
  modal.onclose=()=>modal.remove();
  modal.showModal();
  let filter="all", page=1, busy=false;
  async function refresh(payload) {
    if(busy) return;
    busy=true;
    ++inboxVersion;
    warning.textContent="";
    try {
      if(payload) {
        const reply=await fetch("/api/inbox",{method:"POST",headers:{"Content-Type":"application/json","X-Dailies":"1"},body:JSON.stringify(payload)});
        if(!reply.ok) throw new Error((await reply.json()).error);
      }
      const report=await getInbox(filter,page);
      if(!modal.open) return;
      inboxBadge(report);
      const p=report.profile;
      const field=(name,label,hint,limit=80)=>`<label>${label}<input name="${name}" maxlength="${limit}" placeholder="${esc(hint)}" value="${esc(p[name])}"></label>`;
      const control=(op,id,title)=>`<button class="text-action" data-op="${op}" data-id="${esc(id)}">${title}</button>`;
      panel.innerHTML=`
        <details><summary>${monogram(p)}
          ${esc(p.name||p.viewer)}${p.role?" · "+esc(p.role):""} · Profile</summary>
          <p>Local settings for ${esc(p.viewer)}. Names and roles do not grant access. Initials work offline.</p>
          ${photoControls(p)}
          ${data.editable?`<form>${field("name","Display name",p.viewer)}${field("role","Role","Optional")}
            ${field("zone","Time zone","Asia/Manila",100)}${field("quiet","Quiet hours","22:00-07:00",11)}
            <small>Use 24-hour local time. Leave blank for no quiet hours.</small>
            <button type="submit">Save profile</button></form>`:""}
        </details>
        <p>${report.unread} unread · ${esc(p.zone)}${p.quiet_now?" · Quiet hours · "+esc(p.quiet):""}
          ${data.editable?"":" · Read only. Use dailies web --edit to save."}</p>
        <nav aria-label="Inbox filters">${Object.entries({all:"All","needs-you":"Needs you",unread:"Unread",snoozed:"Snoozed"}).map(([key,label])=>`<button data-filter="${key}" aria-pressed="${key===filter}">${label}</button>`).join("")}</nav>
        ${report.items.map(item=>`<article>
          <small><b>${item.category==="needs-you"?"Needs you":"Following"}</b> · ${esc(item.key)} · ${item.until?"Snoozed until "+esc(item.local_until):item.read?"Read":"Unread"}</small>
          <a href="${esc(item.link)}">${esc(item.subject||"Open request")}</a>
          <small>${esc(item.author)} · ${esc(item.local_at)} · ${item.shift?"Action open "+esc(shiftAge(item.action_seconds))+" · "+(report.handoffPreview?"Local handoff":"Open issue · dailies shift "+esc(item.key)):item.message?"Open reply":"Task #"+item.task}</small>
          ${data.editable?control(item.read?"unread":"read",item.id,item.read?"Mark unread":"Mark read")+control(item.until?"unread":"snooze",item.id,item.until?"Wake now":"Snooze 1 hour"):""}
        </article>`).join("")||"<p>No items in this view.</p>"}
        <div class="pager">${page>1?'<button data-move="-1">Previous</button>':""}
        <button data-move="0">Refresh</button>${report.more?'<button data-move="1">Next</button>':""}</div>`;
      showPhoto(panel.querySelector("summary .monogram"),p);
      editPhoto(panel.querySelector(".portrait"),p,async()=>{
        await refresh();
        panel.querySelector("details").open=true;
        panel.querySelector("summary").focus();
      });
      const form=panel.querySelector("form");
      if(form) form.onsubmit=event=>{
        event.preventDefault();
        refresh({op:"profile",revision:p.revision,...Object.fromEntries(new FormData(form))});
      };
      if(payload?.op==="profile") panel.querySelector("summary").focus();
      else if(payload) panel.querySelector("[data-filter][aria-pressed=true]").focus();
    } catch(error) {
      warning.textContent=error.message;
      if(!panel.childElementCount) panel.innerHTML='<button data-move="0">Retry</button>';
      modal.scrollTop=0;
    } finally { busy=false; }
  }
  panel.onclick=event=>{
    const d=event.target.closest("button")?.dataset;
    if(!d || busy) return;
    if(d.filter && d.filter!==filter) {filter=d.filter;page=1;refresh().then(()=>panel.querySelector("[aria-pressed=true]")?.focus());}
    if(d.move) {page+=Number(d.move);refresh().then(()=>{modal.scrollTop=0;});}
    if(d.op) refresh({op:d.op,id:d.id});
  };
  refresh();
}

// Another page starts with its long parts closed.
function foldPage() {
  pageOpens.clear();
  pictures.fold();
  Object.assign(unfolded, {feed: FEED_FIRST, goals: false, questions: false});
}
function resetMilestoneTasks() {
  issueAnchor = "";
  taskIssue = "";
  taskPage = 0;
  milestoneFolded.clear();
}
function saveRoute(push = false) {
  const state = new URLSearchParams();
  state.set("view", view);
  if (projectName && view !== "team" && !protectedWorkspace)
    appendReleaseScope(state);
  if (!protectedWorkspace) watched.forEach(key=>state.append("watch",key));
  if (view === "briefing" && briefingDays !== 1) state.set("days", briefingDays);
  if (view === "work" && localDecision) state.set("decision",localDecision);
  const order = view === "team" ? teamOrder : sortControl.value;
  if (planOrders.includes(order)) state.set("sort",order);
  if(view==="work" && issueStatuses.length) state.set("status",issueStatuses.join(","));
  if(view==="work" && deliveryFilter) state.set("delivery",deliveryFilter);
  if (shown && ["issues","projects","project","people",...drillPages].includes(pageName())) state.set("show",shown);
  for (const name of drills[view] || []) if (drill[name]) state.set(name, drill[name]);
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
    else if (issueAnchor) state.set("issueAnchor", issueAnchor);
    if (taskIssue && taskPage) state.set("taskPage", taskPage);
  }
  const url = "#" + state;
  if (push && !protectedWorkspace && location.hash !== url) history.pushState(null, "", url);
  else history.replaceState(null, "", url);
}
let page = 0,
  tab = ["Delivery", "Pull requests", "Repositories", "Preflight", "Hierarchy"].includes(route.get("tab")) ? route.get("tab") : "Tasks",
  historyLimit = 8,
  dependencyOffset = 0,
  hierarchyOffset = 0,
  data,
  cachedTag,
  lastQuery,
  request;
const folded = new Set();
let briefPreview = false;
const briefingWindows = [[1, "Today"], [3, "Last 3 calendar days"], [7, "Last 7 calendar days"]];
let briefingDays = briefingWindows.find(([days]) => String(days) === route.get("days"))?.[0] ?? 1;
let renderedProjects;
const planOrders = ["roadmap", "priority", "start", "due"];
function planLine(plan) {
  if (!plan) return "";
  const parts = [
    plan.rank && `Rank ${esc(plan.rank)}`,
    plan.priority && `<b>${esc(plan.priority)}</b>`,
    plan.start && `Start ${esc(plan.start)}`,
    plan.due && `Due ${esc(plan.due)}`,
    ...Object.entries(plan.fields || {}).map(([k,v]) => `${esc(k)} · ${esc(v)}`),
  ].filter(Boolean);
  return parts.length ? `<span class="plan-line">${parts.map(v => `<span>${v}</span>`).join("")}</span>` : "";
}
const sortControl = $("#sort");
try {
  const saved = localStorage.getItem("dailies.issueOrder");
  if (["oldest", "project", ...planOrders].includes(saved)) sortControl.value = saved;
} catch (_) {
  // The selector still works when preferences can't be stored.
}
if (view !== "team" && planOrders.includes(route.get("sort"))) sortControl.value = route.get("sort");
sortControl.onchange = () => {
  saveSetting("issue-order");
  page = 0;
  load();
};
// The server keeps these for every browser. This browser's copy avoids a flash on load,
// and is all there is for the demo and protected workspaces.
const sharedSettings = {
  appearance: {stored:"dailies.appearance", control:appearance, show:setTheme},
  "issue-order": {stored:"dailies.issueOrder", control:sortControl, show:(value) => { sortControl.value = value; }},
};
const settingRevisions = {};
const savingSettings = new Set();
function rememberSetting(name) {
  try { localStorage.setItem(sharedSettings[name].stored, sharedSettings[name].control.value); } catch (_) {
    // The current tab can still use the selected value.
  }
}
function settingMessage(name, text) {
  document.querySelector(`[data-setting-message="${name}"]`).textContent = text;
}
async function saveSetting(name) {
  const {control, show} = sharedSettings[name];
  rememberSetting(name);
  // One save at a time. A choice made meanwhile, such as with the arrow keys, is saved next.
  if (!(name in settingRevisions) || savingSettings.has(name)) return;
  savingSettings.add(name);
  const value = control.value;
  let again = false;
  try {
    const reply = await fetch("/api/settings", {
      method:"POST", headers:{"Content-Type":"application/json","X-Dailies":"1"},
      body:JSON.stringify({name, value, revision:settingRevisions[name]}),
    });
    const {setting} = await reply.json();
    if (!setting) throw new Error();
    settingRevisions[name] = setting.revision;
    if (reply.ok) {
      settingMessage(name, "");
      again = control.value !== value;
      return;
    }
    show(setting.value);
    rememberSetting(name);
    settingMessage(name, `Changed to “${control.selectedOptions[0].text}” somewhere else. Choose again to replace it.`);
    if (name === "issue-order") load();
  } catch (_) {
    settingMessage(name, "Could not save this for other browsers. This browser keeps your choice.");
  } finally {
    savingSettings.delete(name);
    if (again) saveSetting(name);
  }
}
// Return true if the issue order changed, because the list then needs another read.
function followSettings(incoming, first) {
  let reorder = false;
  for (const [name, {value, revision}] of Object.entries(incoming)) {
    if (!sharedSettings[name]) continue;
    const known = settingRevisions[name];
    if ((known !== undefined && revision <= known) || savingSettings.has(name)) continue;
    settingRevisions[name] = revision;
    const {stored, control, show} = sharedSettings[name];
    if (!revision) {
      // Carry over a choice this browser made before settings were shared.
      let earlier = null;
      try { earlier = localStorage.getItem(stored); } catch (_) {}
      if (earlier && earlier === control.value) saveSetting(name);
      continue;
    }
    const linked = first && view !== "team" && name === "issue-order" && planOrders.includes(route.get("sort"));
    if (control.value === value || linked) continue;
    show(value);
    rememberSetting(name);
    settingMessage(name, "");
    reorder ||= name === "issue-order";
  }
  return reorder;
}
function lastUpdate(timestamp, verb = "Updated") {
  const seconds = Math.max(0, data.now - timestamp);
  const age = seconds < 60 ? "Just now" : seconds < 3600 ? Math.floor(seconds / 60) + "m ago"
    : seconds < 86400 ? Math.floor(seconds / 3600) + "h ago" : Math.floor(seconds / 86400) + "d ago";
  const date = stamp(timestamp);
  return `<time datetime="${date.toISOString()}" title="${verb} ${esc(date.toLocaleString())}">${age}</time>`;
}
function setSelection(key, push = false, nextTab = null) {
  if (selected !== key) {
    firstVisit = null;
    if (tab !== "Preflight" && tab !== "Hierarchy") tab = "Tasks";
    dependencyOffset = hierarchyOffset = 0;
    historyLimit = 8;
    folded.clear();
    selected = key;
  }
  if (nextTab) tab = nextTab;
  saveRoute(push);
}
const sidebarPriorities = {normal:"Normal order", pinned:"Pinned", deprioritized:"Later"};
const demoPriorities = new Map();
let savingPriority = false;
function issuePriority(issue) {
  return (data.demo ? demoPriorities.get(issue.key) : issue.priority) || "normal";
}
function priorityPicker(issue) {
  const current = issuePriority(issue);
  return `<label class="project priority-picker" title="Set this issue’s place in your lists">
    <i>${icon("pin")}</i>
    <select id="issue-priority" aria-label="Place in your lists" aria-busy="${savingPriority}">
      ${Object.entries(sidebarPriorities).map(([value, label]) =>
        `<option value="${value}" ${current === value ? "selected" : ""}>${label}</option>`).join("")}
    </select><i>${icon("down")}</i></label>`;
}
function showProjects(projects, current) {
  const options = '<option value="">All projects</option>' + projects.map((name) => `<option value="${esc(name)}">${esc(name)}</option>`).join("");
  if (renderedProjects !== options) {
    $("#project").innerHTML = options;
    renderedProjects = options;
  }
  $("#project").value = current;
}
function watchPicker() {
  if (window.dailiesSnapshot) return "";
  const { rows, count, pageSize } = data;
  return `<details id="watch-picker" class="group-block" ${$("#watch-picker")?.open ? "open" : ""}><summary id="watch-picker-toggle">Choose issues to watch</summary>
    <ul class="rows dense">${rows.map((row) => `<li class="row"><div class="what"><h3>${issueLink(row, "watched-" + row.key)}</h3><p>${esc(row.project || "No project")} · ${esc(row.key)}</p></div>
      <button class="pill" data-watch="${esc(row.key)}" aria-label="Watch ${esc(row.key)}" aria-pressed="${watched.has(row.key)}" ${watched.size>=25&&!watched.has(row.key)?"disabled":""}>
      ${watched.has(row.key)?"✓ Watching":watched.size>=25?"25 issue limit":"+ Watch"}</button></li>`).join("")}</ul>
    ${count > pageSize ? `<div class="pager"><button data-page="-1" ${page ? "" : "disabled"}>Previous</button>
      <span>${page + 1} / ${Math.ceil(count / pageSize)}</span>
      <button data-page="1" ${(page + 1) * pageSize >= count ? "disabled" : ""}>Next</button></div>` : ""}</details>`;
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
        <defs><linearGradient id="wash" x2="0" y2="1"><stop stop-opacity=".4"/><stop offset="1" stop-opacity=".08"/></linearGradient></defs>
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
// A visit starts once the issue is actually visible. Polling never advances an
// established checkpoint. The request carries the revision that was displayed.
const demoSeen = new Set();
let firstVisit;
let seenFailure = "";
function attribution(event) {
  const origin = event.origin || "Source unknown";
  const [user, agent] = event.actor.split(" / ");
  const actor = agent && origin.startsWith(agent + " ") ? user : event.actor;
  return esc(actor === origin ? origin : actor + " · " + origin);
}
const updateOutcomes = {
  pass: ["Passed", "success"], ok: ["Passed", "success"],
  fail: ["Failed", "warning"], failed: ["Failed", "warning"],
  stopped: ["Stopped", ""], draft: ["Draft", ""], open: ["Open", ""],
  review: ["In review", ""], changes: ["Changes requested", "warning"],
  approved: ["Approved", "success"], merged: ["Merged", "success"], closed: ["Closed", ""],
};

// Only fixed markup is emitted. Each captured value is escaped exactly once.
function formattedNote(body) {
  const inline = text => text.split(/(\x60[^\x60\n]+\x60|\*\*[^*\n]+\*\*)/).map((part,i) => {
    if (!(i % 2)) return esc(part);
    return part.startsWith("*") ? `<strong>${esc(part.slice(2,-2))}</strong>` : `<code>${esc(part.slice(1,-1))}</code>`;
  }).join("");
  const blocks = [];
  let list = false;
  for (const line of body.split("\n")) {
    const bullet = /^[-*] /.test(line);
    if (list !== bullet) blocks.push(bullet ? "<ul>" : "</ul>");
    list = bullet;
    if (bullet) blocks.push(`<li>${inline(line.slice(2))}</li>`);
    else if (line.startsWith("## ")) blocks.push(`<strong class="note-section">${inline(line.slice(3))}</strong>`);
    else if (line.trim()) blocks.push(`<p>${inline(line)}</p>`);
  }
  if (list) blocks.push("</ul>");
  return `<div class="update-evidence note-body">${blocks.join("")}</div>`;
}

function updateEvidence(body, key, markdown = false) {
  if (!body) return "";
  const lines = body.trim().split(/\r?\n/);
  const first = lines[0];
  const content = markdown && body.length <= 8192 && lines.length <= 128
    ? formattedNote(body.trim()) : `<p class="update-evidence">${esc(body)}</p>`;
  if (lines.length <= 2 && body.length <= 180) return content;
  const excerpt = first.length > 180 ? first.slice(0, 177).replace(/\s+\S*$/, "") : first;
  const id = esc(key);
  return `<details class="update-more" data-evidence="${id}">
    <summary data-evidence-toggle="${id}"><span class="update-excerpt">${esc(excerpt)}…</span>
      <span class="text-action update-expand">Read full update</span>
      <span class="text-action update-collapse">Hide full update</span></summary>
    ${content}</details>`;
}

function updateRow(event, key) {
  const outcome = Object.hasOwn(updateOutcomes, event.outcome) && updateOutcomes[event.outcome];
  const label = event.kind === "end" && outcome ? "Workflow step" : event.label;
  const title = event.title
    ? event.url
      ? `<a class="update-title" href="${esc(event.url)}" target="_blank" rel="noopener noreferrer">${esc(event.title)} ↗</a>`
      : `<strong class="update-title">${esc(event.title)}</strong>`
    : "";
  const meta = [event.context && esc(event.context), event.actor && attribution(event)].filter(Boolean);
  return `<div class="update-heading"><span class="update-label">${esc(label)}</span>
    ${outcome ? `<span class="update-outcome ${outcome[1]}">${outcome[0]}</span>` : ""}
    ${instant(event.at)}</div>
    ${title}
    ${event.head || event.tasks?.length ? `<div class="update-references">
      ${event.head ? `<span>Commit <code>${esc(event.head)}</code></span>` : ""}
      ${event.tasks?.length ? `<span>${event.tasks.length === 1 ? "Task" : "Tasks"} ${event.tasks.map(id => "#" + esc(id)).join(", ")}</span>` : ""}
      </div>` : ""}
    ${updateEvidence(event.detail ?? event.text, key, event.kind === "note" && event.markdown === true)}
    ${meta.length ? `<small class="update-meta">${meta.join(" · ")}</small>` : ""}`;
}

function catchup(issue) {
  const change = issue.catchup;
  if (!change || (data.demo && demoSeen.has(issue.key))) return "";
  if (seenFailure === issue.key) {
    return '<div class="catchup" role="alert">Could not save your reading position. <button class="text-action" id="retry-seen">Retry</button></div>';
  }
  if (change.reset) {
    return '<div class="catchup">The saved position is missing from this history. <button class="text-action" id="mark-seen">Start here</button></div>';
  }
  if (!change.total) return "";
  const prior = $("#catchup");
  const open = prior?.dataset.issue === issue.key ? prior.open : !data.demo;
  const updates = change.total === 1 ? "1 update" : change.total + " updates";
  const categories = Object.entries(change.counts).map(([label,n])=>esc(label) + " (" + n + ")");
  const entries = change.highlights.map(event => {
    const label = event.label.toLowerCase() === "waiting on " + data.viewer.toLowerCase() ? "Needs you" : event.label;
    return `<li>${updateRow({...event, label}, "catchup-" + event.position)}</li>`;
  }).join("");
  return `<section class="catchup" aria-label="Since you last looked">
    <details id="catchup" data-issue="${esc(issue.key)}" ${open ? "open" : ""}>
      <summary>Since you last looked <b>${updates}</b></summary>
      <div class="catchup-meta">Last seen ${instant(change.since)}${change.total > change.highlights.length ? " · " + categories.join(" · ") : ""}</div>
      <ol>${entries}</ol>
      <button id="catchup-timeline" class="text-action">See what happened</button>
    </details>
    <button id="mark-seen" class="text-action">Mark seen</button>
  </section>`;
}
async function acknowledge(issue) {
  seenFailure = "";
  if (data.demo) {
    demoSeen.add(issue.key);
    render();
    return;
  }
  const {seq, token, first} = issue.catchup;
  try {
    const reply = await fetch("/api/seen", {
      method:"POST", headers:{"Content-Type":"application/json","X-Dailies":"1"},
      body:JSON.stringify({key:issue.key, seq, token, first}),
    });
    if (!reply.ok) throw new Error();
  } catch {
    seenFailure = issue.key;
  }
  await load(true);
}
function firstLook() {
  const issue = data?.issue;
  if ($("#releases").open || !issue?.catchup?.first || seenFailure === issue.key || view !== "work" ||
      document.hidden || !document.hasFocus()) return;
  if (firstVisit?.key === issue.key) return;
  const visit = {key:issue.key};
  firstVisit = visit;
  setTimeout(() => {
    if (firstVisit !== visit) return;
    firstVisit = null;
    if (view === "work" && data?.issue?.key === issue.key && data.issue.catchup?.first &&
        !document.hidden && document.hasFocus()) {
      acknowledge(issue);
    }
  }, 1200);
}
window.addEventListener("blur", () => { firstVisit = null; });
window.addEventListener("focus", firstLook);

function remainingPlan(doc) {
  const count = doc.total ? doc.remaining + " left · " + doc.done + " of " + doc.total + " done" : "No tasks planned";
  const rows = doc.tasks.map(task => {
    const labels = ["#" + task.id, task.parent && "Under #" + task.parent,
      task.test && "Test", task.milestone].filter(Boolean);
    const status = {todo:"Not started", active:"Working", suspended:"Paused", failed:"Failed",
      waiting:"Waiting", group:"Group"}[task.status];
    return `<li><small>${esc(labels.join(" · "))}</small>
      <strong>${esc(task.name)}</strong><span>${esc(status)}</span></li>`;
  });
  return `<strong>${esc(count)}</strong>
    <small>${doc.delivery ? "Delivery recorded" : "Delivery unconfirmed"}</small>
    <p>${esc(doc.title)}</p>${rows.length ? "<ul>" + rows.join("") + "</ul>" : ""}`;
}
function previewPlan(key, fromShift=false) {
  const dialog = document.createElement("dialog");
  dialog.id = "plan-draft";
  dialog.setAttribute("aria-labelledby", "draft-title");
  dialog.innerHTML = `<button class="text-action" id="close-plan">Close</button>
    <h2 id="draft-title">${fromShift ? "Handoff review" : "Local handoff draft"}</h2>
    <p>${fromShift ? esc(key) + " · Local only. Reviewing this plan leaves ownership unchanged." :
      "Review names before sharing. Notes, session text and custom fields are omitted. No message is sent."}</p>
    <section id="shift-action" hidden></section>
    <details id="local-shift" hidden><summary>Current local shift history</summary><pre></pre></details>
    <label>Local pin <input aria-label="Local pin" autocomplete="off" spellcheck="false"></label>
    <div><button class="text-action" id="compare-handoff-pin">Compare pin</button>
    ${fromShift ? '<button class="text-action" id="sent-plan">Review sent plan</button>' : ''}
    <button class="text-action" id="latest-plan">Use current plan</button></div>
    <div id="plan-views" role="group" aria-label="Plan view">
      <button class="text-action" aria-pressed="true" disabled>Full plan</button>
      <button class="text-action" aria-pressed="false" disabled>Remaining work</button>
    </div>
    <p role="status"></p><pre></pre><section id="remaining-plan" hidden></section>`;
  document.body.append(dialog);
  const pin = dialog.querySelector("input");
  const message = dialog.querySelector("[role=status]");
  const plan = dialog.querySelector("#plan-draft > pre");
  const shift = dialog.querySelector("#local-shift");
  const action = dialog.querySelector("#shift-action");
  const remaining = dialog.querySelector("#remaining-plan");
  const views = dialog.querySelectorAll("#plan-views button");
  let focused = false;
  let job;
  function clearPlan() {
    plan.textContent = remaining.textContent = action.textContent = "";
    plan.hidden = remaining.hidden = action.hidden = shift.hidden = true;
    shift.querySelector("pre").textContent = "";
    message.classList.remove("attention");
  }
  views.forEach((button, index) => {
    button.onclick = () => {
      focused = index === 1;
      views.forEach(view => view.setAttribute("aria-pressed",String(view === button)));
      read(pin.value.trim());
    };
  });
  async function read(value, reviewShift=false) {
    job?.abort();
    const request = new AbortController();
    job = request;
    clearPlan();
    const params = new URLSearchParams({view:"handoff",key});
    if (value) params.set("pin",value);
    if (reviewShift) params.set("shift","1");
    if (focused) params.set("remaining","1");
    message.textContent = "Reading local plan…";
    try {
      const response = await fetch("/api/work?" + params, {headers:{"X-Dailies":"1"},signal:request.signal});
      if (!response.ok) throw new Error();
      const preview = await response.json();
      if (job !== request) return;
      const state = preview.shift?.current;
      shift.hidden = !state;
      if (state) {
        const elapsed = "Handoff elapsed " + shiftAge(preview.shift.elapsed_seconds);
        const pending = preview.shift_next
          ? "Next · " + preview.shift_next + " · Action open " + shiftAge(preview.shift.action_seconds) : "";
        if (fromShift) {
          const text = state.message || state.next_action;
          action.innerHTML=`<strong>${esc(preview.shift_action)}</strong>
            ${preview.shift_next ? `<p>${esc(text)}</p><small>${esc(pending)}</small><br>` : " "}
            <small>Owner · ${esc(state.owner)} · ${esc(elapsed)}</small>`;
          action.hidden=false;
        }
        shift.querySelector("pre").textContent = [
          "Local labels · no message sent",
          "Accountable owner · " + state.owner,
          state.sender + " → " + state.recipient + " · " + state.mode,
          elapsed, preview.shift_action, ...(pending ? [pending] : []),
          ...preview.shift.history.map(item => stamp(item.at).toLocaleString(undefined, {dateStyle:"medium", timeStyle:"long"}) + " · " + item.by + " · " + item.operation + (item.message ? " · " + item.message : "") + "\nReceipt " + item.receipt)
        ].join("\n");
      }
      pin.value = preview.pin;
      message.textContent = preview.comparison;
      message.classList.toggle("attention",preview.outdated);
      if (focused) {
        remaining.innerHTML = remainingPlan(preview.remaining);
        remaining.hidden = false;
      } else {
        plan.textContent = preview.text;
        plan.hidden = false;
      }
      views.forEach(button => button.disabled = false);
    } catch {
      if (job !== request || request.signal.aborted) return;
      clearPlan();
      views.forEach(button => button.disabled = true);
      message.textContent = "Cannot open this pin. Check the issue and local database.";
    }
  }
  dialog.onclose = () => {
    job?.abort();
    dialog.remove();
    if (fromShift) document.querySelector("#preview-plan")?.focus();
  };
  dialog.querySelector("#close-plan").onclick = () => dialog.close();
  dialog.querySelector("#compare-handoff-pin").onclick = () => read(pin.value.trim());
  if (fromShift) dialog.querySelector("#sent-plan").onclick = () => read("",true);
  dialog.querySelector("#latest-plan").onclick = () => read("");
  pin.oninput = () => {
    job?.abort();
    job = null;
    clearPlan();
    views.forEach(button => button.disabled = true);
    message.textContent = "Compare this pin to load its plan.";
  };
  dialog.showModal();
  read("",fromShift);
}
function resumeBrief(r) {
  if (!r) return "";
  const result = r.evidence;
  const outcome = result && Object.hasOwn(updateOutcomes, result.outcome) && updateOutcomes[result.outcome];
  const request = r.inbox;
  const more = request.count > 1 ? " · " + (request.count - 1) + " more" : "";
  return `<section class="resume-brief" aria-label="Resume summary">
    <div><b>${esc(word(r.label))}${more}</b>${updateEvidence(request.reason || r.action, "resume-action")}
    ${request.count ? `<small>${esc(request.task)} · ${esc(request.sender)} · since ${esc(when(request.oldest))}</small>` : ""}
    ${r.partial ? updateEvidence(r.partial, "resume-partial") : ""}
    <small>Last change · ${esc(when(r.changed))} · ${esc(r.by)}${r.scope_delta ? " · scope " + (r.scope_delta > 0 ? "+" : "") + r.scope_delta : ""}</small></div>
    <div><b>Last recorded result ${outcome ? `<span class="update-outcome ${outcome[1]}">${outcome[0]}</span>` : ""}</b>
      ${result ? `${updateEvidence(outcome ? result.subject : result.outcome + " · " + result.subject, "resume-outcome")}<small>${esc(when(result.at))} · ${esc(result.by)}</small>`
        : r.partial ? "<span>No final result yet</span>" : "<span>No recorded test, workflow or review result</span>"}
      ${r.heads.length ? `<details data-evidence="resume-heads">
        <summary data-evidence-toggle="resume-heads">Recorded PR revisions (${r.heads.length})</summary>
        ${r.heads.map(p => `<small>${esc(p.ref)} @ <code>${esc(p.head.slice(0,12))}</code></small>`).join("")}
      </details>` : ""}
    </div></section>`;
}
function pickup(issue) {
  const {sessions, highlights} = issue.pickup;
  const handoffs = sessions.filter(s => s.status === "handoff").length;
  const stale = sessions.filter(s => s.status === "stale").length;
  const flags = [
    handoffs && (handoffs === 1 ? "Handoff ready" : handoffs + " handoffs ready"),
    stale && (stale === 1 ? "1 quiet session" : stale + " quiet sessions"),
  ].filter(Boolean);
  const prior = $("#pickup");
  const open = prior?.dataset.key === issue.key ? prior.open : flags.length > 0;
  const rows = [];
  const lines = sessions.map(s => {
    const label = {handoff:"Handoff", stale:"No recent heartbeat", running:"Session open", paused:"Paused"}[s.status];
    rows.push(updateRow({label, title:s.actor, detail:s.reason, context:s.session, at:s.last}, "session-" + s.session));
    return [label, s.actor, s.reason, s.session, "last report " + when(s.last)].filter(Boolean).join(" · ");
  });
  for (const t of issue.tasks) {
    if (t.status === "waiting") {
      const w = t.waits.at(-1);
      const label = w.on ? "Waiting on " + w.on : "Needs a look";
      rows.push(updateRow({label, title:"#"+t.id+" "+t.name, detail:w.reason, actor:w.actor, origin:w.origin, at:w.start},
        "pickup-wait-"+t.id+"-"+w.start));
      lines.push(["Waiting on " + (w.on || "unassigned"), "#" + t.id, w.reason, "since " + when(w.start)].join(" · "));
    } else if (t.status === "stale") {
      rows.push(updateRow({label:"Timer expired · Confirm before resuming", title:"#"+t.id+" "+t.name, actor:t.actor,
        origin:t.origin, at:t.expires}, "pickup-task-"+t.id));
      lines.push("Confirm before resuming · #" + t.id + " " + t.name + " · " + t.actor + " · timer expired " + when(t.expires));
    }
  }
  for (const event of highlights) {
    rows.push(updateRow(event, "pickup-" + event.position));
    lines.push([event.label, event.text, event.actor, event.origin || "Source unknown", when(event.at)].join(" · "));
  }
  if (!lines.length) return "";
  const text = [issue.key + " · " + issue.title, issue.done + " of " + issue.total + " tasks done", ...lines].join("\n");
  return `<details id="pickup" data-key="${esc(issue.key)}" ${open ? "open" : ""}>
    <summary>Pick up here <span>Updated ${instant(issue.resume?.changed ?? issue.updated)}</span>
    ${flags.length ? '<strong>' + flags.join(" · ") + '</strong>' : ""}</summary>
    <ul class="pickup-updates">${rows.map(row => "<li>" + row + "</li>").join("")}</ul>
    ${issue.handoffPreview ? "" : `<button class="text-action" id="copy-pickup">Copy handoff</button>
    <span id="pickup-message" role="status"></span>
    <textarea readonly hidden aria-label="Handoff text">${esc(text)}</textarea>`}
  </details>`;
}
function currentWork(issue) {
  if (["paused","delivered"].includes(issue.status)) return "";
  const live = [], quiet = [];
  for (const step of issue.steps) (step.stale ? quiet : live).push(step);
  for (const task of issue.tasks) {
    if (task.status === "active") live.push(task);
    if (task.status === "stale") quiet.push(task);
  }
  function row(item, running) {
    const owner = [...new Set([item.user,item.actor].filter(Boolean))].join(" / ");
    const context = [item.lane || "Task #" + item.id,owner].filter(Boolean).join(" · ");
    const until = Math.max(0,item.expires - issue.at);
    const timing = running ? stopwatch(item.seconds,true,until)
      : item.lane ? "Last report " + instant(item.last) : "Timer expired " + instant(item.expires);
    return `<li><div>${esc(item.name)}<small>${esc(context)}</small></div><div>${timing}</div></li>`;
  }
  function group(items, running) {
    if (!items.length) return "";
    const key = running ? "work-live" : "work-quiet";
    const label = running ? "Working" : "Check status";
    const list = entries => "<ul>" + entries.map(item=>row(item,running)).join("") + "</ul>";
    return `<div class="now work-timers ${running ? "" : "quiet"}">
      <strong>${running ? liveMark : icon("clock")}${label}</strong>
      <div>${list(items.slice(0,3))}
      ${items.length > 3 ? `<details data-evidence="${key}"><summary data-evidence-toggle="${key}">${items.length-3} more ${running ? "working" : "to check"}</summary>${list(items.slice(3))}</details>` : ""}
      </div></div>`;
  }
  return group(live,true) + group(quiet,false);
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
    ${currentWork(issue)}
    ${attentionBar(issue)}
  </section>`;
}
function statusMark(status) {
  if (status === "active" || status === "running") return '<i class="live-ring" aria-hidden="true"></i>';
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
  return `<i class="mark ${tone(status)}" title="${esc(status)}" aria-hidden="true">${image ? icon(image) : ""}</i>`;
}
const when = (at) => stamp(at).toLocaleString([], {month:"short", day:"numeric", hour:"numeric", minute:"2-digit", second:"2-digit"});
const instant = (at) => '<time title="'+esc(stamp(at).toLocaleString())+'">'+esc(when(at))+'</time>';
const liveMark = '<i class="live-ring" role="img" aria-label="Running"></i>';
function shiftAge(seconds) {
  return Number.isFinite(seconds) ? timerText(seconds) : "unknown";
}
function timerText(n) {
  if (n > 0 && n < 1) return "<1s";
  const sec = Math.max(0, Math.floor(n));
  return (sec >= 86400 ? Math.floor(sec/86400) + "d " : "") +
    (sec >= 3600 ? Math.floor(sec/3600)%24 + "h " : "") +
    (sec >= 60 ? Math.floor(sec/60)%60 + "m " : "") + sec%60 + "s";
}
let snapshotTick = performance.now();
let timerRefresh = Infinity;
// An unchanged event revision can outlive a timer. Revalidate once at the
// earliest cutoff, using server-relative time rather than the device clock.
function nextTimerRefresh(snapshot) {
  const issue = snapshot.issue;
  if (!issue || snapshot.demo || ["paused","delivered"].includes(issue.status)) return Infinity;
  let deadline = Infinity;
  for (const step of issue.steps) {
    if (!step.stale) deadline = Math.min(deadline, step.expires);
  }
  for (const task of issue.tasks) {
    if (task.status === "active") deadline = Math.min(deadline, task.expires);
  }
  return snapshotTick + (deadline - issue.at) * 1000;
}
function stopwatch(seconds, live = false, cap = Infinity) {
  const attrs = live && !data.demo && !window.dailiesSnapshot
    ? ` data-clock="${seconds}" data-limit="${cap}" data-tick="${snapshotTick}"` : "";
  const elapsed = attrs ? Math.min((performance.now() - snapshotTick) / 1000, cap) : 0;
  return `<span class="stopwatch"${attrs}>${esc(timerText(seconds + elapsed))}</span>`;
}
function tickClocks() {
  document.querySelectorAll("[data-live-start]:not([data-live-end])").forEach((clock) => {
    clock.textContent = toolTime(Math.max(0, Date.now() / 1000 - Number(clock.dataset.liveStart)));
  });
  if (document.hidden) return;
  const tick = performance.now();
  document.querySelectorAll("[data-clock]").forEach((node) => {
    const elapsed = (tick - Number(node.dataset.tick))/1000;
    node.textContent = timerText(Number(node.dataset.clock) + Math.min(elapsed, Number(node.dataset.limit)));
  });
}
function attachment(item) {
  const {url, category, label} = item;
  let text = label;
  if (category === "issue") {
    const issue = url.match(/^https?:\/\/github\.com\/[^/]+\/([^/]+)\/issues\/(\d+)(?:[/?#]|$)/i);
    text ||= issue ? issue[1] + " issue #" + issue[2] : url;
  } else {
    const match = url.match(/^https?:\/\/github\.com\/[^/]+\/([^/]+)\/pull\/(\d+)/i);
    if (match && (!label || label.includes("#") || label === url)) text = match[1] + " #" + match[2];
    text ||= category === "link" ? url.split("/")[2] : category;
  }
  return `<a class="attachment" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="${esc(url)}">${icon(category==="pr" ? "pr" : "link")}${esc(text)} ↗</a>`;
}
async function inspectBudget(button,key) {
  const report=button.nextElementSibling;
  button.disabled=true;
  report.textContent="Measuring project attachments…";
  try {
    const query=new URLSearchParams({view:"attachment-budget",key});
    const response=await fetch("/api/work?"+query,{headers:{"X-Dailies":"1"}});
    if(!response.ok) throw new Error();
    const {usage,source}=await response.json();
    if(!usage) {
      report.textContent="No project budget currently applies.";
      return;
    }
    const {limit_bytes:limit,stored_bytes:used,over_bytes:over,remaining_bytes:left}=usage;
    report.innerHTML=`<strong class="${usage.warning?"file-pending":""}">${over?spaceSize(over)+" over budget":left?spaceSize(left)+" left":"Budget reached"}</strong>
      <progress aria-label="Project attachment usage" aria-valuetext="${used.toLocaleString()} of ${limit.toLocaleString()} bytes" max="${limit}" value="${Math.min(limit,used)}"></progress>
      <small>${spaceSize(used)} of ${spaceSize(limit)} · ${esc(source)} · This device</small>`;
    button.textContent="Recheck project budget";
  } catch {
    report.textContent="Project usage unavailable. Try again.";
  } finally {
    button.disabled=false;
  }
}
function fileHistory(issue) {
  const files=issue.attachments || [];
  const limits=issue.file_limits;
  if (!files.length && (!limits || limits.source==="Defaults")) return "";
  const previous=$(".issue-files");
  const open=previous?.open && previous.dataset.issue===issue.key;
  const groups=new Map();
  const titles={current:"Current",previous:"Previous",candidate:"Needs review",resolved:"Resolved"};
  for(const file of files) {
    const key=file.file || file.id;
    if(!groups.has(key)) groups.set(key,[]);
    groups.get(key).push(file);
  }
  const pending=files.filter(f=>f.status==="candidate").length;
  const total=files.reduce((n,f)=>n+f.bytes,0);
  const stored=files.reduce((n,f)=>n+(f.stored_bytes??f.bytes),0);
  return `<details class="issue-files" data-issue="${esc(issue.key)}" ${open?"open":""}>
    <summary>Local files · ${groups.size}${pending?` <span class="file-pending"> · ${pending} awaiting review</span>`:""}</summary>
    <p>${files.length} of ${limits?.max_revisions??50} revision slots used · ${stored.toLocaleString()} bytes stored locally${stored<total?" · "+(total-stored).toLocaleString()+" bytes saved":""}</p>
    ${limits?`<p class="${limits.warning || limits.hold || !limits.enabled?"file-pending":""}">${limits.hold || !limits.enabled?"New files paused · ":limits.warning?"Near storage limit · ":""}${esc(limits.source)} · ${limits.max_file_mib} MiB per file · ${limits.max_issue_mib} MiB per issue · ${limits.reserve_mib} MiB free space required${limits.reserved_slots?" · "+limits.reserved_slots+" reserved for conflicts":""}</p>`:""}
    ${limits?.max_project_mib && !window.dailiesSnapshot?`<div class="project-budget">
      <button type="button" class="text-action" data-budget="${esc(issue.key)}">Check project budget</button>
      <div role="status">${spaceSize(limits.max_project_mib*1048576)} for local attachments across this project</div>
    </div>`:""}
    ${Array.from(groups.values(), revisions=>`<section>
      ${revisions.map(file=>`<div class="file-version">
        <div><strong>${esc(file.name)}</strong> <b class="${file.status==="candidate"?"file-pending":""}">${file.unavailable?"Unavailable":esc(titles[file.status]||"Current")}</b></div>
        <small>${file.bytes.toLocaleString()} bytes${file.at?" · "+instant(file.at)+" · "+esc(file.author)+" · "+esc(file.origin||"Unknown source"):""}</small>
        ${file.reason?`<p>${esc(file.reason)}</p>`:""}
        ${file.pin?`<p class="file-pin">Pinned · ${esc(file.pin.reason)} · ${esc(file.pin.author)} · ${instant(file.pin.at)}</p>`:""}
        <code>${esc(file.id)}</code>
        ${!data.demo && !window.dailiesSnapshot?`<button class="text-action" data-discuss-file="${esc(file.id)}">Discuss revision</button>`:""}
        ${file.parents?.length?`<small>Based on ${file.parents.map(id=>esc(id.slice(0,8))).join(" + ")}${file.copied_from?" · Copied from "+esc(file.copied_from.slice(0,8)):""}</small>`:""}
      </div>`).join("")}</section>`).join("")}
    <p>Use <code>dailies attach</code> with the issue key and <code>--compare ID ID</code> to compare two revisions. Use <code>--get ID --output FILE</code> to save a copy outside protected workspaces.</p>
  </details>`;
}

function actionButton(action, task, text) {
  return `<button class="task-action" data-action="${action}" data-task="${task || ""}">${text}</button>`;
}
function waitHistory(task) {
  const waits = task.waits || [];
  const latest = waits.at(-1);
  if (!latest) return "";
  const current = latest.end == null;
  const currentLabel = latest.on?.toLowerCase() === data.viewer?.toLowerCase() && latest.on
    ? "Needs you" : latest.on ? "Waiting on " + latest.on : "Waiting";
  const total = waits.reduce((seconds, wait) => seconds + wait.seconds, 0);
  const partial = waits.some(wait => wait.seconds === null);
  const length = (seconds, open) => seconds === null ? "unknown" : stopwatch(seconds, open);
  const rows = waits.map(wait => {
    const open = wait.end == null;
    const title = wait.on ? "Assigned to " + wait.on : "Unassigned";
    const dates = `Began ${instant(wait.start)}${open ? " · Still waiting" : " · Ended " + instant(wait.end)}`;
    return `<li><div class="wait-title"><strong>${open ? "Current wait" : "Earlier wait"}</strong>
      <span>${length(wait.seconds,open)}</span></div>
      <div class="wait-person">${esc(title)}</div>
      <div class="wait-dates">${dates}</div>
      ${updateEvidence(wait.reason, "wait-"+task.id+"-"+wait.start)}
      <small>${esc([wait.actor, wait.origin || "Source unknown"].filter(Boolean).join(" · "))}</small></li>`;
  }).join("");
  return `<div class="wait-status">
    ${current ? `<span>${esc(currentLabel)} · ${latest.seconds === null ? "time unknown" : stopwatch(latest.seconds,true) + " this wait"}</span>` : ""}
    <span>${partial ? `${stopwatch(total,false)} known waiting · part of the time is not known` : `${stopwatch(total,current)} total waiting`}</span></div>
    <details class="wait-history" data-wait="${task.id}">
      <summary data-wait-toggle="${task.id}">Wait history <span>${waits.length} ${waits.length===1 ? "wait" : "waits"}</span></summary>
      <ol>${rows}</ol></details>`;
}
function taskRow(t, scoped, indent) {
  const active = t.status === "active", waiting = t.status === "waiting";
  const paused = t.paused_at != null;
  const state = paused ? "Paused" : {todo:"Not started", active:"Working", stale:"Stale", suspended:"Suspended",
      done:"Done", waiting:"Waiting", dropped:"Dropped", failed:"Failed"}[t.status];
  const clock = [];
  if (t.started != null) clock.push("Task started "+instant(t.started));
  else if (t.finished != null) clock.push("Start not recorded");
  if (t.status === "stale") clock.push("Timer expired "+instant(t.expires));
  if (paused) clock.push("Paused "+instant(t.paused_at));
  if (t.finished != null) clock.push("Finished "+instant(t.finished));
  const actions = [];
  if (!scoped && !data.demo) {
    if (!window.dailiesSnapshot) actions.push(`<button class="task-action" data-discuss-task="${t.id}">Discuss</button>`);
    if (!window.dailiesSnapshot) actions.push(actionButton("correct",t.id,"Correct title"));
    actions.push(actionButton("link",t.id,icon("plus")+" Link"));
    const otherOwner = t.actor !== data.viewer || (t.user && t.user !== data.viewer);
    if (active && otherOwner) {
      actions.push("<small>Working under " + esc([t.user,t.actor].filter(Boolean).join(" / ")) + "</small>");
    } else if (!["done","dropped","suspended","group"].includes(t.status) && issueOpen()) {
      if (waiting) actions.push(actionButton("pause",t.id,"End wait"));
      else if (active) actions.push(actionButton("pause",t.id,"Pause"));
      else actions.push(actionButton("start",t.id,t.started!=null ? "Resume" : "Start"));
      if (t.status !== "stale" || !otherOwner)
        actions.push(actionButton("wait",t.id,waiting ? "Assign" : "Wait"));
    }
  }
  const answer = !scoped && issueOpen() && waitsForMe(t) ? answerFor(data.issue, t, "task") : "";
  return `<div class="task tracked ${tone(t.status)}" data-focus-task="${t.id}" tabindex="-1">${indent}${statusMark(t.status)}
    <div class="task-body">
      <div class="task-first"><span title="Task #${t.id}">${esc(t.name)}</span>
        <strong>${esc(state)}${t.seconds===null ? " · time unknown" : t.started!=null ? " · "+stopwatch(t.seconds,active,Math.max(0,t.expires-(data.issue?.at || data.now)))+(waiting ? " active" : "") : ""}</strong>
      </div>
      ${t.answer ? `<small>${esc(t.answer.question)}</small><small>${esc(t.answer.by)} answered: ${esc(t.detail)}</small>` : t.detail ? "<small>"+esc(t.detail)+"</small>" : ""}
      ${clock.length ? '<small class="task-dates">'+clock.join(" · ")+"</small>" : ""}
      ${waitHistory(t)}
      <div class="task-tools">${(t.links||[]).map(attachment).join("")}
        <small class="task-source">${esc([...new Set([t.user,t.actor,t.origin || "Source unknown"].filter(Boolean))].join(" · "))}</small>
        <div class="actions">${answer}${actions.join("")}</div></div>
    </div></div>`;
}
function issueOpen() { return !data.issue.delivery.finished && data.issue.status !== "paused"; }
function attentionBar(issue) {
  const waits = issue.tasks.filter(t=>t.status==="waiting").map(t=>t.waits.at(-1));
  const reasons = issue.blocked.filter(b=>!waits.some(w=>(w.reason||w.name)===b));
  const other = [...new Set([...reasons,issue.delivery.waiting?.reason,issue.gate?.hold].filter(Boolean))];
  return waits.map(w=>{
    const mine = w.on && w.on.toLowerCase()===data.viewer.toLowerCase();
    const title = mine ? "Needs you" : w.on ? "Waiting on "+esc(w.on) : "Needs a look";
    return `<div class="now blocked wait-call">${icon("alert")}<strong>${title}</strong>
       <span>${esc(w.reason)}<small>#${w.task} · ${esc(w.actor)} · ${esc(w.origin || "Source unknown")} · since ${instant(w.start)}</small></span>
       ${stopwatch(w.seconds,true)}
       ${!issueOpen() ? "" : mine ? answerFor(issue, issue.tasks.find(t=>t.id===w.task), "bar") : data.demo ? "" : actionButton("wait",w.task,"Assign")}</div>`;
  }).join("") + (other.length ? `<div class="now blocked">${icon("alert")}<strong>Needs a look</strong>
    <ul class="attention-evidence">${other.map(reason => `<li>${updateEvidence(reason, "attention-" + reason)}</li>`).join("")}</ul>
    </div>`:"");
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
      if (t.links?.length) items.push('<div class="task-tools">'+t.links.map(attachment).join("")+'</div>');
      if (open) for (const id of [...t.children].reverse()) queue.push([tasks.get(id), depth + 1]);
    } else {
      items.push(taskRow(t, scoped, indent));
    }
  }
  return items.join("") || '<p class="quiet">No tasks yet. Add one with <code>dailies add</code>.</p>';
}
function reviewChecklist(gate) {
  if (!gate) return "";
  const decisions = gate.prs.map((pr) => `
    <div class="review-checks">
      <h3>${esc(pr.ref)} · ${pr.score}%</h3>
      <small>Reported head · ${pr.head ? esc(pr.head.slice(0,12)) : "unknown"} · policy ${esc(gate.revision)}</small>
      ${pr.blocked_by_changes ? '<p class="attention">Changes requested</p>' : ""}
      ${pr.checks.map((row) => `<div class="task">
        ${statusMark(row.status === "pass" ? "done" : row.status === "fail" ? "failed" : "todo")}
        <span>${esc(row.check)}<small>${esc(row.source)} · ${row.weight} points${pr.advice[row.check] ? " · AI advice recorded" : ""}</small></span>
        <small>${esc(word(row.status))}</small>
      </div>`).join("")}
    </div>`).join("");
  return `<p>${esc(gate.stage)} gate · ${gate.passed ? "Passed" : "Pending"}</p>${decisions}`;
}
function activity(issue) {
  const stages = issue.stages
    .map(
      (s) => `<div class="task">${statusMark(s.status)}
    <span>${esc(s.name)}<small>${esc(s.detail)}</small></span><small>${esc(word(s.status))} · ${duration(s.seconds)}</small></div>`,
    )
    .join("");
  const steps = issue.flows
    .map(
      (flow) =>
        `<h3>${esc(flow.lane)}</h3>` +
        flow.steps
          .map(
            (s) => `
    <div class="task">${statusMark(s.status)}<span>${esc(s.name)}</span><small>${esc(word(s.status))} · ${duration(s.seconds)}</small></div>`,
          )
          .join(""),
    )
    .join("");
  return (
    `<p>Active ${duration(issue.times.active)} · Paused ${duration(issue.times.paused)} · Waiting ${esc(timerText(issue.times.waiting))} · Elapsed ${duration(issue.times.elapsed)}${issue.times.partial ? " · Part of the time is not known" : ""}</p>` +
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
    <small>${p.url ? attachment({url:p.url,category:"pr",label:p.ref}) : esc(p.ref)} · ${esc(p.author)} · ${esc(p.origin || "Source unknown")}</small><small>First seen ${instant(p.created)} · ${p.merged_at != null ? "Merged "+instant(p.merged_at) : "Updated "+instant(p.updated)}</small>
    ${p.tasks?.length ? `<small>Tasks ${p.tasks.map((id) => "#" + esc(id)).join(", ")}</small>` : ""}
    </span><small>${esc(word(p.status))}</small></div>`,
      )
      .join("") || '<p class="quiet">No pull requests linked.</p>'
  );
}
function withdrawalStatus(key, note, trigger) {
  const dialog = document.createElement("dialog");
  dialog.id = "withdrawal-report";
  dialog.setAttribute("aria-labelledby", "withdrawal-title");
  dialog.innerHTML = `<div class="receipt-head"><strong>${esc(key)} · Note withdrawn</strong>
    <button class="text-action" autofocus>Close</button></div>
    <h2 id="withdrawal-title">Withdrawal delivery</h2>
    <p role="status">Checking named hooks…</p>
    <ul></ul>
    <p>Hook acceptance cannot confirm deletion. Check with each recipient. Earlier deliveries, exports and other copies may be missing.</p>`;
  document.body.append(dialog);
  const summary = dialog.querySelector("[role=status]");
  const list = dialog.querySelector("ul");
  const params = new URLSearchParams({view:"withdrawal", key, note});
  let controller, timer;
  async function refresh() {
    controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      const response = await fetch("/api/work?" + params, {
        headers: {"X-Dailies":"1"}, signal:controller.signal, cache:"no-store"
      });
      if (!response.ok) throw new Error();
      const {recipients} = await response.json();
      const accepted = recipients.filter(r => r.status === "hook accepted").length;
      const message = recipients.length
        ? `${accepted} of ${recipients.length} hooks accepted the withdrawal`
        : "No named hooks identified";
      const rows = recipients.map(r => {
        const filtered = r.status === "filtered";
        const sent = r.status === "hook accepted";
        const uncertain = r.status === "unconfirmed";
        const hint = uncertain ? "No receipt for this withdrawal. Confirm with the recipient." :
          filtered ? "Subscription excludes this withdrawal. Contact the recipient." :
          sent ? "Check removal with the recipient." : "Check the receiver and retry when authorized.";
        const when = r.attempted == null ? "Earlier delivery possible" :
          "First send attempt · " + date(r.attempted) + " · " + time(r.attempted);
        return `<li><div><strong>${esc(r.hook)}</strong>
          <b class="${sent ? "accepted" : ""}">${filtered ? "Filtered" : sent ? "Hook accepted" : uncertain ? "Unconfirmed" : "Pending"}</b></div>
          <small>${esc(when)}</small><span>${hint}</span></li>`;
      }).join("");
      if (summary.textContent !== message) summary.textContent = message;
      if (list.innerHTML !== rows) list.innerHTML = rows;
    } catch {
      list.replaceChildren();
      summary.textContent = "Delivery status unavailable. Retrying…";
    }
    clearTimeout(timeout);
    if (dialog.open) timer = setTimeout(refresh, 5000);
  }
  dialog.onclose = () => {
    clearTimeout(timer);
    controller.abort();
    dialog.remove();
    document.getElementById(trigger)?.focus({preventScroll:true});
  };
  dialog.querySelector("button").onclick = () => dialog.close();
  dialog.showModal();
  refresh();
}

function timeline(issue) {
  const events = issue.events
    .map((e) => {
      const shape =
        {
          begin: "play",
          stage: "stage",
          end: updateOutcomes[e.outcome]?.[1] === "warning" ? "pulse" : "check",
          pr: "pr",
          start: "play",
          done: "check",
          add: "plus",
          note: "note",
        }[e.kind] || "pulse";
      const label = e.kind === "pr" ? "Pull request" : e.kind === "stage" ? "Delivery stage" : e.label;
      return `<li class="event ${shape}"><i>${icon(shape)}</i><div>
      ${updateRow({...e,label}, "timeline-" + e.position)}
      ${e.withdrawal && !data.demo && !window.dailiesSnapshot ? `<button id="delivery-${e.position}" class="text-action" aria-haspopup="dialog" data-withdrawal="${esc(e.withdrawal)}">Check delivery</button>` : ""}</div></li>`;
    })
    .join("");
  return `<div class="timeline"><h2>What happened</h2><ol>${events}</ol>
    ${issue.events.length === historyLimit && historyLimit < 1000 ? '<button id="more">Show earlier activity</button>' : ""}</div>`;
}

const sourceNames = {jira: "Jira", github: "GitHub"};
function sourceStatuses(rows) {
  if (!rows?.length) return "";
  return `<section class="source-statuses" aria-label="Jira and GitHub status">${rows.map((row) => {
    const checked = row.checked_at === null ? "Never checked" : `Checked ${lastUpdate(row.checked_at, "Checked")}`;
    const note = row.state === "failed"
      ? `<strong>Couldn’t check ${sourceNames[row.source]}</strong> ${lastUpdate(row.failed_at, "Tried")} · ${esc(row.reason)} · Last good check: ${row.checked_at === null ? "none" : lastUpdate(row.checked_at, "Checked")}`
      : checked;
    const old = row.state === "old" || row.state === "failed";
    return `<div class="source-status"><div>
      <a href="${esc(row.link)}" target="_blank" rel="noopener noreferrer">${sourceNames[row.source]} · ${esc(row.name)} ↗</a>
      <small>${row.status ? `Changed by ${esc(row.changed_by)} ${lastUpdate(row.changed_at, "Changed")} · ` : ""}${note}</small></div>
      <span class="status ${old || row.state === "unchecked" ? "warning" : "neutral"}">${row.status ? esc(row.status) : "Not reported"}${old ? " · old" : ""}</span></div>`;
  }).join("")}</section>`;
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

function preflightRow(rule, report, hold) {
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
  // A held receipt can be stale because of a PR update or conflicting observations.
  const verdict = state === "stale" && hold ? "Stale evidence" : preflightStates[state];
  const label = preflightNames[name] || name.replaceAll("_", " ");
  const uncovered = name === "changed_lines" ? report?.uncovered : [];
  const stripeCount = coverage?.head[1] ? Math.round(50 * coverage.head[0] / coverage.head[1]) : 0;
  const stripe = name === "changed_lines" && coverage?.head[1]
    ? `<div class="preflight-stripe" aria-hidden="true">${Array.from({length: 50}, (_, i) => `<i class="${i < stripeCount ? "covered" : "uncovered"}"></i>`).join("")}</div>` : "";
  return `<div class="preflight-row">
    <div><strong>${esc(label)}</strong><small>${ruleParts.filter(Boolean).join(" · ")}${testNote ? ` · ${testNote}` : ""}</small></div>
    <span class="status ${state === "pass" ? "neutral" : state === "fail" ? "warning" : "neutral"}">${tests?.failed && state === "fail" ? `${tests.failed} failed` : verdict}</span>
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
      <small>Reported results · Checkout unchecked · ${report.pr ? esc(report.pr) : "No linked PR"}</small>
      <small>Target <code>${esc(report.target_ref)} @ ${esc(report.target.slice(0, 12))}</code> · Reported ${esc(new Date(report.observed_at).toLocaleString())}</small>` : ""}
      <div class="preflight-verdict ${ready ? "ready" : ""}"><h2>${hold ? "Readiness on hold" : ready ? "Recorded checks pass" : report ? `${blocking} required ${blocking === 1 ? "check" : "checks"} outstanding` : "Waiting for local evidence"}</h2>
      <small>${hold ? esc(hold) : report ? "Check your current worktree with the Preflight CLI before pushing." : "Import a receipt with dailies preflight FEATURE --from FILE."}</small></div>
      ${checks.filter(({mode}) => mode !== "disabled").map((rule) => preflightRow(rule, report, hold)).join("")}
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

function dependencyTasks(requirement) {
  if (!requirement?.tasks?.length) return "";
  return `<ul class="dependency-tasks" aria-label="Affected tasks">${requirement.tasks.map(task=>{
    const waiting = task.status === "waiting";
    const state = waiting
      ? `Waiting${task.on ? " on " + task.on : ""} since ${when(task.since)}`
      : ({todo:"Not started",active:"Working",group:"Task group",dropped:"Removed from scope",stale:"Update overdue"})[task.status] || task.status;
    return `<li><span>#${esc(task.id)} · ${esc(task.name)}</span><small class="${waiting ? "attention" : ""}">${esc(state)}</small></li>`;
  }).join("")}</ul>`;
}

function dependencyView(graph) {
  if (!graph) return "";
  const {needs,impact,limit,offset} = graph;
  const jump = key => `<button class="text-action" data-key="${esc(key)}" data-cross-project data-issue-project="">${esc(key)}</button>`;
  const compact = ref => ref.replace("https://github.com/","").replace("/issues/","#").replace("https://","").replace("/browse/"," / ");
  const target = row => row.local ? jump(row.local) : row.target.startsWith("https://")
    ? `<a href="${esc(row.target)}" target="_blank" rel="noopener noreferrer" title="${esc(row.target)}">${esc(compact(row.target))} ↗</a>`
    : esc(row.target);
  return `<section class="dependency-list"><h2>Depends on · ${needs.length}</h2>
    ${needs.map(row=>`<div><b>${esc(row.condition)}</b>
      <div class="dependency-status">${target(row)} <span>${esc(row.state)}</span></div>
      ${dependencyTasks(row.requirements?.[0])}
      ${row.requirements?.length > 1 ? `<ul>${row.requirements.slice(1).map(requirement=>`<li>${esc(requirement.condition)} <small>${esc(compact(requirement.target))}</small>${dependencyTasks(requirement)}</li>`).join("")}</ul>` : ""}
      ${(row.ambiguous_refs || []).map(ref=>`<div><small>Ambiguous team report ignored · ${esc(compact(ref))}</small></div>`).join("")}
      ${row.reports ? `<small>${esc(row.reporters.join(", "))} · ${row.reports} report${row.reports===1?"":"s"} · latest ${esc(stamp(row.published).toLocaleString())}</small>` : ""}
      </div>`).join("")}
    ${needs.length ? '<p class="quiet">Check each condition before resuming. Reports never close tasks.</p>' : ""}
    <h2 tabindex="-1" id="dependent-heading">Blocks · ${impact.total}</h2>
    <small>${impact.direct} direct · ${impact.indirect} indirect across local projects</small>
    ${impact.cycle_members ? `<div class="dependency-status">
      <strong class="attention">Issues in cycles · ${impact.cycle_members}</strong>
      ${impact.items.some(item=>item.cycle_via) ? "" : `<button class="text-action" data-dependency-page="${impact.first_cycle_offset}">Show first cycle</button>`}
    </div>` : ""}
    ${impact.total ? '<p class="quiet">Task progress belongs to each dependent. Check its requirements separately.</p>' : ""}
    ${impact.items.map(item => `<div>
      <div class="dependency-status">${jump(item.key)} <b>${esc(item.title)}</b></div>
      <div class="dependency-status"><small>${esc(item.project)}</small>
        ${item.distance === 1 ? "<small>Direct</small>" : `<small>${item.distance} links via ${jump(item.via)}</small>`}
        <small>${item.total ? `${item.done} of ${item.total} ${item.total === 1 ? "task" : "tasks"} done` : "No tasks planned"}</small>
        ${item.cycle_via ? `<strong class="attention">${item.cycle_via === item.key ? "Self-reference" :
          `${item.cycle ? "Cycle with selected issue" : "Separate cycle"} via ${jump(item.cycle_via)}`}</strong>` : ""}
      </div>
      <div class="dependency-requirements">
        <small>Needs from ${esc(item.via)}</small>
        ${item.conditions.map((condition,i)=>`<div>${esc(condition)}${dependencyTasks(item.requirements?.[i])}</div>`).join("")}
      </div></div>`).join("")}
    ${impact.total>limit || offset ? `<div class="pager"><button data-dependency-page="${Math.max(0,offset-limit)}" ${offset?"":"disabled"}>Previous issues</button>
      <button data-dependency-page="${offset+limit}" ${offset+limit<impact.total?"":"disabled"}>More issues</button></div>` : ""}
    </section>`;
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
    ${dependencyView(tree.dependencies)}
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
  redraw($("#tasks"), tasksView(issue), issue.key);
  redraw($("#panel"), tab === "Tasks" ? "" : tab === "Delivery" ? activity(issue)
    : tab === "Repositories" ? repositoryView(issue.repositories)
    : tab === "Preflight" ? preflightView(issue.preflight)
    : tab === "Hierarchy" ? hierarchyView(issue.hierarchy) : pulls(issue), issue.key + "\n" + tab);
  $("#panel").hidden = tab === "Tasks";
  document
    .querySelectorAll("[data-tab]")
    .forEach((b) => b.setAttribute("aria-expanded", b.dataset.tab === tab));
}

function workspaceItems(items) {
  if (!items.length) return '<p class="quiet">No recorded blockers or review requests.</p>';
  return `<div class="workspace-lines">${items.map((item) => `
    <button class="workspace-line" data-cross-project data-issue-project="${esc(item.project)}" data-key="${esc(item.key)}">
      <span><span class="code">${esc(item.key)}</span> <strong>${esc(item.title)}</strong>
        <small>${esc(item.text)}</small></span><span class="quiet">${icon("right")}</span>
    </button>`).join("")}</div>`;
}

function issueMilestones(issue) {
  if (!issue.milestones?.length) return "";
  return `<nav class="issue-milestones" aria-label="Milestones for this issue">
    <span>Milestones · tasks in this issue</span>
    ${issue.milestones.map(group => `<button class="text-action" data-journey="${esc(milestoneId(group))}"
      data-member="${esc(issue.key)}" data-issue-project="${esc(issue.project)}">
      <strong>${esc(group.name)}</strong><span>${group.done} of ${group.total} done</span>${icon("right")}
    </button>`).join("")}
  </nav>`;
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

function taskEffort(f) {
  if (!f) return "";
  if (f.scope_changed) return "Review changed scope before estimating";
  if (f.unplanned) return "No estimate · " + f.unplanned + " issues without tasks";
  if (f.serial) {
    const range = values => `<span class="effort-range">${rangeText(values)}</span>`;
    const other = f.unfinished === 1 ? "" : " sequential · " + range(f.parallel) + " fully parallel";
    return "Task time · " + range(f.serial) + other;
  }
  if (!f.unfinished) return "No remaining planned tasks";
  const gaps = Object.entries(f.gaps).map(([name,count]) => esc(name) + " × " + count);
  return "No estimate · " + gaps.join(" · ");
}

function projectEffort(f) {
  return f ? `<div class="journey-time"><b>${taskEffort(f)}</b>
    <small>${f.serial ? "Assumes uninterrupted work. Future waits and delivery are excluded." :
    f.gaps.Learning ? "Estimates need three timed completions per unfinished issue." :
    "Task time and delivery are tracked separately."}</small></div>` : "";
}

function milestoneDetail(groups, scope) {
  const group = groups.find((item) => milestoneId(item) === expanded);
  if (!group) return "";
  return `<button class="text-action all-milestones" data-up-milestone>↑ All milestones</button>
    <h3 id="milestone-title" tabindex="-1">${esc(group.name)}</h3><p class="quiet">${esc(group.goal)}</p>
    ${group.added ? `<p class="quiet">${addedTasks(group)}</p>` : ""}
    ${group.scopeChanged ? '<p class="attention">Approved scope changed. Review the milestone plan.</p>' : ""}
    <div class="workspace-lines">${group.issues.map((issue) => {
      const open = taskIssue === issue.key;
      const scopeKey = scope?.issue === issue.key && scope.milestone === expanded
        ? JSON.stringify([projectName, scope.milestone, scope.issue, scope.page]) : "";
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
        ${open ? `<div id="scoped-tasks" data-task-scope="${esc(scopeKey)}">${milestoneTaskTree(scope)}</div>` : ""}
      </div>`;
    }).join("")}</div>
    ${group.window ? `<nav class="issue-milestones" aria-label="Milestone issues">
      ${group.window.previous ? `<button class="text-action" data-window-issue="${esc(group.window.previous)}">Previous issues</button>` : ""}
      <span>${group.window.start + 1}–${group.window.start + group.issues.length} of ${group.issueCount} issues</span>
      ${group.window.next ? `<button class="text-action" data-window-issue="${esc(group.window.next)}">Next issues</button>` : ""}
    </nav>` : ""}
    ${group.issueCount ? "" : '<p class="quiet">No current tasks in this group.</p>'}`;
}

function addedTasks(group) {
  return group.added ? `${group.added} task${group.added === 1 ? "" : "s"} added since approval` : "";
}
function unclearTasks(count) {
  return count ? `<p class="quiet">${count} new ${count === 1 ? "task fits" : "tasks fit"} more than one milestone. Choose in the next plan.</p>` : "";
}

function milestoneRow(group) {
  const key = milestoneId(group);
  const segments = [
    ["done", group.done],
    ["blocked", group.blocked],
    ["remaining", group.left - group.blocked],
  ];
  return `<button class="milestone-row" data-milestone="${esc(key)}" aria-controls="milestone-detail" aria-expanded="${expanded === key}">
    <strong>${esc(group.name)}<small class="goal-effort">${[taskEffort(group.forecast), addedTasks(group)].filter(Boolean).join(" · ")}</small>${group.scopeChanged ? ' <span class="attention">· Scope changed</span>' : ""}</strong>
    <span class="milestone-track" aria-hidden="true">${segments.filter(([, count]) => count > 0).map(([status, count]) => `
      <progress class="${status}" max="${group.total}" value="${count}"></progress>`).join("")}</span>
    <span>${group.done} / ${group.total}${group.blocked ? ` <small class="attention">· ${group.blocked} stuck</small>` : ""}</span>
    ${icon("right")}
  </button>`;
}

function comparisonResults(report) {
  function score(label, group) {
    return `<div><b>${label}</b><strong>${group.left} left</strong>
      <span>${group.done} of ${group.total} done${group.percent == null ? "" : " · "+group.percent+"%"}</span>
      ${group.percent == null ? "" : `<progress aria-label="${label} task progress" value="${group.done}" max="${group.total}"></progress>`}
      <span>${group.blocked} stuck${group.retired ? " · "+group.retired+" retired" : ""}</span></div>`;
  }
  function tally(name, group) {
    if (!name) return "—";
    return `${group.done}/${group.total}${group.percent == null ? "" : " · "+group.percent+"%"}${group.retired ? " · Scope changed" : ""}`;
  }
  return `<div class="compare-totals">
    ${score(report.approved ? "Approved "+esc(report.approved) : "No approval",report.before)}
    ${score("Proposed", report.proposed)}
    </div>
    <p class="compare-change"><b>${report.entered.total} added</b> (${report.entered.done} already done)
      · ${report.exited.total} removed · ${report.moved} moved within selection</p>
    ${report.milestones.length ? `<table><thead><tr><th scope="col">Milestone</th><th scope="col">Approved</th><th scope="col">Proposed</th></tr></thead>
    <tbody>${report.milestones.map(item => {
      const old = item.before_name, next = item.proposed_name;
      const name = old && next && old !== next ? old+" → "+next : next || old;
      return `<tr><th scope="row">${esc(name)}</th>
        <td>${old ? tally(old,item.before) : "New"}</td>
        <td>${next ? tally(next,item.proposed) : "Removed"}</td></tr>`;
    }).join("")}</tbody></table>` : "<p>No named milestones in either plan.</p>"}
    <p>Unassigned in project · ${report.unassigned.before.total} → ${report.unassigned.proposed.total}</p>
    <p class="quiet">Both plans use the same task statuses. Check delivery separately.</p>`;
}

function comparePlan() {
  const project = projectName, releases = [...roadmapScope()];
  const dialog = document.createElement("dialog");
  dialog.id = "plan-compare";
  dialog.setAttribute("aria-labelledby","compare-title");
  dialog.innerHTML = `<div class="ledger-title"><h2 id="compare-title">Compare plan</h2>
      <button class="text-action">Close</button></div>
    <p><b>${esc(project)}</b> · ${releases.length ? releases.length+" selected" : "All milestones"}</p>
    <label class="proposal-picker"><span>Choose YAML proposal</span>
      <input type="file" id="proposal-file" accept=".yaml,.yml" aria-describedby="proposal-help" autofocus>
    </label>
    <p class="quiet" id="proposal-help">Up to 1 MiB. Checked on this computer. No draft saved or applied.</p>
    <p role="status"></p><div id="comparison-results"></div>`;
  document.body.append(dialog);
  const input = dialog.querySelector("input"), status = dialog.querySelector("[role=status]");
  const results = dialog.querySelector("#comparison-results");
  let pending;
  dialog.querySelector("button").onclick = () => dialog.close();
  dialog.onclose = () => {
    pending?.abort();
    dialog.remove();
    if (view === "portfolio" && projectName === project) $("#compare-plan")?.focus({preventScroll:true});
  };
  input.onchange = async () => {
    pending?.abort();
    const request = pending = new AbortController();
    const file = input.files[0];
    input.value = "";
    results.replaceChildren();
    status.textContent = "";
    dialog.querySelector(".proposal-picker span").textContent = "Choose YAML proposal";
    if (!file) return;
    if (!file.size || file.size > 1048576 || !/\.ya?ml$/i.test(file.name)) {
      status.textContent = "Choose a nonempty .yaml or .yml file up to 1 MiB.";
      return;
    }
    status.textContent = "Comparing task assignments…";
    try {
      const proposal = new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
      if (request.signal.aborted || !dialog.open) return;
      const response = await fetch("/api/milestones/compare", {
        method:"POST", headers:{"X-Dailies":"1","Content-Type":"application/json"},
        signal: request.signal, body:JSON.stringify({project,releases,proposal})
      });
      const report = await response.json();
      if (request.signal.aborted || !dialog.open) return;
      if (!response.ok) {
        status.textContent = report.error;
        return;
      }
      results.innerHTML = comparisonResults(report);
      dialog.querySelector(".proposal-picker span").textContent = "Choose another proposal";
      status.textContent = "Snapshot · "+new Date().toLocaleTimeString()+" · Select the file again to refresh.";
    } catch {
      if (!request.signal.aborted) status.textContent = "Could not read the comparison. Check the UTF-8 file and local server, then try again.";
    }
  };
  dialog.showModal();
}

function releasePager(section) {
  return section.pages > 1 ? `<div class="release-pager">
        <button id="release-prev" data-release-page="${section.page-1}" ${section.page===1?"disabled":""}>Previous</button>
        <span>Page ${section.page} of ${section.pages}</span>
        <button id="release-next" data-release-page="${section.page+1}" ${section.page===section.pages?"disabled":""}>Next</button>
      </div>` : "";
}

function remainingTasks(section) {
  if (!section) return "";
  const rows = section.items.map(t => {
    const status = statusLabels[t.status] || (t.status === "todo" ? "To do" : t.status);
    return `<button class="release-issue open-milestone-issue" data-remaining-task="${esc(t.key)}:${Number(t.task)}" data-cross-project
      data-issue-project="${esc(projectName)}" data-key="${esc(t.key)}">
      <span><small>${esc(t.milestone_name)} · ${esc(t.key)} #${Number(t.task)}</small>
      <b>${esc(t.name)}</b></span><small class="${tone(t.status)}">${esc(status)}</small>
      <span aria-hidden="true">→</span></button>`;
  }).join("");
  return `<div class="release-results remaining-tasks">
    <p>${section.count ? "Remaining tasks · Open an issue to see its tasks" : "No unfinished tasks in the current selection."}</p>
    ${rows}${releasePager(section)}
  </div>`;
}

function releaseIssues(roadmap) {
  const delivery = roadmap.delivery;
  if (!delivery) return "";
  const section = roadmap.delivery_page;
  const counts = {unknown:delivery.unplanned, pending:delivery.pending, delivered:delivery.delivered};
  const buttons = Object.entries(counts).map(([key, count]) =>
    `<button id="release-${key}" data-release-filter="${key}" aria-expanded="${section?.filter === key}">
      ${deliveryLabels[key]} <b>${Number(count)}</b></button>`).join("");
  let list = "";
  if (section) {
    const rows = section.items.map(item =>
      `<button class="release-issue" aria-label="Open Delivery for ${esc(item.key)} ${esc(item.title)}" data-key="${esc(item.key)}" data-open-delivery data-cross-project data-issue-project="${esc(projectName)}">
        <span><b>${esc(item.key)}</b> ${esc(item.title)}</span><small>${Number(item.done)}/${Number(item.total)} done</small>
        <span aria-hidden="true">→</span></button>`).join("");
    list = `<div class="release-results">
      <p>${Number(section.count)} matching · Tasks in selection · Delivery for the whole issue</p>
      ${rows || '<p class="quiet">No matching issues in this selection.</p>'}
      ${releasePager(section)}
    </div>`;
  }
  return `<div class="release-inspector">
    <div class="release-options" role="group" aria-label="Show issues by delivery">${buttons}</div>${list}
  </div>`;
}

function releaseRoadmap({plan, roadmap}) {
  if (window.dailiesSnapshot) return "";
  const compare = data.demo ? "" : '<button id="compare-plan" class="text-action" aria-haspopup="dialog">Compare plan</button>';
  if (!plan.approved && !roadmap) return compare;
  const available = plan.groups.filter(g => g.id);
  const delivery = roadmap?.delivery;
  const selected = new Set(roadmap?.included);
  const missing = new Set(roadmap?.missing);
  const blocked = available.filter(g => selected.has(g.id) && g.blocked);
  const review = roadmap && (roadmap.missing.length || roadmap.changed.length);
  return `<section class="release-roadmap" aria-label="Release roadmap">
    <div class="ledger-title"><h2>Release roadmap</h2>
      ${compare}
      ${roadmap ? '<button id="reset-roadmap" class="text-action">Clear selection</button>' : ""}</div>
    <div aria-live="polite">${roadmap ? `
      ${review ? '<p class="attention">Review scope · Missing or changed milestones. Counts cover current tasks only.</p>' : ""}
      <div class="journey-score">
        <div><strong>${roadmap.percent == null ? "—" : roadmap.percent+"%"}</strong><span>Tasks done</span></div>
        <div><b>${roadmap.done} of ${roadmap.total} tasks · <button class="release-count" id="release-remaining" data-release-filter="remaining" aria-expanded="${!!roadmap.remaining_page}" aria-label="Show remaining tasks, ${roadmap.left} left">${roadmap.left} left</button> · <span class="release-count">${roadmap.blocked} stuck</span></b>
          ${roadmap.percent == null ? "" : `<progress aria-label="Selected task progress" value="${roadmap.done}" max="${roadmap.total}"></progress>`}
          <span class="release-activity">${roadmap.finished_today} finished today · ${roadmap.active} working · ${roadmap.stale} stale</span>
          <span>${selected.size + missing.size} selected${missing.size ? ` · ${missing.size} missing` : ""}</span></div>
      </div>
      ${remainingTasks(roadmap.remaining_page)}
      ${delivery ? `<div class="release-delivery">
        ${!delivery.issues ? "No issues in current scope" : delivery.issues === delivery.unplanned
          ? `<b>Delivery unknown</b><span>${delivery.issues} without stages</span>`
          : `<b>${delivery.delivered} of ${delivery.issues} issues delivered</b>
          <span>${delivery.pending} with stages left · ${delivery.unplanned} unknown (no stages)</span>
          <small>Based on recorded stages. Verify release approval separately.</small>`}
      </div>${releaseIssues(roadmap)}` : ""}` : '<p class="quiet">Choose milestones to see their combined task progress.</p>'}</div>
    ${blocked.length ? `<div class="release-blockers">${blocked.map(g => `
      <button class="text-action" data-open-blocked="${esc(g.id)}" aria-controls="milestone-detail"><b>${g.blocked} stuck</b> Open ${esc(g.name)}</button>`).join("")}</div>` : ""}
    <div class="release-choices">${[...available, ...(roadmap?.missing || []).map(id => ({id, name:"Missing · "+id}))].map(g => {
      const on = selected.has(g.id) || missing.has(g.id);
      return `<button class="watch-toggle" data-release="${esc(g.id)}" aria-pressed="${on}"><span aria-hidden="true">${on ? "✓" : "+"}</span>
        <span>${esc(g.name)}${roadmap?.changed.includes(g.id) ? " · Scope changed" : ""}</span>
        ${missing.has(g.id) ? "" : `<b>${g.done}/${g.total}</b>`}</button>`;
    }).join("")}</div>
  </section>`;
}

function portfolioView(overview) {
  const current = overview?.projects.find((project) => project.name === projectName);
  if (!current) {
    setHeader({title: projectName, crumb: back("All projects", `href="${hash({view: "portfolio"})}" data-project=""`), line: "No issues in this project"});
    return "";
  }
  projectHeader(current.done, current.total);
  const plan = overview.plan;
  return `<p class="note overview-heading">${current.total - current.done} left · ${esc(deliveryText(current))}</p>
    ${releaseRoadmap(overview)}<section class="milestone-ledger"><div class="ledger-title">
      <h2>Milestones</h2><div class="ledger-legend">
        <span>Done</span><span>Stuck</span><span>Left</span>
      </div></div>
      ${projectEffort(plan.forecast)}
      ${plan.approved ? "" : '<p class="quiet">No approved plan yet. Current tasks appear under Unassigned.</p>'}
      ${plan.groups.map(milestoneRow).join("")}${unclearTasks(plan.unclear)}</section>
    <section id="milestone-detail" class="milestone-detail">${milestoneDetail(plan.groups, overview.taskScope)}</section>
    <section class="focus-list"><h2>Needs a look</h2>${workspaceItems(overview.focus)}</section>${finishedList(overview.done)}`;
}

// On screen a count of zero says nothing. The copied standup keeps every count.
function movedSince(counts) {
  return [[counts.added, "added"], [counts.removed, "removed from open work"], [counts.reopened, "reopened"]]
    .filter(([count]) => count).map(([count, what]) => `${count} ${what}`).join(" · ");
}
function dayChange(counts) {
  return `${counts.finished} finished · ${counts.added} added · ${counts.removed} removed from open work · ${counts.reopened} reopened`;
}

const rateText = row => row.total ? pct(row)+"%" : "—";
const rangeText = values => esc([values[0],values[2]].map(duration).join("–"));
function watchRange(values) {
  const format = seconds => {
    if (seconds > 0 && seconds < 10) return seconds.toFixed(2) + "s";
    if (seconds < 3600 && (seconds < 60 || Math.floor(seconds) % 60)) return timerText(seconds);
    return duration(seconds);
  };
  const low = format(values[0]), high = format(values[2]);
  return esc(low === high ? low : low + "–" + high);
}

function watchImpact(impact, id) {
  if (!impact || (!impact.ranking.length && !impact.cycles.length)) return "";
  const {ranking, cycles} = impact, first = ranking[0];
  const count = first?.affected.length;
  const leaders = ranking.filter(row => row.affected.length === count);
  const headline = cycles.length ? "Review cycles · " + cycles.map(esc).join(", ") :
    (leaders.length > 1 ? leaders.length + " tied" : esc(first.key)) + " · " +
    count + (count === 1 ? " issue affected" : " issues affected") + (leaders.length > 1 ? " each" : "");
  return `<details class="watch-impact" ${document.getElementById(id)?.parentElement.open ? "open" : ""}>
    <summary id="${id}">Dependency impact<span class="${cycles.length ? "cycle" : ""}">${headline}</span></summary>
    <small>Links between unfinished issues in this selection. Confirm conditions before treating them as blockers.</small>
    <ol>${ranking.map(({key, direct, affected}) => {
      const indirect = affected.filter(issue => !direct.includes(issue));
      return `<li><div class="impact-title"><b>${esc(key)}</b>
          <span aria-hidden="true">${affected.map((_, n) => n < direct.length ? "<i></i>" : "<i class=indirect></i>").join("")}</span>
          ${affected.length} affected</div>
        <small>${direct.length} direct · ${esc(direct.join(", "))}</small>
        ${indirect.length ? `<small>${indirect.length} indirect · ${esc(indirect.join(", "))}</small>` : ""}</li>`;
    }).join("")}</ol>
  </details>`;
}

function watchOrder(order, toggleId = "order-toggle") {
  if (!order) return "";
  const problems = Object.entries(order.problems);
  const heading = problems.length ? "Check dependencies" :
    order.seconds ? "With dependencies · <span>" + watchRange(order.seconds) + "</span>" : "Task order · time unknown";
  const lines = problems.length
    ? problems.map(([key, reason]) => `<b>${esc(key)}</b> · ${esc(reason)}`)
    : [`First · <b>${esc(order.first.join(", "))}</b>`,
       ...order.after.flatMap(({key, needs, groups}) => {
         if (!groups) return [`<b>${esc(key)}</b> after ${esc(needs.join(", "))}`];
         return groups.map(batch => {
           const early = order.seconds ? "can overlap" : "with no prerequisite";
           const when = batch.needs.length ? "after " + esc(batch.needs.join(", ")) : early;
           return `<b>${esc(key)}</b> · ${batch.tasks} ${batch.tasks === 1 ? "task" : "tasks"} ${when}`;
         });
       })];
  return `<div class="watch-order"><strong>${heading}</strong>
    <details ${document.getElementById(toggleId)?.parentElement.open ? "open" : ""}>
      <summary id="${toggleId}">${problems.length ? "Review affected issues" : "See task order"}</summary>
      <ul>${lines.map(line => `<li>${line}</li>`).join("")}</ul>
      <small>Task order only. Confirm conditions and delivery separately.</small>
    </details>
    ${watchImpact(order.impact, toggleId+"-impact")}</div>`;
}

function watchTiming(watch) {
  return watch.serial
    ? `${watch.order ? "<small>Ignoring dependencies</small>" : ""}<b class="watch-comparison"><span>${watchRange(watch.serial)} sequential</span> · <span>${watchRange(watch.parallel)} fully parallel</span></b><small>Remaining task time assuming uninterrupted work. Future waits and delivery are excluded.</small>`
    : watch.missing.length || watch.unplanned
      ? `<b>Partial task counts</b><small>${watch.missing.length} missing · ${watch.unplanned} without tasks. Resolve these before estimating the group.</small>`
    : watch.unfinished
      ? `<b>No reliable finish estimate yet</b><small>${watch.estimated} of ${watch.unfinished} unfinished issues estimated. Check the reasons below.</small>`
      : `<b>All planned tasks complete</b><small>Check delivery separately.</small>`;
}

function progressView(brief) {
  if (!brief.overall) return "";
  const all=brief.overall, watch=brief.watch, group=watch || all;
  const label=watch ? "Watching · "+watched.size+(watched.size===1?" issue":" issues") : (projectName || "All projects");
  const summary=`<div class="journey-score">
    <div><strong>${rateText(group)}</strong><span>Tasks done</span></div>
    <div><b>${group.done} of ${group.total} done · ${group.total-group.done} left</b>
      <progress aria-label="Combined task progress" value="${group.done}" max="${group.total||1}"></progress>
      <small>${esc(deliveryText(group))}${group.unplanned?" · "+group.unplanned+" without tasks":""}</small></div>
  </div>`;
  return `<section class="journey" aria-label="Combined progress">
    <div class="ledger-title"><h2>${esc(label)}</h2>
      ${!window.dailiesSnapshot&&!data.demo?'<button class="text-action" id="save-watch">Dashboards</button>':""}
      ${watch?'<button id="clear-watch" class="text-action">Clear watchlist</button>':""}</div>
    ${summary}
    ${watch?"":projectEffort(brief.forecast)}
    ${watch?`<div class="journey-time">${watchOrder(watch.order)}${watchTiming(watch)}</div>
      ${watch.members.map(row=>`<div class="watch-entry">
        <button class="workspace-line" data-key="${esc(row.key)}" data-cross-project data-issue-project="${esc(row.project)}">
        <span><b>${esc(row.key)}</b> ${esc(row.title)}<small>${esc(word(row.status))} · ${row.eta?watchRange(row.eta):esc(row.reason)}</small></span>
        <b>${row.done}/${row.total}</b></button>
        <button class="text-action" data-watch="${esc(row.key)}" aria-label="Remove ${esc(row.key)}">×</button></div>`).join("")}
      ${watch.missing.map(key=>`<button class="text-action" data-watch="${esc(key)}">Missing · ${esc(key)} · Remove</button>`).join("")}
      <p class="quiet">${esc(projectName||"All projects")} overall · ${rateText(all)} · ${all.done}/${all.total} tasks</p>`:""}
    ${!window.dailiesSnapshot?`<p class="quiet">Choose issues to watch below to combine their progress.${protectedWorkspace?"": " Bookmark this view to reopen it."}</p>`:""}
    ${brief.goals?.length?`<div class="journey-goals"><h3>${esc(projectName)} milestones</h3>
      ${brief.goals.map(g=>`<button class="journey-row" data-journey="${esc(g.id||"unassigned")}">
        <span>${esc(g.name)}<small>${g.done} of ${g.total} done · ${g.total-g.done} left${g.finished_today?" · "+g.finished_today+" finished today":""}${g.blocked?" · "+g.blocked+" stuck":""}${g.added?" · "+addedTasks(g):""}</small><small>${taskEffort(g.forecast)}</small></span>
        <progress max="${g.total||1}" value="${g.done}" aria-hidden="true"></progress>
        <b>${g.percent==null?(g.total?"Review":"—"):g.percent+"%"}</b>${icon("right")}</button>`).join("")}</div>`:""}
  </section>`;
}

function briefingView(brief) {
  const header = (title, line) => setHeader({title, line: esc(line), crumb: backToMore(), ask: "Write my standup from today’s work"});
  if (!brief) {
    header("Daily summary", "Start tracking work to see a daily update");
    return startHere;
  }
  const counts = brief.counts;
  const scope = projectName || "All projects";
  const multiDay = (brief.days ?? 1) > 1;
  const span = multiDay ? `${brief.start} through ${brief.day}` : brief.day;
  const choices = briefingWindows
    .map(([value, label]) => `<option value="${value}"${value === briefingDays ? " selected" : ""}>${label}</option>`).join("");
  const summary = `${counts.finished} task${counts.finished === 1 ? "" : "s"} finished. ${counts.remaining} remain${counts.remaining === 1 ? "s" : ""}. The opening count was ${counts.opening}.`;
  // The title already says how many finished, so the page goes on from there.
  const standing = summary.slice(summary.indexOf(". ") + 2);
  const baseline = brief.initialPlans
    ? `Includes starting scope for plans created ${multiDay ? "during this window" : "today"}.`
    : `Opening count taken at local midnight${multiDay ? " on " + brief.start : ""}.`;
  const text = [
    `Dailies · ${scope} · ${span}`,
    summary, dayChange(counts), baseline,
    ...(brief.focus.length ? ["", "Needs a look"] : []),
    ...brief.focus.map((item) => `${item.key} · ${item.title} — ${item.text}`),
    ...(brief.changes.length ? ["", "Recent work"] : []),
    ...brief.changes.map((item) => `${item.key} · ${item.title} — ${dayChange(item.counts)}`),
  ].join("\n");
  const recap = `<section class="brief-lead">
      <p class="brief-headline">${esc(standing)}</p>
      ${movedSince(counts) ? `<p>${esc(movedSince(counts))}</p>` : ""}
      <p class="quiet">${baseline}</p>
      <div class="brief-actions">
        <button class="solid-action" id="copy-brief">Copy standup</button>
        <button class="text-action" id="preview-brief" aria-expanded="${briefPreview}" aria-controls="brief-text">Preview text</button>
        <span id="brief-message" role="status"></span>
      </div>
      <textarea id="brief-text" aria-label="Standup text" readonly${briefPreview ? "" : " hidden"}>${esc(text)}</textarea>
    </section>
    <div class="brief-grid">
      <section><h2>Needs a look</h2>${workspaceItems(brief.focus)}</section>
      <section><h2>${multiDay ? "Work in this window" : "Updated today"}</h2>
        ${brief.changes.length ? `<div class="workspace-lines">${brief.changes.map((item) => `
          <button class="workspace-line" data-cross-project data-issue-project="${esc(item.project)}" data-key="${esc(item.key)}">
            <span><span class="code">${esc(item.key)}</span> <strong>${esc(item.title)}</strong>
              <small>${esc([`${item.counts.finished} finished`, movedSince(item.counts)].filter(Boolean).join(" · "))}</small></span>
            <span class="quiet">${multiDay ? instant(item.updated) : esc(time(item.updated))}</span>
          </button>`).join("")}</div>` : '<p class="quiet">No substantive issue updates in this window.</p>'}
      </section>
    </div>`;
  const progress = progressView(brief);
  header(`${teamCount(counts.finished, "task")} finished${multiDay ? "" : " today"}`, `${scope} · ${span} · Updated ${time(brief.at)}`);
  return `<div class="overview-heading"><label class="agent-range">Time window <select id="briefing-days">${choices}</select></label></div>
    ${recap}${progress}${watchPicker()}`;
}



const attemptLabels = {
  waiting: "Waiting", resolved: "Wait ended",
  ok: "Passed", finished: "Finished", failed: "Failed", stopped: "Stopped",
  running: "Working", paused: "Paused", stale: "No recent heartbeat",
};
const laneId = (lane) => JSON.stringify([lane.issue, lane.lane, !!lane.attempts[0].observed, !!lane.attempts[0].wait]);
function toolTime(seconds) {
  return seconds < 60 ? seconds.toFixed(1) + "s" : duration(seconds) + " " + Math.floor(seconds % 60) + "s";
}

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
        ${attempt.outcome === "running" ? liveMark : `<span class="attempt-mark ${esc(attempt.outcome)}"></span>`}
        <div><strong>${esc(attempt.name)}</strong>${!attempt.wait && attempt.attempt > 1 ? ` <span class="quiet">· Attempt ${attempt.attempt}</span>` : ""}
        <small>${esc([...new Set([attempt.user, attempt.agent, attempt.origin || "Source unknown"].filter(Boolean))].join(" · "))} · ${instant(attempt.started)}${attempt.ended != null ? " → " + instant(attempt.ended) : ""}</small>
        ${attempt.detail ? `<small>${esc(attempt.detail)}</small>` : ""}
        ${attempt.piecesOmitted ? '<small>Earlier intervals omitted from the chart.</small>' : ""}
        </div>
        <div><strong>${attemptLabels[attempt.outcome]}</strong><small>${attempt.seconds === null ? "Time unknown" : attempt.wait ? stopwatch((attempt.ended ?? data.activity.to)-attempt.started,attempt.outcome==="waiting")+" waiting" : attempt.observed ? esc(toolTime(attempt.seconds)) + " elapsed" : esc(duration(attempt.seconds)) + " active in view"}</small></div>
      </div>`).join("")}</div>
    ${lane.omitted ? `<p class="quiet">${lane.omitted} other attempts omitted. Open the issue for its full history.</p>` : ""}
  </section>`;
}

function toolClock(row) {
  if (!["running","finished","failed"].includes(row.outcome)) return "";
  return `<span data-live-start="${row.started}"${row.finished == null ? "" : ` data-live-end="${row.finished}"`}>${esc(toolTime((row.finished ?? data.now) - row.started))}</span>`;
}

function liveTools(rows, inIssue = false) {
  if (!rows?.length) return "";
  const labels = {running:"Running", finished:"Finished", failed:"Failed", stale:"Completion missing", uncertain:"Timing unavailable"};
  const groups = new Map();
  for (const row of rows) {
    const key = JSON.stringify([inIssue, row.provider, row.scope, row.issue]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  const sessions = [...groups].map(([key, calls]) => {
    // PR enrichment can update an old call after a newer one has finished.
    calls.sort((a,b) => (b.finished ?? b.started) - (a.finished ?? a.started));
    const latest = calls[0];
    const running = calls.filter(row => row.outcome === "running");
    const failed = calls.filter(row => row.outcome === "failed");
    const unknown = calls.filter(row => ["stale","uncertain"].includes(row.outcome));
    const id = "tools-" + encodeURIComponent(key);
    const expanded = document.getElementById(id)?.parentElement.open;
    const duplicates = new Map();
    function pullId(row) {
      const anchor = id + "-pr-" + row.started + "-" + encodeURIComponent(row.pull.url);
      const occurrence = duplicates.get(anchor) || 0;
      duplicates.set(anchor, occurrence + 1);
      return anchor + "-" + occurrence;
    }
    const issue = latest.issue && !inIssue
      ? `<a id="${id}-issue" href="#view=work&issue=${encodeURIComponent(latest.issue)}">Open ${esc(latest.issue)}</a>` : "";
    const status = running.length
      ? `<span class="tool-running">${liveMark} ${esc(running[0].name)} running ${toolClock(running[0])}${running.length > 1 ? " + " + (running.length-1) + " more" : ""}</span>`
      : `<span>Last · ${esc(latest.name)} · ${labels[latest.outcome]} · ${esc(time(latest.finished ?? latest.started))}</span>`;
    const ordered = [...running, ...failed, ...unknown, ...calls.filter(row => row.outcome === "finished")];
    return {
      rank: running.length ? 0 : failed.length || unknown.length ? 1 : 2,
      html: `<details ${expanded ? "open" : ""}>
        <summary id="${id}"><span class="tool-summary">
          <strong>${esc(latest.provider)}${inIssue ? "" : " · " + esc(latest.issue || "No issue linked")}</strong>
          ${status}
          ${failed.length ? `<b>${failed.length} failed</b>` : ""}
          ${unknown.length ? `<b>${unknown.length} incomplete</b>` : ""}
          <span class="tool-count">${calls.length} ${calls.length === 1 ? "call" : "calls"}</span>
        </span></summary>
        <p class="quiet">Session ${esc(latest.scope)} · ${issue || "Calls by status, newest first within each status"}</p>
        ${!inIssue && !latest.issue ? `<p class="quiet">Dailies couldn’t identify one issue for these calls. For a dedicated branch, verify the issue and run <code>dailies link KEY --current-branch</code> in its checkout.</p>` : ""}
        <ul id="${id}-calls">${ordered.map(row => `<li>
          <span>${esc(stamp(row.started).toLocaleTimeString())}</span>
          <strong>${esc(row.name)}</strong>
          <span>${labels[row.outcome]}</span>${toolClock(row)}
          ${row.pull ? `<a id="${pullId(row)}" href="${esc(row.pull.url)}" target="_blank" rel="noopener noreferrer">GitHub · ${esc(row.pull.state)}</a>` : ""}
        </li>`).join("")}</ul>
      </details>`
    };
  });
  return `<section class="live-tools" aria-label="Live tool activity">
    <h2>Recent tool calls</h2>
    ${sessions.sort((a,b) => a.rank-b.rank).map(group => group.html).join("")}
  </section>`;
}

function hookStatus(report) {
  if (!report) return "";
  const open = document.getElementById("hook-status")?.open;
  const calls = report.providers.reduce((count, row) => count + row.calls, 0);
  const linked = report.providers.reduce((count, row) => count + row.linked, 0);
  const summary = calls ? `${linked} of ${calls} calls linked to issues` : "No calls observed";
  const counts = {other: report.unlinked?.noMatch, ...report.unlinked, ...report.noMatchBreakdown};
  const reasons = [
    ["noEvidence", "No branch or PR", "Check the tool’s working directory."],
    ["commonBranch", "Common branch name", "If shared, use <code>dailies run ISSUE ASSISTANT</code> for the next session."],
    ["other", "No matching issue", "Verify the issue and its branch or PR before linking."],
    ["multiple", "Multiple issues", "Check conflicting links. Use a session on shared branches."]
  ].filter(([key]) => counts[key]);
  return `<details id="hook-status" ${open ? "open" : ""}>
    <summary id="hook-status-toggle"><strong>Assistant hooks</strong> · ${summary}</summary>
    <table><thead><tr><th scope="col">Assistant</th><th scope="col">Calls</th><th scope="col">Ended</th><th scope="col">Linked</th></tr></thead>
    <tbody>${report.providers.map(row => `<tr><th scope="row">${esc(row.name)}</th><td>${row.calls}</td><td>${row.ended}</td><td>${row.linked}</td></tr>`).join("")}</tbody></table>
    <p class="quiet">Up to ${report.limit} calls across all projects in this window. Ended includes failures. Linked means Dailies could identify the issue.</p>
    ${reasons.length ? `<section class="link-reasons" aria-label="Why calls have no issue">
      <strong>Why calls have no issue</strong>
      <ul>${reasons.map(([key, label, action]) => `<li><b>${esc(counts[key])}</b><span><strong>${label}</strong> · ${action}</span></li>`).join("")}</ul>
    </section>` : ""}
    <p><strong>Missing calls?</strong> Check the installation with <code>dailies integrate --check</code> or add <code>--user</code> for home settings. Review Codex in <code>/hooks</code>. This sample cannot verify trust.</p>
    <p><strong>Missing links?</strong> Confirm the issue has a dedicated branch, then run <code>dailies link ISSUE --current-branch</code> from that checkout.</p>
  </details>`;
}

function activityView(window) {
  const choices = [1, 4, 8, 24].map((hours) =>
    `<option value="${hours}"${hours === activityHours ? " selected" : ""}>Last ${hours} hour${hours === 1 ? "" : "s"}</option>`
  ).join("");
  setHeader({
    title: "Assistant timeline", crumb: backToMore(), ask: "What did the assistants run in the last hour?",
    line: esc(`${projectName || "All projects"}${window ? ` · ${time(window.from)} to ${time(window.to)}` : ""}`),
  });
  const header = `<div class="overview-heading"><label class="agent-range">Time window <select id="activity-hours">${choices}</select></label></div>`;
  if (!window) return header + '<p>No workflow activity yet. Start a step with <code>dailies begin</code> to see it here.</p>';
  const selectedLane = window.lanes.find((lane) => laneId(lane) === activityLane) || window.lanes[0];
  const ticks = [0, 1, 2, 3, 4].map((i) => time(window.from + (window.to - window.from) * i / 4));
  const pagination = window.page || window.more ? `<div class="pager">
    <button id="agent-previous" data-page="-1" ${window.page ? "" : "disabled"}>Previous</button>
    <span>Issue page ${window.page + 1}</span>
    <button id="agent-next" data-page="1" ${window.more ? "" : "disabled"}>Next</button>
    </div>` : "";
  const hasTools = window.lanes.some(lane => lane.attempts[0].observed);
  const hasSteps = window.lanes.some(lane => !lane.attempts[0].observed && !lane.attempts[0].wait);
  const chart = window.lanes.length ? `
    <section class="activity-ledger" aria-label="Workflow timelines">
      <div class="activity-stats">
        ${hasSteps ? `<span><strong>${esc(duration(window.effort))}</strong> reported step time</span>
        <span><strong>${esc(duration(window.activeElapsed))}</strong> elapsed with activity</span>` : ""}
        ${hasTools ? `<span><strong>${window.toolElapsed == null ? "Unknown" : esc(toolTime(window.toolElapsed))}</strong> elapsed with tools</span>` : ""}
        ${window.waitElapsed!=null ? `<span><strong>${esc(timerText(window.waitElapsed))}</strong> waiting</span>`:""}
        <span>${window.attemptCount} ${window.waitElapsed!=null ? "activities" : "attempts"} shown</span>
      </div>
      <div class="activity-axis"><span></span><div>${ticks.map((tick) => `<span>${esc(tick)}</span>`).join("")}</div></div>
      ${window.lanes.map((lane) => {
        const latest = lane.attempts.at(-1);
        return `<button class="activity-lane" data-activity-lane="${esc(laneId(lane))}" aria-controls="agent-history"
          aria-pressed="${lane === selectedLane}">
          <span class="activity-lane-label"><strong>${esc(lane.issue)} · ${esc(lane.lane)}</strong>
            <small>${latest.outcome==="running"?liveMark:""}${esc(latest.observed ? latest.name : latest.agent)} · ${attemptLabels[latest.outcome]}</small></span>
          ${activityTrack(lane, window)}
        </button>`;
      }).join("")}
      <div class="activity-legend">${Object.entries(attemptLabels).filter(([key]) => hasTools || window.waitElapsed!=null ? window.lanes.some(l => l.attempts.some(a => a.outcome === key)) : !["finished","waiting","resolved"].includes(key)).map(([state, label]) =>
        `<span><i class="attempt-mark ${state}"></i>${label}</span>`).join("")}</div>
      <p class="quiet">${hasTools ? "Tool time includes omitted history on this page and counts overlapping intervals once. It stays separate from workflow totals and test results." : "Totals include all intervals on this page, including omitted history. Overlapping attempts add to step time and count once toward elapsed activity. Gaps have no plotted step."}</p>
      ${window.omittedLanes ? `<p class="quiet">${window.omittedLanes} additional lanes omitted. Open the issue for their history.</p>` : ""}
    </section>` : '<p>No recorded workflow attempts on this page in the selected window.</p>';
  return header + hookStatus(window.hookStatus) + liveTools(window.live) + chart + pagination + attemptHistory(selectedLane);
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
  if (!model) {
    setHeader({title: "Time left", crumb: backToMore(), line: "Open an issue in Full detail to see its estimate"});
    return "";
  }
  const ready = model.reason === "estimated";
  const [title, description] = ready
    ? [
        `${duration(model.p50)} to ${duration(model.p80)} of active work`,
        `Half of the sample runs finished within ${duration(model.p50)}. Eight of ten finished within ${duration(model.p80)}.${model.spent ? ` The estimate accounts for ${duration(model.spent)} already spent at this step.` : ""}`,
      ]
    : forecastReason[model.reason];
  const delivery = model.delivery;
  setHeader({
    title: "Time left", crumb: back(model.title, `href="${esc(hash({view: "work", issue: model.key}))}" data-key="${esc(model.key)}"`),
    line: esc(`${teamCount(model.tasksLeft, "task")} left${model.testsLeft ? ` · ${model.testsLeft} of them tests` : ""}${model.checkpoint ? ` · ${model.lane} / ${model.checkpoint}` : ""}`),
  });
  return `<section class="forecast-summary">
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


let teamOrder = view === "team" && planOrders.includes(route.get("sort")) ? route.get("sort") : "title";
let teamPerson = route.get("person") || "";
let teamProject = view === "team" ? projectName : "";
let teamSearch = "";
if (view === "team") projectName = "";
const openReports = new Set();

function teamCount(n, noun) {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

function teamNotices(messages, encrypted) {
  const excluded = [];
  const alerts = [];
  for (const message of messages) {
    const match = encrypted && /^Current encrypted snapshot is unavailable to this recipient · ([0-9a-f-]{36})$/i.exec(message);
    if (match) excluded.push(match[1]);
    else alerts.push(`<p class="attention">${esc(message)}</p>`);
  }
  if (excluded.length) {
    const open = $("#team-excluded")?.open;
    alerts.push(`<details id="team-excluded" ${open ? "open" : ""}>
      <summary id="team-excluded-toggle">${teamCount(excluded.length, "report")} excluded from totals</summary>
      <p>Your key can’t open ${excluded.length === 1 ? "this report" : "these reports"}. If you expected access, confirm the recipient list with the publisher.</p>
      <small>Publisher IDs</small>
      <ul>${excluded.map(id => `<li><code>${esc(id)}</code></li>`).join("")}</ul>
    </details>`);
  }
  return { html: alerts.join(""), excluded: excluded.length };
}

function teamReport(record) {
  return `<div class="team-report"><div><strong>${esc(record.owner)}</strong>
    <span>${esc(record.project)} / ${esc(record.key)} · ${record.done} of ${teamCount(record.total, "own task")}</span>
    <span>${esc(record.status)}${record.blockers ? " · " + teamCount(record.blockers, "blocker") : ""}
      ${record.working.map((activity) => " · " + esc(activity)).join("")}</span>
    <small>Updated ${esc(date(record.updated))} ${esc(time(record.updated))} · Published ${esc(date(record.published))} ${esc(time(record.published))} · Revision ${record.revision}</small>
    ${record.pr_updated != null ? `<small>Last PR update ${esc(date(record.pr_updated))} ${esc(time(record.pr_updated))}</small>` : ""}
    ${record.review_updated != null ? `<small>Last review check ${esc(date(record.review_updated))} ${esc(time(record.review_updated))}</small>` : ""}
    ${planLine(record.roadmap)}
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
    : item.blocked ? "Stuck" : item.childCount ? "Feature" : records[0].status;
  const progress = item.total
    ? `<strong>${item.done} / ${item.total}</strong><progress aria-label="Completed tasks" max="${item.total}" value="${item.done}"></progress>`
    : item.disputed ? "Disputed" : "Unplanned";
  const parent = item.parentTitle ? `<small>${esc(item.parentTitle)} › ${esc(records[0].key)}</small>`
    : `<small>${esc(records[0].project)} / ${esc(records[0].key)}</small>`;
  return `<details class="team-item level-${Math.min(4,item.depth)}" data-report="${esc(item.id)}" ${openReports.has(item.id) ? "open" : ""}>
    <summary>
      <div class="team-name">${parent}<strong>${esc(item.title)}</strong>
        ${planLine(item.roadmap)}
        ${item.context ? "<small>Parent context</small>" : ""}
        ${current ? `<small>${esc(current)}</small>` : ""}
        ${item.problems.length ? `<small class="attention">${item.problems.join(" · ")}</small>` : ""}
      </div>
      <span class="team-people">${esc(names)}</span>
      <span class="status ${item.problems.length ? "warning" : item.blocked ? "warning" : tone(status.toLowerCase())}"><i class="dot"></i>${esc(word(status))}</span>
      <span class="team-bar">${progress}${item.disputed && item.total ? "<small>Partial</small>" : ""}</span>
    </summary>
    ${records.map(teamReport).join("")}
  </details>`;
}

function teamWorkspace(board) {
  showProjects(board.projects, teamProject);
  const totals = board.totals;
  const filters = [teamProject, teamPerson, teamSearch].filter(Boolean);
  const notices = teamNotices(board.warnings, data.encrypted);
  const incomplete = totals.disputed
    ? `<p class="attention">Totals exclude ${totals.disputed} disputed progress ${totals.disputed === 1 ? "report" : "reports"}. Expand the rows marked Review.</p>` : "";
  const empty = notices.excluded && !board.sources.length
    ? "No reports available with this key. Check the recipient list with your team."
    : data.configured ? "No published work matches this view." :
    "Open a shared folder with dailies web --team-folder DIR.";
  setHeader({
    title: "Team report", crumb: backToMore(), ask: "What is the team stuck on?",
    line: board.count ? `${teamCount(board.count, "item")} · ${board.unassigned} outside features · ${totals.blocked} stuck` : "Nothing is shared yet",
  });
  redraw($("#detail"), `<section class="team-board">
    <div class="overview-heading">
    ${board.sources.length ? `<label>Person <select id="team-person"><option value="">Everyone</option>${board.sources.map((source) =>
      `<option value="${esc(source.owner)}" ${teamPerson === source.owner ? "selected" : ""}>${esc(source.owner)} · ${teamCount(source.count, "item")}${source.stale ? " · Stale" : ""}</option>`).join("")}</select></label>` : ""}
    <label>Order within features <select id="team-order"><option value="title">Title</option>
      ${Array.from(sortControl.options).filter(o => planOrders.includes(o.value)).map(o =>
        `<option value="${o.value}" ${o.value === teamOrder ? "selected" : ""}>${esc(o.text)}</option>`).join("")}
    </select></label>
    ${data.encrypted ? '<p class="quiet">Encrypted snapshots required</p>' : data.signed ? '<p class="quiet">Signed snapshots required</p>' : ""}
    ${filters.length ? `<button class="text-action" id="clear-team">Clear filters · ${filters.map(esc).join(" / ")}</button>` : ""}
    </div>
    ${notices.html}${incomplete}
    ${board.items.length ? `<section class="team-total">
      <div><strong>${totals.done} of ${teamCount(totals.total, "task")} complete</strong>
        <span>${totals.total - totals.done} remaining</span></div>
      ${totals.total ? `<progress aria-label="Team task progress" max="${totals.total}" value="${totals.done}"></progress>` : ""}
    </section>
    <div class="team-head"><span>Features and issues</span><span>Contributors</span><span>Status</span><span>Tasks</span></div>
    ${board.items.map(teamItem).join("")}` : `<p>${empty}</p>`}
    ${board.more || board.page ? `<div class="pager"><button data-page="-1" ${board.page ? "" : "disabled"}>Previous</button>
       <span>Page ${board.page + 1}</span><button data-page="1" ${board.more ? "" : "disabled"}>Next</button></div>` : ""}
  </section>`, "team");
  if ($("#team-person")) $("#team-person").onchange = (event) => {
    teamPerson = event.target.value;
    page = 0;
    saveRoute();
    load();
  };
  $("#team-order").onchange = (event) => {
    teamOrder = event.target.value;
    page = 0;
    load();
  };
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
  renderTour();
  if (!step) {
    saveRoute();
    $("#tour-toggle").focus({ preventScroll: true });
    return;
  }
  resetIssueFilters();
  view = step.view || "work";
  selected = step.issue || "";
  projectName = step.project || "";
  expanded = step.milestone || "";
  resetMilestoneTasks();
  taskIssue = step.taskIssue || "";
  tab = step.tab || "Tasks";
  teamSearch = teamProject = teamPerson = activityLane = $("#search").value = "";
  activityHours = 1;
  briefingDays = 1;
  forecastHypothetical = briefPreview = false;
  page = dependencyOffset = hierarchyOffset = 0;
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
  const notice = $("#sharing-pause");
  notice.hidden = !data.publicationPauses;
  notice.textContent = notice.hidden ? "" :
    `Publication paused · ${data.publicationPauses} active. Local work continues. Run dailies sharing status to review.`;
  inboxReady=!window.dailiesSnapshot && !data.demo && Boolean(data.viewer);
  checkInbox();
  if (!data.demo) tourIndex = -1;
  renderTour();
  document.querySelectorAll(".tour-options button").forEach((button) => {
    const active = button.hasAttribute("data-person") ? button.dataset.person === teamPerson
      : button.dataset.example === issue?.key;
    button.setAttribute("aria-pressed", String(active));
  });
  $("#workspace").classList.toggle("demo", data.demo);
  $("#workspace").textContent = data.demo ? "Demo" : "Protected workspace";
  $("#workspace").hidden = !data.demo && !protectedWorkspace;
  $("#mode").textContent = data.editable ? "Local editing enabled for discussions, issue details, links, timers and waits." : data.demo
    ? "Demo times stay at launch so the examples remain available. Run dailies web for live updates to your own work."
    : "This view reads your local Dailies database and checks for changes every two seconds.";
  const name = pageName();
  const place = ["portfolio", "people"].includes(view) ? view : view === "person" ? "people" : drills[view] ? projectName ? "portfolio" : "" : view === "forecast" || (view === "work" && selected) ? "portfolio" : "more";
  document.querySelectorAll(".views [data-view]").forEach((button) => {
    if (button.dataset.view === place) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  showStatuses();
  // Nothing of the page before may linger, such as an open list or the place of a scroll.
  if (document.body.dataset.page !== name) $("#detail").replaceChildren();
  document.body.dataset.page = name;
  const switcher = $(`[name="detail"][value="${full() ? "full" : "simple"}"]`);
  if (!switcher.checked) switcher.checked = true;
  if (name === "team") {
    page = data.team.page;
    teamWorkspace(data.team);
    showControls(name);
    return;
  }
  if (issue && issue.key === selected) {
    const isNew = $("#detail").dataset.issue !== issue.key;
    if (isNew) {
      folded.clear();
      for (const task of issue.tasks) {
        if (task.children.length && task.total && task.done === task.total) folded.add(task.id);
      }
      $("#detail").dataset.issue = issue.key;
    }
  } else delete $("#detail").dataset.issue;
  if (data.forecast) setSelection(data.forecast.key);
  if (view === "briefing" || view === "forecast") page = data.page ?? page;
  showProjects(data.projects || [], projectName);
  showControls(name);
  const lists = {projects: projectsPage, project: projectPage, people: peoplePage, more: morePage, issues: issuesPage,
    person: personPage, pulls: pullsPage, finished: finishedPage, milestone: milestonePage};
  pictures.words(["project", "milestone", "people", "work"].includes(name));
  const scope = [name, selected, projectName, expanded, detail, JSON.stringify(drill)].join("\n");
  if (name !== "work") {
    redraw($("#detail"), data.missing ? missingPage() : lists[name] ? lists[name]()
      : view === "portfolio" ? portfolioView(data.overview)
      : view === "activity" ? activityView(data.activity)
      : view === "forecast" ? forecastView(data.forecast, $("#forecast-evidence")?.open)
      : briefingView(data.briefing), scope);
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
  if (issue?.key !== selected) {
    setHeader({title: "This issue isn’t here", crumb: back("Issues", `href="${hash({view: "work"})}" data-view="work"`), line: `No issue is called ${esc(selected)}`});
    $("#detail").innerHTML = '<p class="note">It may have a new key, or it may be in another workspace. Use Find to look for it.</p>';
    return;
  }
  issueHeader(issue, full());
  if (!full()) {
    redraw($("#detail"), issueSimple(issue), scope + "\nsimple");
    celebrate(issue);
    return;
  }
  const {gate, stages, prs, repositories, hierarchy, preflight} = issue;
  const confirmed = stages.filter((stage) => stage.status === "done").length;
  const waitingStage = stages.find((stage) => stage.status !== "done")?.name;
  const parent = hierarchy?.parent;
  const facts = [
    ["Delivery", "Delivery steps", stages.length ? `${confirmed} of ${stages.length}` : "0", gate ? `${gate.stage} gate ${gate.passed ? "passed" : "pending"}` : waitingStage ? `Next is ${waitingStage}` : stages.length ? "All confirmed" : "None set up yet"],
    ["Pull requests", "Pull requests", prs.length, prs.length ? listed(prs.map((pr) => pr.ref)) : "None linked yet"],
    ["Repositories", "Repositories", repositories?.count || 0, repositories?.count ? "Branches and checks" : "None linked yet"],
    ["Preflight", "Release checks", preflight?.count || 0, preflight?.count ? "Tests and coverage before a push" : "No results yet"],
    ["Hierarchy", "Related issues", hierarchy?.child_count || 0, parent ? `Part of ${parent.title || parent.key}` : hierarchy?.child_count ? "Issues inside this one" : "Not linked to another issue"],
  ];
  const estimate = issue.eta ? [...new Set([issue.eta[0], issue.eta[2]].map((n) => duration(Math.round(n / 60) * 60)))].join(" to ") + " left" : "See what the estimate needs";
  const editable = !data.demo && !window.dailiesSnapshot;
  redraw($("#detail"), `
    ${issue.description ? `<div class="issue-context">${esc(issue.description)}</div>` : ""}
    ${sourceStatuses(issue.sources)}
    ${issue.workflow ? `<p class="meta">Workflow · <strong>${esc(issue.workflow.label)}</strong> · ${esc(issue.workflow.scheme)} · ${esc(issue.workflow.revision)}</p>` : ""}
    ${planLine(issue.roadmap)}
    ${catchup(issue)}
    ${resumeBrief(issue.resume)}
    ${pickup(issue)}
    ${liveTools(issue.live, true)}
    <div class="lower">
      <div class="work"><section><h2>Tasks</h2><div id="tasks" data-own></div></section>
        <section class="more-facts"><h2>More about this issue</h2>
          <div class="facts">${facts.map(([name, title, value, line]) => `
            <button data-tab="${name}" aria-controls="panel"><span>${title}</span><b>${esc(value)}</b><small>${esc(line)}</small></button>`).join("")}
            <button data-view="forecast"><span>Time so far</span><b>${duration(issue.times.elapsed)}</b><small>${esc(estimate)}</small></button></div>
          <div id="panel" data-own hidden></div></section>
        ${issueMilestones(issue)}
        ${fileHistory(issue)}
        ${summary(issue)}</div>
      <div>
        <section class="actions-list"><h2>Do something</h2>
          <div class="meta">
          ${editable ? '<button id="issue-discussions" class="text-action">Discussions</button><button id="issue-decisions" class="text-action">Decision log</button>' : ""}
          ${editable && issue.handoffPreview ? '<button id="preview-plan" class="text-action">Preview handoff</button>' : ""}
          ${!data.demo ? actionButton("link",null,"Add a link") : ""}
          ${editable ? actionButton("correct",null,"Correct title")+actionButton("describe",null,issue.description?"Edit description":"Add a description") : ""}
          ${(issue.links||[]).map(attachment).join("")}
          ${data.priorityEnabled || data.demo ? priorityPicker(issue) : ""}
          </div>
          <div id="priority-message" role="status"></div></section>
        ${timeline(issue)}</div>
    </div>`, scope + "\nfull");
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
  celebrate(issue);
}
function taskViewKey() {
  if (data?.forecast) return "forecast:" + data.forecast.key;
  const issue = $("#detail").dataset.issue;
  return issue ? "issue:" + issue : $("#scoped-tasks")?.dataset.taskScope;
}

// Save the reading position only when the user can still see the focused title.
function visibleMilestoneTop(focus) {
  if (focus.id !== "milestone-title") return null;
  const box = focus.getBoundingClientRect();
  return box.top >= 0 && box.bottom <= innerHeight ? box.top : null;
}

// Find the control that took this one's place when the page was redrawn.
function redrawn(control) {
  const names = [...control.attributes].filter(({name}) => name === "id" || name.startsWith("data-"))
    .map(({name, value}) => `[${name}="${CSS.escape(value)}"]`).join("");
  return names ? $(control.localName + names) : null;
}
let readAt = 0; // When the page last heard from Dailies, for the tag of a page that is out of date.
let dayOfProject = "";
document.addEventListener("split:reload", () => load(true));

async function load(force = false) {
  request?.abort();

  const controller = new AbortController();
  request = controller;
  const name = pageName();
  const params = new URLSearchParams({view: {issues: "issues", projects: "projects", project: "project", milestone: "milestone"}[name] || view});
  if (["issues", "projects", "project", "people", ...drillPages].includes(name)) {
    if (name === "milestone") params.set("milestone", expanded);
    for (const field of drills[name] || []) if (drill[field]) params.set(field, drill[field]);
    if (["issues", "project", ...drillPages].includes(name) && projectName) params.set("project", projectName);
    if (["issues", "projects", "people"].includes(name) && $("#search").value) params.set("q", $("#search").value);
    if (shown) params.set(name === "people" ? "kind" : "state", shown);
    if (pageOpens.size) params.set("open", [...pageOpens].map((entry) => entry.join(":")).join(","));
  } else if (name === "work") {
    params.set("key", selected);
    params.set("history", historyLimit);
  } else if (name !== "more") {
    if (name === "activity") params.set("q", $("#search").value);
    params.set("project", projectName);
    params.set("key", selected);
    params.set("page", page);
  }
  if (view === "team") {
    params.set("project",teamProject);
    params.set("person",teamPerson);
    if (teamOrder !== "title") params.set("sort",teamOrder);
    params.set("q",teamSearch);
  }
  if (view === "briefing") {
    watched.forEach((key) => params.append("watch", key));
    if (briefingDays !== 1) params.set("days", briefingDays);
  }
  if (view === "activity") params.set("hours", activityHours);
  if (name === "work" && tab==="Hierarchy") params.set("dependencies",dependencyOffset);
  if (name === "work" && hierarchyOffset) params.set("hierarchyOffset", hierarchyOffset);
  if (view === "forecast" && forecastHypothetical) params.set("hypothetical", "1");
  if (name === "portfolio") appendReleaseScope(params);
  // Only a project's own page lists what it finished.
  if (name === "portfolio" && projectName) params.set("finished", "1");
  if (name === "portfolio" && expanded && (taskIssue || issueAnchor)) {
    params.set("milestone", expanded);
    params.set("taskIssue", taskIssue || issueAnchor);
    params.set("taskPage", taskPage);
  }
  if (name === "issues" && issueStatuses.length) params.set("status",issueStatuses.join(","));
  if (name === "issues" && deliveryFilter) params.set("delivery",deliveryFilter);
  if (["issues", "project"].includes(name) && sortControl.value !== "recent") params.set("sort",sortControl.value);
  if (name === "project") {
    if (dayOfProject !== projectName) split.reset();
    dayOfProject = projectName;
    split.params(params);
    // Another page's work must not stand under this project's name while it loads.
    if (!data?.day || data.name !== projectName) {
      $("#detail").innerHTML = split.skeleton();
    }
  }
  const query = params.toString();
  const headers = { "X-Dailies": "1" };
  if (!force && query === lastQuery && cachedTag && performance.now() <= timerRefresh)
    headers["If-None-Match"] = cachedTag;
  let answered = false;
  try {
    const transport = window.dailiesSnapshot || fetch;
    const response = await transport("/api/work?" + query, { headers, signal: controller.signal });
    answered = true;
    if (response.status !== 304) {
      let next = await response.json();
      if (response.status === 503 && next.upgrade) {
        cachedTag = null;
        $("#error").hidden = true;
        showUpgrade(next.upgrade, $("#detail").parentElement);
        return;
      }
      hideUpgrade();
      // A saved link can name somebody, or a milestone, that has a new name now.
      if (response.status === 400 && drillPages.includes(name)) next = {...data, now: Date.now() / 1000, issue: null, missing: true, full: true, counts: {}};
      else if (!response.ok) throw Object.assign(new Error(next.error), {failed: response.status === 500});
      const oldScope = taskViewKey();
      const reorder = followSettings(next.settings || {}, !data);
      showTools(next.settings);
      data = next;
      snapshotTick = performance.now();
      timerRefresh = nextTimerRefresh(next);
      const drill = next.overview?.roadmap?.remaining_page || next.overview?.roadmap?.delivery_page;
      if (drill) releaseDrills.set(projectName, {filter:drill.filter, page:drill.page});
      if (next.overview?.taskScope) taskPage = next.overview.taskScope.page;
      cachedTag = response.headers.get("ETag");
      lastQuery = query;
      const focus = document.activeElement;
      const disclosureFocus = ["data-evidence-toggle", "data-wait-toggle"];
      const focusAttribute = [...disclosureFocus, "data-remaining-task", "data-open-blocked", "data-release", "data-watch", "data-journey", "data-group", "data-tab", "data-milestone", "data-project", "data-scope-issue", "data-milestone-group", "data-activity-lane"]
        .find((attribute) => focus.hasAttribute(attribute));
      const restore = focusAttribute && focus.getAttribute(focusAttribute);
      const focusId = focus.id;
      const milestoneTop = visibleMilestoneTop(focus);
      const toolScroll = [...document.querySelectorAll(".live-tools details[open]")]
        .map(group => [group.querySelector("summary").id, group.querySelector("ul").scrollTop]);
      const expandedWaits = new Set([...document.querySelectorAll("[data-wait][open]")].map(n => n.dataset.wait));
      const expandedEvidence = new Set([...document.querySelectorAll("[data-evidence][open]")].map(n => n.dataset.evidence));
      render();
      for (const [id, offset] of toolScroll) {
        const list = document.getElementById(id)?.parentElement.querySelector("ul");
        if (list) list.scrollTop = offset;
      }
      const sameScope = oldScope && oldScope === taskViewKey();
      if (sameScope) {
        for (const n of document.querySelectorAll("[data-wait]")) n.open = expandedWaits.has(n.dataset.wait);
        for (const n of document.querySelectorAll("[data-evidence]")) n.open = expandedEvidence.has(n.dataset.evidence);
      }
      if (focusAttribute && (sameScope || !disclosureFocus.includes(focusAttribute))) {
        const target = [...document.querySelectorAll("[" + focusAttribute + "]")]
          .find((b) => b.getAttribute(focusAttribute) === restore);
        if (!target && focusAttribute === "data-remaining-task") $("#release-remaining")?.focus();
        else target?.focus({ preventScroll: true });
      } else if (focusId) {
        const replacement = document.getElementById(focusId);
        replacement?.focus({ preventScroll: true });
        if (milestoneTop !== null && replacement && replacement === document.activeElement) {
          // Clearing a blocker can shrink the roadmap above this heading.
          const shift = replacement.getBoundingClientRect().top - milestoneTop;
          if (Math.abs(shift) > 1) window.scrollBy(0, shift);
        }
      } else if (!focus.isConnected) redrawn(focus)?.focus({ preventScroll: true });
      if (reorder && view !== "team") {
        page = 0;
        load();
      }
    }
    startUpdateChecks();
    if (pageName() === "work") firstLook();
    $("#error").hidden = true;
    readAt = Date.now() / 1000;
    split.stale(null);
    setText($("#connection"), window.dailiesSnapshot ? "Offline demo" : "Up to date");
    $("#connection").className = "connection live";
  } catch (error) {
    if (error.name === "AbortError") return;
    if (protectedWorkspace) {
      document.title = "Dailies · Workspace unavailable";
      document.body.replaceChildren();
      location.replace("/locked.html");
      return;
    }
    // A server that answered is running, so never say that it is out of reach.
    $("#connection").textContent = answered ? "Updates paused" : "Not connected";
    $("#connection").className = "connection";
    if (document.body.dataset.look === "split") {
      if (data?.day && readAt) split.stale(readAt);
      else if ($("#detail .sk, #detail .broke")) {
        $("#headline").textContent = "Can’t read your work";
        $("#detail").innerHTML = split.stopped(Date.now() / 1000, answered ? "Dailies could not read this project." : "Can’t reach Dailies.");
      }
    }
    if (answered && !data) {
      $("#headline").textContent = "Can’t read your work";
      $("#detail").replaceChildren();
    }

    $("#error").textContent = error.failed ? error.message + " Trying again."
      : "Updates paused. Check the server and run dailies info to check the database. Retrying automatically.";
    $("#error").hidden = false;
  } finally {
    if (request === controller) request = null;
    if (!request) window.showPage?.(); // The offline demo has no start script.
  }
}
document.addEventListener("change", async (event) => {
  const picker = event.target;
  if (picker.id !== "issue-priority" || !data.issue) return;
  const issue = data.issue;
  if (savingPriority) {
    picker.value = issuePriority(issue);
    return;
  }
  const priority = picker.value;
  if (data.demo) {
    demoPriorities.set(issue.key, priority);
    return;
  }
  savingPriority = true;
  picker.setAttribute("aria-busy", "true");
  try {
    const reply = await fetch("/api/settings", {
      method:"POST", headers:{"Content-Type":"application/json","X-Dailies":"1"},
      body:JSON.stringify({name:"sidebar-priority", issue:issue.key, value:priority, revision:issue.priorityRevision}),
    });
    if (reply.status === 409) {
      const {setting} = await reply.json();
      await load(true);
      const message = selected === issue.key && $("#priority-message");
      if (message) message.textContent = `Changed to “${sidebarPriorities[setting.value]}” somewhere else. Choose again to replace it.`;
      return;
    }
    if (!reply.ok) throw new Error();
    if (priority === "pinned" && selected === issue.key) page = 0;
    await load(true);
  } catch {
    if (selected === issue.key) {
      const current = $("#issue-priority");
      if (current) current.value = issuePriority(issue);
      const message = $("#priority-message");
      if (message) message.textContent = "Could not save its place. Try again.";
    }
  } finally {
    savingPriority = false;
    $("#issue-priority")?.setAttribute("aria-busy", "false");
  }
});
function focusWorkHeading() {
  $("#headline").focus({preventScroll:true});
}
// Open another page from the menu, from More or from a link.
async function goTo(target, project = "", choice = {}) {
  if (tourIndex >= 0) visitChapter(-1);
  if (target !== view || view === "portfolio" || view === "work") $("#search").value = target === "team" ? teamSearch : "";
  resetIssueFilters();
  page = 0;
  forecastHypothetical = false;
  if (target !== "forecast") {
    selected = "";
    tab = "Tasks";
  }
  if (["portfolio", "people", "work"].includes(target) || drills[target]) projectName = project;
  drill = choice;
  foldPage();
  expanded = "";
  resetMilestoneTasks();
  view = target;
  saveRoute(true);
  await load();
  window.scrollTo(0, 0);
}
function filter() {
  clearTimeout(timer);
  if (view === "team") teamSearch = $("#search").value;
  forecastHypothetical = false;
  selected = "";
  page = 0;
  pageOpens.clear();
  load();
}
let timer;
$("#search").oninput = () => {
  clearTimeout(timer);
  const from = pageName();
  // Somebody may open a result before this runs, and must not be sent back to the list.
  timer = setTimeout(() => { if (pageName() === from) filter(); }, 150);
};
$("#project").onchange = (e) => {
  if (view === "team") teamProject = e.target.value;
  else projectName = e.target.value;
  expanded = "";
  resetMilestoneTasks();
  saveRoute();
  filter();
};
// Switch between Simple and Full. Leaving Full closes what only Full can show.
async function showDetail(value) {
  detail = value;
  if (value === "simple") {
    tab = "Tasks";
    // One milestone has a picture of its own. The unplanned tasks do not.
    if (expanded === "unassigned") expanded = "";
    resetMilestoneTasks();
    if (!protectedWorkspace) roadmapScope().clear();
    releaseDrills.delete(projectName);
  }
  try { localStorage.setItem("dailies.now.detail", value); } catch (_) {
    // The choice still applies to this page.
  }
  saveRoute();
  await load(true);
  if (document.activeElement === document.body) focusWorkHeading();
}
document.addEventListener("change", (e) => {
  if (e.target.name === "detail") {
    showDetail(e.target.value);
    return;
  }
  if (e.target.id === "briefing-days") {
    briefingDays = Number(e.target.value);
    saveRoute();
  } else if (e.target.id === "activity-hours") activityHours = Number(e.target.value);
  else return;
  page = 0;
  load();
});
$("#refresh").onclick = () => load(true);
const spacePanel = $("#space-panel");
let spaceRequest;
function spaceSize(bytes) {
  if (bytes == null) return "Unknown";
  const units = ["B","KiB","MiB","GiB","TiB","PiB"];
  let i=0;
  while (bytes>=1024 && i<units.length-1) { bytes/=1024; i++; }
  return bytes.toLocaleString(undefined,{maximumFractionDigits:2})+" "+units[i];
}
function storageGrowth(report) {
  const h = report.growth;
  if (!h) return report.history_error ? `<p>${esc(report.history_error)}</p>` : "";
  if (!h.samples) return "<p>No daily history. Save a sample with <code>dailies storage --record-day</code>.</p>";
  const delta = bytes => (bytes > 0 ? "+" : bytes < 0 ? "−" : "") + spaceSize(Math.abs(bytes));
  const change = (label, value) => value
    ? `<p><b>${label} · ${delta(value.bytes)}</b></p>
      <dl>${Object.entries(value.categories).filter(([,n])=>n).map(([key,n])=>
        `<div><dt>${esc(key)}</dt><dd>${delta(n)}</dd></div>`).join("")}</dl>`
    : `<p>${label} · No baseline</p>`;
  return `<h3>Allocation change</h3><p>${h.samples} daily samples · last ${esc(h.last)} UTC</p>
    ${change("7 days", h.week)}${change("30 days", h.month)}
    ${h.imports.length ? `<p>Imports · ${esc(h.imports.join(", "))}</p>` : ""}
    <p>Volume reserve · ${h.reserve_days == null ? "needs 8 consecutive stable daily samples ending today" :
      h.reserve_days === 0 ? "reached" : "about " + h.reserve_days + " days at the recent rate"}</p>`;
}

function spaceBreakdown(result) {
  if(result.breakdown_error) return `<p>${esc(result.breakdown_error)}</p>`;
  const b=result.breakdown;
  if(!b) return '<button class="text-action" type="button" data-breakdown>Inspect database pages</button><p>Opens this workspace read-only. A protected workspace may require unlocking.</p>';
  const entries=[["Attachments",b.attachment_bytes],["Profile photos",b.photo_bytes],["Other data and overhead",b.other_bytes],["Reusable inside SQLite",b.reusable_bytes]];
  let offset=0;
  const complete=b.other_bytes!=null && b.page_bytes>0;
  const segments=complete?entries.map(([,bytes],i)=>{
    const start=offset;
    offset+=bytes;
    return `<rect class="page-group-${i}" x="${100*start/b.page_bytes}" width="${100*bytes/b.page_bytes}" height="1"></rect>`;
  }).join(""):"";
  return `<h3 tabindex="-1">Database pages · ${spaceSize(b.page_bytes)}</h3>
    ${complete?`<svg aria-hidden="true" class="page-strip" viewBox="0 0 100 1" preserveAspectRatio="none">${segments}</svg>`:""}
    <dl>${entries.map(([label,value],i)=>`<div><dt>${complete?`<span aria-hidden="true" class="page-group-${i}"></span>`:""}${label}</dt><dd>${spaceSize(value)}</dd></div>`).join("")}</dl>
    ${b.other_bytes==null?"<p>Incomplete totals · inspection limit reached.</p>":""}
    <p>${esc(b.scope)} Reusable pages can hold future writes.</p>`;
}

async function measureStorage(details=false){
  spaceRequest?.abort();
  const report=$("#space-report");
  report.replaceChildren();
  if (!spacePanel.open || spacePanel.hidden) return;
  const form=$("#space-form");
  if (!form.reportValidity()) return;
  const request=new AbortController();
  spaceRequest=request;
  report.textContent=details?"Inspecting database pages…":"Measuring files…";
  try {
    const query=new URLSearchParams({view:"storage",reserve:form.elements.reserve.value});
    if(details) query.set("breakdown","1");
    const response=await fetch("/api/work?"+query,{headers:{"X-Dailies":"1"},signal:request.signal});
    if (!response.ok) throw new Error();
    const result=await response.json();
    if(request.signal.aborted) return;
    report.innerHTML=`<strong>${spaceSize(result.allocated)}</strong> allocated
      <p>${spaceSize(result.logical)} combined file length</p>
      <dl>${result.files.map(row=>`<div><dt>${esc(row.label)}</dt><dd>${spaceSize(row.allocated)}</dd></div>`).join("")}</dl>
      <p>${spaceSize(result.free)} free on this volume</p>
      <b class="${result.headroom<=0?"attention":""}">${spaceSize(Math.abs(result.headroom))} ${result.headroom<0?"below":"above"} a ${spaceSize(result.reserve)} reserve</b>
      <p>${esc(result.scope)} This comparison does not reserve space.</p>${spaceBreakdown(result)}${storageGrowth(result)}`;
    const inspect=report.querySelector("[data-breakdown]");
    if(inspect) inspect.onclick=()=>measureStorage(true);
    if(details) {
      const heading=report.querySelector("[tabindex]");
      heading?.focus({preventScroll:true});
      heading?.scrollIntoView({block:"center"});
    }
  } catch {
    if(!request.signal.aborted) report.textContent="Storage measurement unavailable. Check the workspace and retry.";
  }
}
spacePanel.ontoggle=()=>measureStorage();
$("#space-form").onsubmit=e=>{e.preventDefault();measureStorage();};
$("#space-form").oninput=()=>{spaceRequest?.abort();$("#space-report").textContent="Measure again to compare this reserve.";};
$("#using").addEventListener("close",()=>{spaceRequest?.abort();spacePanel.open=false;$("#space-report").replaceChildren();});
function openHelp(part) {
  spacePanel.hidden=Boolean(window.dailiesSnapshot || data?.demo);
  if (part === "storage") {
    spacePanel.open = true;
    measureStorage();
  }
  $("#using").showModal();
  const target = {appearance, links: $("#tool-links input"), storage: spacePanel.querySelector("summary")}[part];
  target?.focus();
  target?.scrollIntoView({block: "center"});
}
$("#close").onclick = () => $("#using").close();
document.addEventListener("keydown", (e) => {
  if ($("dialog[open]") || e.ctrlKey || e.metaKey || e.altKey) return;
  // Customizable selects deliver keyboard events to the focused option.
  if (e.target.matches("option") ||
      (e.target.matches("select") && CSS.supports("selector(:open)") && e.target.matches(":open"))) return;
  if (e.key === "/" && !e.target.matches("input,textarea,[contenteditable]")) {
    e.preventDefault();
    find();
  }
  if (e.key === "Escape") {
    if ($("#search").value && !$("#search").hidden) {
      $("#search").value = "";
      filter();
    }
  }
});
const editor = document.createElement("dialog");
editor.id = "task-editor";
document.body.append(editor);
function openEditor(action,id) {
  const {key, revision, tasks} = data.issue;
  const task=tasks.find(t=>t.id===id);
  const waiting=task?.status==="waiting";
  const title=({correct:"Save correction",describe:"Save description",link:"Attach a link",wait:waiting?"Assign this wait":"Start a wait",start:"Start timer",pause:waiting?"End wait":"Pause timer"})[action];
  const hint=waiting && action==="pause" ? "The wait will end and this task will return to To do." :
    action==="start" ? "Active time starts now. Previously recorded work stays in the total." :
    action==="pause" ? "Active time will stop until the task resumes." :
    action==="wait" ? "Active time stops. Waiting time is recorded separately until work resumes or the wait ends." : "";
  editor.innerHTML=`<form>
    <h2>${title}</h2><p>${esc(key)}${task?" · #"+task.id+" "+esc(task.name):""}</p>
    ${action==="correct" ? `<label>Title<input name="title" required maxlength="300" value="${esc(task?.name||data.issue.title)}"></label><label>Reason<input name="reason" required maxlength="300"></label><p>The original title stays in history. Timers and progress stay unchanged.</p>` : ""}
    ${action==="describe" ? `<label>Issue description<textarea name="description" rows="7" maxlength="2000" placeholder="What problem does this solve? Give an example and explain when it’s done.">${esc(data.issue.description || "")}</textarea></label><p>Leave empty to clear. Earlier descriptions stay in note history.</p>` : ""}
    ${action==="link" ? `<label>Type<select name="category"><option value="link">Link</option><option value="issue">Issue</option><option value="pr">Pull request</option><option value="branch">Branch</option><option value="commit">Commit</option><option value="build">Build</option><option value="doc">Document</option></select></label>
      <label>URL or owner/repo#123 (choose Issue for tickets)<input name="url" placeholder="https://…" maxlength="4096" required></label>
      <label>Label (optional)<input name="label" maxlength="200" placeholder="e.g. Feature branch"></label>` : ""}
    ${action==="wait" ? `<label>Waiting on<input name="on" value="${esc(task.waits.at(-1)?.on || data.viewer)}" maxlength="100" placeholder="Leave empty for unassigned"></label>
      <label>What do you need?<input name="reason" maxlength="1000" value="${esc(waiting ? task.detail : "")}" required></label>` : ""}
    ${hint ? "<p>"+hint+"</p>":""}
    ${data.editable ? "" : '<p>Read-only view. Run this command in your terminal, or launch <code>dailies web --edit</code> to save here.</p><pre></pre>'}
    <div role="alert"></div><div class="actions"><button type="button" id="cancel-edit">Cancel</button><button type="submit">${data.editable?title:"Copy command"}</button></div></form>`;
  const form=editor.querySelector("form");
  const fields=()=>Object.fromEntries(new FormData(form));
  const quote=s=>"'"+s.replaceAll("'","'\\''")+"'";
  function command() {
    const f=fields();
    const args=action==="correct" ? ["--title="+quote(f.title),"--reason="+quote(f.reason),"--revision",revision,...(id?["--task",id]:[])] :
      action==="describe" ? (f.description ? ["--",quote(f.description)] : ["--clear"]) :
      action==="link" ? [quote(f.url),"--kind",f.category,...(id?["--task",id]:[]),...(f.label?["--label",quote(f.label)]:[])] :
      action==="wait" ? [id,quote(f.reason),...(f.on?["--on",quote(f.on)]:[])] : [id];
    return ["dailies",action,quote(key),...args].join(" ");
  }
  if(!data.editable) {
    form.oninput=()=>form.querySelector("pre").textContent=command();
    form.oninput();
  }
  $("#cancel-edit").onclick=()=>editor.close();
  form.onsubmit=async e=>{
    e.preventDefault();
    const submit=form.querySelector("[type=submit]");
    submit.disabled=true;
    try {
      if(data.editable) {
        const res=await fetch("/api/task",{method:"POST",headers:{"Content-Type":"application/json","X-Dailies":"1"},
          body:JSON.stringify({action,key,task:id,revision,...fields()})});
        if(!res.ok) throw new Error((await res.json()).error);
      } else await navigator.clipboard.writeText(command());
      editor.close();
      await load(true);
    } catch(err) {
      form.querySelector("[role=alert]").textContent=err.message;
      submit.disabled=false;
    }
  };
  editor.showModal();
  form.querySelector("input")?.focus();
}
document.addEventListener("click", async (e) => {
  const button = e.target.closest("button, a[data-key], a[data-project], a[data-view], a[data-open-goal], a[data-drill]");
  if (!button) return;
  const d = button.dataset;
  // A link inside a drawing keeps its lower case name.
  if (button.tagName.toLowerCase() === "a") {
    // A new tab or window follows the address. Here it changes the page in place.
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
  }
  if(button.id==="retry") return load(true);
  if(button.id==="pick-status") return pickStatuses();
  if(button.id==="current-status") return applyStatuses([]);
  if (button.hasAttribute("data-show")) {
    shown = d.show;
    pageOpens.clear();
    saveRoute();
    return load();
  }
  if (d.open || d.closeGroup) {
    const name = d.open || d.closeGroup;
    const links = () => [...$("#detail").querySelectorAll(".rows > li a[id]")];
    const before = new Set(links().map((link) => link.id));
    if (d.open) pageOpens.set(name, (pageOpens.get(name) || 0) + 1);
    else pageOpens.delete(name);
    await load();
    // Continue at the first new row, because the button moved down or went away.
    const group = document.getElementById("group-" + name)?.closest("section");
    if (d.open) links().find((link) => !before.has(link.id))?.focus({preventScroll: true});
    else {
      document.getElementById("open-" + name)?.focus();
      group?.scrollIntoView({block: "nearest"});
    }
    return;
  }
  if (button.id === "all-tasks") {
    showAllTasks = showAllTasks === data.issue.key ? "" : data.issue.key;
    render();
    $("#all-tasks")?.focus();
    return;
  }
  // Some titles write their own facts in place. The others are told under Full.
  if (d.words && pictures.toggle(d.words)) {
    render();
    document.getElementById("words-" + d.words)?.focus();
    return;
  }
  if (button.id === "see-full" || d.words) return showDetail("full");
  const folds = {"feed-earlier": () => { unfolded.feed += FEED_FIRST; }, "all-goals": () => { unfolded.goals = !unfolded.goals; },
    "all-questions": () => { unfolded.questions = !unfolded.questions; }}[button.id];
  if (folds) {
    folds();
    render();
    if (!button.isConnected) document.getElementById(button.id)?.focus();
    return;
  }
  if (d.drill) {
    const {view: page, project = "", ...choice} = JSON.parse(d.drill);
    await goTo(page, project, choice);
    focusWorkHeading();
    return;
  }
  if (d.openGoal) {
    expanded = d.openGoal;
    shown = "";
    foldPage();
    resetMilestoneTasks();
    saveRoute(true);
    await load();
    window.scrollTo(0, 0);
    const heading = $("#milestone-title");
    if (heading) heading.focus();
    else focusWorkHeading();
    return;
  }
  const elsewhere = {
    "more-inbox": openInbox, "more-dashboards": () => openDashboards(), "more-appearance": () => openHelp("appearance"),
    "more-links": () => openHelp("links"), "more-storage": () => openHelp("storage"), "more-help": () => openHelp(),
    "more-news": openReleases, "more-tour": () => visitChapter(0, "tour-next"),
  }[button.id];
  if (elsewhere) return elsewhere();
  if(d.budget) return inspectBudget(button,d.budget);
  if (button.id === "compare-plan") return comparePlan();
  if (d.releaseFilter || d.releasePage) {
    const current = releaseDrills.get(projectName);
    if (d.releaseFilter && current?.filter === d.releaseFilter) releaseDrills.delete(projectName);
    else releaseDrills.set(projectName, {filter:d.releaseFilter || current.filter, page:Number(d.releasePage || 1)});
    saveRoute();
    await load();
    document.getElementById(d.releaseFilter ? button.id : "release-" + current.filter)?.focus();
    return;
  }
  if (d.release || button.id === "reset-roadmap") {
    releaseDrills.delete(projectName);
    const scope = roadmapScope();
    if (!d.release) scope.clear();
    else if (scope.has(d.release)) scope.delete(d.release);
    else scope.add(d.release);
    saveRoute();
    await load();
    if (!d.release) document.querySelector("[data-release]")?.focus();
    return;
  }
  if(d.watch || button.id==="clear-watch") {
    if(!d.watch) watched.clear();
    else if(watched.has(d.watch)) watched.delete(d.watch);
    else if(watched.size<25) watched.add(d.watch);
    saveRoute();
    load();
    return;
  }
  if (button.hasAttribute("data-up-milestone")) {
    const parent = [...document.querySelectorAll("[data-milestone]")].find(row => row.dataset.milestone === expanded);
    parent?.click();
    parent?.focus();
    parent?.scrollIntoView({block: "center"});
    return;
  }
  if (d.windowIssue) {
    resetMilestoneTasks();
    taskIssue = d.windowIssue;
    saveRoute(true);
    await load();
    if (view === "portfolio" && taskIssue === d.windowIssue) $("#milestone-title")?.focus();
    return;
  }
  if(d.journey) {
    view="portfolio";
    expanded=d.journey;
    resetMilestoneTasks();
    if (d.member) {
      projectName = d.issueProject;
      $("#project").value = projectName;
      $("#search").value = "";
      page = 0;
      taskIssue = d.member;
    }
    saveRoute(true);
    await load();
    const heading = $("#milestone-title");
    if (heading && view === "portfolio" && expanded === d.journey && document.activeElement === document.body) {
      heading.focus({preventScroll:true});
      heading.scrollIntoView({block:"start"});
    }
    return;
  }
  if (d.withdrawal) return withdrawalStatus(data.issue.key, d.withdrawal, button.id);
  if(d.action) {openEditor(d.action,Number(d.task)||null);return;}
  if (button.hasAttribute("data-person") || button.id === "clear-team") {
    teamPerson = d.person || "";
    if (button.id === "clear-team") {
      $("#search").value = "";
      teamProject = "";
    }
    saveRoute();
    filter();
  }
  if (d.example && data.demo) {
    tab = "Preflight";
    setSelection(d.example);
    load();
  }
  if (d.view) {
    await goTo(d.view);
    if (!button.isConnected || !button.closest(".views")) focusWorkHeading();
    return;
  }
  if (button.hasAttribute("data-project")) {
    await goTo("portfolio", d.project);
    if (pageName() !== "projects" || !d.project) focusWorkHeading();
    return;
  }
  if (d.openBlocked || button.hasAttribute("data-milestone")) {
    expanded = d.openBlocked || (expanded === d.milestone ? "" : d.milestone);
    resetMilestoneTasks();
    saveRoute(true);
    const panel = document.getElementById("milestone-detail");
    panel.innerHTML = expanded ? milestoneDetail(data.overview.plan.groups) : "";
    document.querySelectorAll("[data-milestone]").forEach((other) => {
      other.setAttribute("aria-expanded", String(other.dataset.milestone === expanded));
    });
    if (d.openBlocked) {
      const heading = $("#milestone-title");
      heading?.focus({preventScroll: true});
      heading?.scrollIntoView({block: "start"});
    }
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
    else if (button.closest("#milestone-detail")?.querySelector("[data-window-issue]")) issueAnchor = d.scopeIssue;
    saveRoute();
    load();
  }
  if (d.scopePage !== undefined) {
    taskPage = Number(d.scopePage);
    saveRoute();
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
    if (!$("#search").hidden) $("#search").value = "";
    const fromMilestone = button.classList.contains("open-milestone-issue");
    if (fromMilestone) tab = "Tasks";
    if (button.hasAttribute("data-cross-project")) {
      resetIssueFilters();
      projectName = d.issueProject || "";
      page = 0;
    }
    view = "work";
    const openDelivery = button.hasAttribute("data-open-delivery");
    setSelection(d.key, true, openDelivery ? "Delivery" : null);
    saveRoute();
    await load();
    window.scrollTo(0, 0);
    if (selected === d.key) focusWorkHeading();
  }
  if (d.page) {
    page += Number(d.page);
    forecastHypothetical = false;
    selected = "";
    load();
  }
  if (button.id === "mark-seen") {
    button.disabled = true;
    await acknowledge(data.issue);
    return;
  }
  if (button.id === "retry-seen") {
    seenFailure = "";
    await load(true);
    return;
  }
  if (button.id === "catchup-timeline") $(".timeline, .happened")?.scrollIntoView({ block: "start" });
  if (d.treePage) {
    hierarchyOffset += Number(d.treePage) * data.issue.hierarchy.limit;
    load();
  }
  if (d.dependencyPage) {
    dependencyOffset = Number(d.dependencyPage);
    const issueKey = selected;
    await load();
    if (selected === issueKey && tab === "Hierarchy") $("#dependent-heading")?.focus();
  }
  if (d.tab) {
    tab = tab === d.tab ? "Tasks" : d.tab;
    if (tab==="Hierarchy") load();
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
    resetIssueFilters();
    $("#search").value = "";
    $("#project").value = projectName = "";
    saveRoute();
    filter();
  }
  if (button.id === "issue-discussions" || d.discussTask || d.discussFile) {
    openThread(data.issue.key,"",d.discussTask?{task:Number(d.discussTask)}:d.discussFile?{file:d.discussFile}:{});
    return;
  }
  if (button.id === "save-watch") { openDashboards(); return; }
  if (button.id === "issue-decisions") { openFinder(data.issue.key); return; }
  if (button.id === "preview-plan") { previewPlan(data.issue.key); return; }
  if (button.id === "copy-pickup") {
    const text = $("#pickup textarea");
    const message = $("#pickup-message");
    try {
      await navigator.clipboard.writeText(text.value);
      message.textContent = "Handoff copied.";
    } catch {
      text.hidden = false;
      text.select();
      message.textContent = "Text selected. Use your browser’s copy command.";
    }
  }
  if (button.id === "copy-brief") {
    const text = $("#brief-text");
    try {
      await navigator.clipboard.writeText(text.value);
      if ($("#brief-message")) $("#brief-message").textContent = "Summary copied.";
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
    setTimeout(() => (button.textContent = selected), 1200);
  }
});
window.addEventListener("hashchange", () => location.reload());
// The pictures and the feed change places on a narrow screen, so the page is written again.
pictures.narrow.addEventListener("change", () => { if (data) render(); });
load().then(()=>{
  const focus=route.get("task");
  if (focus && /^[0-9]+$/.test(focus) && route.get("issue")===data?.issue?.key) {
    const row=document.querySelector('[data-focus-task="'+focus+'"]');
    row?.focus();
    row?.scrollIntoView({block:"center"});
  }
  if(route.get("shift")==="1" && data?.issue?.handoffPreview && route.get("issue")===data.issue.key) previewPlan(data.issue.key,true);
  else if(route.get("find")==="1") find();
  else if(route.get("dashboard")) openDashboards(route.get("dashboard")); else if(route.get("message")) openThread("",route.get("message")); else if(localDecision && route.get("issue")) openFinder(route.get("issue"),localDecision);});
if (!window.dailiesSnapshot) {
  setInterval(tickClocks, 1000);
  setInterval(checkInbox, 30000);
  setInterval(() => {
    if (!document.hidden && !request) load();
  }, 2000);
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) load();
});

const releaseDialog = $("#releases");
const releaseSearch = $("#release-search");
const releaseHistory = $("#release-history");
const checkButton = $("#check-update");
let releases;
let nextCheck = 0;
let newsLine = "Changes in each version";

function releaseDate(day) {
  return new Date(day + "T12:00:00").toLocaleDateString(undefined, {
    month: "short", day: "numeric", year: "numeric",
  });
}

function showReleases() {
  if (!releases) return;
  const query = releaseSearch.value.trim().toLowerCase();
  const sections = releases.map((release) => {
    const {version, title, status, date, changes, issues, fixes} = release;
    const entries = changes.map(([label, description, command]) => {
      const refs = [issues[label], ...(fixes?.[label] || [])].map(n => "#" + n);
      const fields = [version, title, status, date, label, description, command, ...refs];
      if (!fields.join(" ").toLowerCase().includes(query)) return "";
      return `<li><div class="change-heading"><strong>${esc(label)}</strong>
        ${refs.map(ref => `<a href="https://github.com/troylar/dailies/issues/${ref.slice(1)}"
          target="_blank" rel="noopener noreferrer">${esc(ref)}</a>`).join(" ")}</div>
        <p>${esc(description)}</p>
        <button class="copy-example" title="Copy command" aria-label="Copy ${esc(command)}">
          <code>${esc(command)}</code>${icon("copy")}</button></li>`;
    }).join("");
    if (!entries) return "";
    return `<section class="edition"><div class="release-meta">
      <b>${esc(version)}</b><span>${esc(status)}</span>
      <time>${esc(releaseDate(date))}</time></div>
      <div><h3>${esc(title)}</h3><ul>${entries}</ul></div></section>`;
  }).join("");
  releaseHistory.innerHTML = sections || '<p role="status">No matching changes. Try a feature, version or issue number.</p>';
  releaseHistory.scrollTop = 0;
}

async function readReleases() {
  try {
    const response = await (window.dailiesSnapshot || fetch)("/releases.json", {headers: {}});
    if (!response.ok) throw new Error();
    releases = await response.json();
    const build = releases[0];
    $("#build-version").textContent = `Dailies ${build.version} · Updated ${releaseDate(build.date)}`;
    if (releaseDialog.open) showReleases();
  } catch {
    releases = null;
    releaseHistory.textContent = "Couldn’t load release notes. Close and reopen to retry.";
  }
}

function openReleases() {
  firstVisit = null;
  releaseSearch.value = "";
  releaseDialog.showModal();
  releaseSearch.focus();
  if (releases) showReleases();
  else readReleases();
}
$("#build-version").onclick = openReleases;
$("#close-releases").onclick = () => releaseDialog.close();
releaseDialog.onclose = firstLook;
releaseSearch.oninput = showReleases;
releaseHistory.onclick = async (event) => {
  const button = event.target.closest(".copy-example");
  if (!button) return;
  const code = button.querySelector("code");
  try {
    await navigator.clipboard.writeText(code.textContent);
    button.querySelector("svg").outerHTML = icon("check");
    setTimeout(() => button.querySelector("svg").outerHTML = icon("copy"), 1800);
  } catch {
    window.getSelection().selectAllChildren(code);
  }
};

async function checkUpdates(automatic) {
  if (checkButton.disabled) return;
  checkButton.disabled = true;
  const output = $("#update-status");
  if (!automatic) output.textContent = "Checking PyPI…";
  try {
    const response = await fetch("/api/update" + (automatic ? "?auto=1" : ""), {headers: {"X-Dailies":"1"}});
    if (!response.ok) throw new Error();
    const {latest, status, checked, installed} = await response.json();
    if (status === "disabled") return;
    const messages = {
      current: "You have the latest stable release.",
      ahead: "This build is ahead of PyPI " + latest + ".",
      available: "Dailies " + latest + " is available.",
    };
    if (!messages[status]) throw new Error();
    const available = status === "available";
    newsLine = available ? messages[status] : "Changes in each version";
    if ($("#more-news small")) $("#more-news small").textContent = newsLine;
    output.textContent = "Installed " + installed + " · " + messages[status] + " Checked " + stamp(checked).toLocaleString() + ".";
    if (available) {
      const instruction = document.createElement("p");
      instruction.textContent = "Stop Dailies processes, then run dailies update --apply " + latest + " in your terminal.";
      output.append(instruction);
    }
  } catch {
    output.textContent = "Couldn’t check PyPI. Check your connection and try again.";
  } finally {
    checkButton.disabled = false;
  }
}

function startUpdateChecks() {
  if (window.dailiesSnapshot || data.demo || document.hidden || Date.now() < nextCheck) return;
  nextCheck = Date.now() + 86400000;
  checkUpdates(true);
}

checkButton.hidden = Boolean(window.dailiesSnapshot);
checkButton.onclick = () => checkUpdates(false);
readReleases();
