"""Local, append-only issue histories. All timestamps are Unix seconds."""

import re
import shlex
from collections import defaultdict
from dataclasses import dataclass, field
from math import ceil, floor
from statistics import median
from urllib.parse import urlsplit

from .policy import evaluate

IDLE = 90 * 60
COMMAND_HEARTBEAT = 5 * 60
PR_STATES = ("draft", "open", "review", "changes", "approved", "merged", "closed")


LINK_TYPES = ("link", "issue", "pr", "branch", "commit", "build", "doc")


def is_routine(event):
    return event["kind"] == "pulse" or event.get("action") == "pulse" or event.get("check_in") is True


DESCRIPTION_PREFIX = "Issue context · "


def is_description(event):
    """True for dedicated revisions and legacy prefixed issue notes (never task notes)."""
    if event["kind"] != "note" or event.get("id") is not None:
        return False
    return bool(event.get("context")) or event["detail"].startswith(DESCRIPTION_PREFIX)


def web_url(value, *, issue=False):
    """Keep explicit URLs intact. Legacy attachment shorthand denotes a PR."""
    match = re.fullmatch(r"([\w.-]+/[\w.-]+)#([0-9]+)", value)
    if match:
        if issue:
            if match[2].startswith("0") or any(part in (".", "..") for part in match[1].split("/")):
                return None
            return f"https://github.com/{match[1]}/issues/{match[2]}"
        return f"https://github.com/{match[1]}/pull/{match[2]}"
    try:
        url = urlsplit(value)
        if issue:
            # urlsplit validates malformed and out-of-range ports on access.
            _ = url.port
        if (
            url.scheme in ("http", "https")
            and url.hostname
            and url.username is None
            and "\\" not in value
            and value.isprintable()
            and not any(c.isspace() for c in value)
        ):
            return value
    except ValueError:
        pass
    return None


def pr_key(ref):
    """Treat a github.com pull URL and its short reference as one PR."""
    m = re.fullmatch(
        r"https?://github[.]com/([^/?#]+/[^/?#]+)/pull/([0-9]+)(?:[/?#].*)?", ref, re.IGNORECASE
    )
    if m:
        return f"{m[1]}#{m[2]}".lower()
    if re.fullmatch(r"[^/ ]+/[^/ ]+#[0-9]+", ref):
        return ref.lower()
    return ref


class Error(ValueError):
    pass


def require(test, message):
    if not test:
        raise Error(message)


def merged(intervals, lo=0, hi=float("inf")):
    total = 0
    for a, b in sorted(intervals):
        total += max(0, min(b, hi) - max(a, lo))
        lo = max(lo, b)
    return total


def band(samples):
    seq = sorted(samples)
    if len(seq) < 3:
        return None
    n = len(seq) - 1
    return [seq[floor(0.25 * n)], median(seq), seq[ceil(0.75 * n)]]


def happened(event):
    """When the work happened. None if it was sent too late to tell."""
    if "time_unknown" in event:
        return None
    return event.get("happened_at", event["at"])


def unknown_times(events) -> set[float]:
    """When each change arrived that was sent too late to time. None of these is when work happened."""
    return {event["at"] for event in events if "time_unknown" in event}


@dataclass
class Task:
    id: int
    name: str
    parent: int = 0
    test: bool = False
    status: str = "todo"
    since: float = 0
    actor: str = ""
    user: str = ""
    detail: str = ""
    children: list = field(default_factory=list)
    spans: list = field(default_factory=list)
    held: list = field(default_factory=list)  # Who had each span, as (actor, user).
    waits: list = field(default_factory=list)
    started: float | None = None
    paused_at: float | None = None
    origin: str | None = None
    answer: dict | None = None  # Set until the task moves on.
    timed: bool = True  # Whether since is the time the work happened, not only when it arrived.
    untimed: bool = False  # Whether some work on this task has no known duration.

    def stale(self, t):
        return self.status == "active" and t - self.since > IDLE

    def intervals(self, t):
        running = self.status == "active" and self.timed
        return self.spans + ([(self.since, min(t, self.since + IDLE))] if running else [])

    def change(self, event):
        known = happened(event)
        t = event["at"] if known is None else known
        # A length needs both ends, in order. Otherwise it is unknown, never a number.
        measured = self.timed and known is not None and known >= self.since
        self.origin = event.get("origin")
        if self.status == "active":
            if measured:
                self.spans.append((self.since, min(t, self.since + IDLE)))
                self.held.append((self.actor, self.user))
            else:
                self.untimed = True
        if self.status == "waiting":
            self.waits[-1].update(end=t, end_origin=self.origin)
            if not measured:
                self.waits[-1]["untimed"] = True
        self.answer = None
        if event.get("answer"):
            wait = self.waits[-1]
            self.answer = dict(
                text=event["detail"],
                at=t,
                by=event["user"],
                question=wait["reason"],
                asked_by=wait["actor"],
                asked_for=wait["user"],
            )
        if event["state"] == "waiting":
            self.waits.append(
                dict(
                    task=self.id,
                    origin=event.get("origin"),
                    name=self.name,
                    start=t,
                    end=None,
                    on=event.get("on"),
                    reason=event["detail"],
                    actor=event["actor"],
                    user=event.get("user", ""),
                    **({} if known is not None else {"untimed": True}),
                )
            )
        if event["state"] == "active" and self.started is None:
            self.started = t
        self.paused_at = t if event.get("kind") == "pause" and self.status == "active" else None
        self.since, self.timed = t, known is not None
        self.status = event["state"]
        self.actor = event["actor"]
        self.user = event.get("user", "")
        self.detail = event.get("detail", "")


def step_expiry(attempt: dict) -> float:
    """Unix deadline. Older events retain their original 90-minute allowance."""
    return attempt["last"] + attempt.get("idle_seconds", IDLE)


@dataclass
class Flow:
    names: list = field(default_factory=list)
    attempts: list = field(default_factory=list)
    current: dict = field(default_factory=dict)

    def status(self, name):
        return next((a["outcome"] for a in reversed(self.attempts) if a["name"] == name), "todo")

    def stale(self, t):
        return bool(self.current) and self.current["start"] is not None and t > step_expiry(self.current)

    def open(self, t):
        if not self.current:
            return {}
        a = self.current
        seconds = merged(a["pieces"]) + (
            min(t, step_expiry(a)) - a["start"] if a["start"] is not None else 0
        )
        return {**a, "seconds": seconds, "stale": self.stale(t)}

    def intervals(self, t):
        spans = [i for a in self.attempts for i in a["pieces"]]
        if self.current:
            spans.extend(self.current["pieces"])
            if self.current["start"] is not None:
                spans.append((self.current["start"], min(t, step_expiry(self.current))))
        return spans


def session_status(s, t, paused):
    if s["status"] not in ("running", "stale", "paused"):
        return s["status"]
    return "paused" if paused else "stale" if t - s["last"] > IDLE else "running"


class Delivery:
    """An ordered set of explicitly reported project milestones."""

    def __init__(self):
        self.stages = []
        self.index = 0
        self.waits = []
        self.waiting = None

    @property
    def finished(self):
        return bool(self.stages) and self.index == len(self.stages)

    def replay(self, e):
        """Project delivery events, including a policy's first stage assignment."""
        if e["kind"] in ("stages", "stage"):
            self.apply(e)
        elif e["kind"] == "policy" and not self.stages:
            self.apply(dict(kind="stages", names=e["profile"]["stages"], at=e["at"]))

    def apply(self, e):
        t = e["at"]
        if e["kind"] == "stages":
            self.stages = [{"name": n, "start": None, "end": None} for n in e["names"]]
            self.stages[0]["start"] = t
            return
        if self.waiting:
            self.waits.append((self.waiting["at"], t))
            self.waiting = None
        if e.get("reopen"):
            self.index = next(i for i, s in enumerate(self.stages) if s["name"] == e["name"])
            for i in range(self.index, len(self.stages)):
                self.stages[i] = {"name": self.stages[i]["name"], "start": None, "end": None}
            self.stages[self.index]["start"] = t
        elif e.get("wait"):
            self.waiting = {"at": t, "reason": e["wait"]}
        elif not e.get("resume"):
            self.stages[self.index].update(end=t, actor=e["actor"], user=e["user"], detail=e.get("detail"))
            self.index += 1
            if not self.finished:
                self.stages[self.index]["start"] = t

    def summary(self):
        current = self.stages[self.index] if self.stages and not self.finished else {}
        return {
            "done": self.index,
            "total": len(self.stages),
            "finished": self.finished,
            "next": current.get("name"),
            "since": current.get("start"),
            "waiting": self.waiting,
            "finished_at": self.stages[-1]["end"] if self.finished else None,
        }

    def report(self, t):
        rows = []
        for i, s in enumerate(self.stages):
            seconds = 0 if s["start"] is None else (s["end"] if s["end"] is not None else t) - s["start"]
            status = (
                "done"
                if i < self.index
                else "todo"
                if i > self.index
                else "waiting"
                if self.waiting
                else "current"
            )
            rows.append({**s, "seconds": seconds, "status": status})
        return rows


class Feature:
    def __init__(self, events=()):
        self.origin = "Python"
        self.stamp = None
        self.key = self.title = self.project = ""
        self.paused = False
        self.refs = []
        self.links = defaultdict(list)
        self.parent = None
        self.users = set()
        self.prs = {}
        self.profile = {}
        self.delivery = Delivery()
        self.sessions = {}
        self.live_sessions = {}
        self.tasks = {}
        self.flows = {}
        self.events = []
        self.changes = []
        self.original = None
        for e in events:
            self.apply(e)

    def leaves(self):
        return [t for t in self.tasks.values() if not t.children and t.status != "dropped"]

    def outstanding(self):
        for lane, flow in self.flows.items():
            names = dict.fromkeys([*flow.names, *(a["name"] for a in flow.attempts)])
            if flow.current:
                names[flow.current["name"]] = None
            for name in names:
                status = "running" if flow.current.get("name") == name else flow.status(name)
                if status != "ok":
                    yield lane, name, status

    def counts(self):
        return self.changes[-1][1:] if self.changes else (0, 0)

    def apply(self, e):
        kind = e["kind"]
        if e.get("user"):
            self.users.add(e["user"])
        if kind == "session":
            owner = (e["user"], e["actor"])
            sid = e["session"]
            if e["action"] == "start":
                if e.get("source"):
                    self.sessions[e["source"]]["successor"] = sid
                self.sessions[sid] = {
                    **e,
                    "status": "running",
                    "end": None,
                    "last": e["at"],
                    "successor": None,
                }
                self.live_sessions[owner] = sid
            elif e["action"] != "pulse":
                self.live_sessions.pop(owner)
                # Undo just this failed reservation. The attempt remains in the event stream.
                if e.get("launch_failed") and self.sessions[sid].get("source"):
                    self.sessions[self.sessions[sid]["source"]]["successor"] = None
                self.sessions[sid].update(
                    status=e["action"],
                    end=e["at"],
                    reason=e.get("detail"),
                    tokens=e.get("tokens"),
                    cost_usd=e.get("cost_usd"),
                )
        if e.get("session"):
            self.sessions[e["session"]]["last"] = e["at"]
        if kind == "resume":
            for sid in self.live_sessions.values():
                self.sessions[sid]["last"] = e["at"]
        self.delivery.replay(e)
        if kind == "correct":
            if e["id"] is None:
                self.title = e["title"]
            else:
                self.tasks[e["id"]].name = e["title"]
        if kind == "parent":
            self.parent = e["parent"]
        if kind == "policy":
            self.profile = e["profile"]
            for lane, names in self.profile.get("workflows", {}).items():
                if lane not in self.flows and not self.profile["managed"]["hold"]:
                    self.flows[lane] = Flow()
                    self.flows[lane].names = list(names)
            for item in self.prs.values():
                item.update(checks={}, advice={})
        if kind == "review":
            pr = self.prs[pr_key(e["ref"])]
            bucket = "advice" if e["source"] == "ai" else "checks"
            pr.setdefault(bucket, {})[e["check"]] = e
        if kind == "pr":
            pr = self.prs.setdefault(
                pr_key(e["ref"]),
                {
                    "ref": e["ref"],
                    "created": e["at"],
                    "title": "",
                    "tasks": [],
                    "review_seconds": 0,
                    "transitions": [],
                    "review_since": None,
                    "merged_at": None,
                    "author": "",
                },
            )
            if e.get("head") and e["head"] != pr.get("head"):
                pr.update(head=e["head"], checks={}, advice={})
                pr.pop("changes_since", None)
            # A fresh request for review does not itself resolve an objection.
            if e["status"] == "changes":
                pr.setdefault("changes_since", e["at"])
            elif e["status"] in ("approved", "merged"):
                pr.pop("changes_since", None)
            if pr["review_since"] is not None and e["status"] != "review":
                pr["review_seconds"] += e["at"] - pr["review_since"]
                pr["review_since"] = None
            if e["status"] == "review" and pr["review_since"] is None:
                pr["review_since"] = e["at"]
            if e["status"] == "merged" and pr["merged_at"] is None:
                pr["merged_at"] = e["at"]
            if e["status"] != pr.get("status"):
                # Keep summaries small. The timeline retains the entire history.
                pr["transitions"] = (pr["transitions"] + [[e["at"], e["status"]]])[-5:]
            pr.update(status=e["status"], updated=e["at"], user=e.get("user", ""), actor=e["actor"])
            for k in ("title", "author", "tasks"):
                if e.get(k):
                    pr[k] = e[k]
            if e["ref"].startswith(("https://", "http://")):
                pr["ref"] = e["ref"]
            pr["origin"] = e.get("origin")
        done, total = self.counts()
        if kind == "plan":
            self.profile = e.get("profile", {})
            self.key = e["key"]
            self.project = e["project"]
            self.title = e["title"]
        if kind in ("suspend", "resume"):
            self.paused = kind == "suspend"
            for task in self.tasks.values():
                if task.status == ("active" if self.paused else "suspended"):
                    task.change(
                        {
                            "at": e["at"],
                            "origin": e.get("origin"),
                            "actor": task.actor,
                            "user": task.user,
                            "state": "suspended" if self.paused else "active",
                        }
                    )
            for f in self.flows.values():
                a = f.current
                if a:
                    if self.paused:
                        a["pieces"].append((a["start"], min(e["at"], step_expiry(a))))
                        a["start"] = None
                    else:
                        a["start"] = a["last"] = e["at"]
        if kind in ("plan", "link"):
            self.refs.extend(e["refs"])
            if e.get("attachment"):
                self.links[e.get("id")].append(e["attachment"])
        if kind == "add":
            when = happened(e)
            since = e["at"] if when is None else when
            task = Task(e["id"], e["name"], e["parent"], e["test"], since=since, timed=when is not None)
            task.origin = e.get("origin")
            self.tasks[task.id] = task
            if not task.parent or self.tasks[task.parent].children:
                total += 1
            if task.parent:
                self.tasks[task.parent].children.append(task.id)
        if "state" in e:
            if self.original is None and kind in ("start", "done", "result"):
                self.original = {task.id for task in self.leaves()}
            task = self.tasks[e["id"]]
            done += int(e["state"] == "done") - int(task.status == "done")
            total += int(task.status == "dropped") - int(e["state"] == "dropped")
            task.change(e)
        if kind in ("flow", "begin", "end", "pulse"):
            f = self.flows.setdefault(e["lane"], Flow())
            if kind == "flow":
                f.names = list(e["names"])
            if kind == "begin":
                if f.names and e["name"] not in f.names:
                    f.names.append(e["name"])
                f.current = {**e, "last": e["at"], "start": e["at"], "pieces": []}
            if kind == "pulse":
                f.current["last"] = e["at"]
            if kind == "end":
                a = f.current
                cutoff = min(e["at"], step_expiry(a)) if e["outcome"] == "stopped" else e["at"]
                a["pieces"].append((a["start"], cutoff))
                f.attempts.append(
                    {
                        **a,
                        "end": e["at"],
                        "end_origin": e.get("origin"),
                        "seconds": merged(a["pieces"]),
                        "outcome": e["outcome"],
                        "exit": e.get("exit"),
                        "detail": e.get("detail", ""),
                    }
                )
                f.current = {}
        self.events.append(e)
        if (kind == "add" or "state" in e) and (not self.changes or self.changes[-1][1:] != (done, total)):
            self.changes.append((e["at"], done, total))

    def task(self, i):
        require(i in self.tasks, f"Unknown task {i} in {self.key}")
        return self.tasks[i]

    def change(self, kind, at, actor, user="", **data):
        """Validate a command and return just the new events for this transaction."""
        start = len(self.events)

        owner = (user, actor)
        sid = self.live_sessions.get(owner)

        def emit(*, event_kind=kind, **fields):
            if sid:
                fields.setdefault("session", sid)
            event = dict(at=at, actor=actor, user=user, kind=event_kind, origin=self.origin, **fields)
            if self.stamp:
                event.update(self.stamp(event))
            self.apply(event)

        if kind == "plan":
            require(not self.key, "Feature already exists. Use link or add.")
            emit(
                key=data["key"],
                profile=data.get("profile", {}),
                project=data.get("project") or "Personal",
                title=data["title"],
                refs=list(dict.fromkeys(data.get("refs", []))),
            )
        else:
            require(self.key, "Unknown feature. Use dailies plan first.")
        delivery = self.delivery
        if delivery.finished:
            require(
                kind in ("link", "note", "pr", "stage", "record", "parent", "correct")
                or (kind == "session" and data["operation"] != "start"),
                "Delivery complete. Reopen a stage first.",
            )
        if kind in ("suspend", "resume"):
            require(self.paused == (kind == "resume"), "Already paused." if self.paused else "Not paused.")
            require(
                not any(f.current.get("wrapped") for f in self.flows.values()),
                "A timed process is still running. Wait for it to exit before pausing.",
            )
            emit()
        elif self.paused and kind not in (
            "link",
            "note",
            "add",
            "flow",
            "pr",
            "session",
            "record",
            "correct",
            "review",
        ):
            raise Error("Feature paused. Use dailies resume first.")
        if kind == "session":
            self._session(owner, sid, data, emit)
        if kind == "stages":
            names = data["names"]
            require(
                names and len(names) == len(set(names)),
                "Supply distinct stages or configure a project default.",
            )
            require(not delivery.stages, "This feature already has a delivery plan.")
            emit(names=names, project_default=data.get("project_default", False))
        if kind == "stage":
            self._stage(data, emit, at)
        if kind == "review":
            pr = self.prs.get(pr_key(data["ref"]))
            rule = self.profile.get("review", {}).get("checks", {}).get(data["check"])
            require(rule, "Unknown check for this feature's review policy.")
            require(
                pr and pr.get("head") and data["head"] == pr["head"], "Expected the full current PR head."
            )
            require(data["source"] in (rule["source"], "ai"), "Expected " + rule["source"] + " evidence.")
            require(
                data.get("detail") and data["outcome"] in ("pass", "fail"),
                "Report evidence and an outcome.",
            )
            fields = {k: data[k] for k in ("ref", "head", "check", "source", "outcome", "detail")}
            if "managed" in self.profile:
                fields.update(digest=self.profile["digest"], rollout=self.profile["managed"]["rollout"])
            emit(**fields)
        if kind == "pr":
            self._pull_request(data, emit)
        if kind == "link":
            target = data.get("id")
            if target is not None:
                self.task(target)
            if target is not None or data.get("label") or data.get("category"):
                require(len(data["refs"]) == 1, "Attach one URL at a time.")
                url = web_url(data["refs"][0], issue=data.get("category") == "issue")
                require(url and len(url) <= 4096, "Use an HTTP(S) URL or owner/repo#123.")
                category = data.get("category") or "link"
                require(category in LINK_TYPES, "Unknown link type.")
                require(all(item["url"] != url for item in self.links[target]), "Already linked.")
                item = dict(url=url, category=category, label=data.get("label") or "")
                emit(id=target, refs=[], attachment=item, detail=f"{category} · {item['label'] or url}")
            else:
                refs = [s for s in dict.fromkeys(data["refs"]) if s not in self.refs]
                require(refs, "Already linked.")
                emit(refs=refs)
        if kind == "parent":
            require(data["parent"] != self.parent, "Parent is already set to that value.")
            emit(
                parent=data["parent"],
                detail="Under " + data["parent"] if data["parent"] else "Removed parent",
            )
        if kind == "correct":
            target = data.get("id")
            require(target is None or type(target) is int, "Choose a task.")
            previous = self.title if target is None else self.task(target).name
            values = (data.get("title"), data.get("reason"))
            require(
                all(isinstance(v, str) and v.isprintable() and v.strip() and len(v) <= 300 for v in values),
                "Give a title and reason, each up to 300 printable characters.",
            )
            title, reason = (v.strip() for v in values)
            require(title != previous, "Title unchanged.")
            emit(
                id=target,
                previous=previous,
                title=title,
                reason=reason,
                detail=f"Previously {previous} · {reason}",
                check_in=True,
            )
        if kind == "record":
            emit(topic=data["topic"], payload=data["payload"])
        if kind == "note":
            if data.get("id") is not None:
                self.task(data["id"])
            fields = {"check_in": True} if data.get("check_in") else {}
            if data.get("markdown"):
                body = data["detail"]
                require(
                    0 < len(body) <= 8192
                    and body.count("\n") < 128
                    and body.strip()
                    and body.replace("\n", "").isprintable(),
                    "Use printable Markdown up to 8192 characters and 128 lines.",
                )
                fields["markdown"] = True
            emit(id=data.get("id"), detail=data["detail"], **fields)
        if kind == "add":
            self._add(data, emit)
        if kind in ("start", "wait", "answer", "pause", "done", "result", "drop", "reopen"):
            self._task_change(kind, at, actor, user, data, emit)
        if kind in ("flow", "begin", "end", "pulse"):
            self._workflow(kind, at, actor, user, data, emit)
        require(len(self.events) > start, "No changes.")
        return self.events[start:]

    def _session(self, owner, sid, data, emit):
        action = data["operation"]
        name = data["session"]
        require(action in ("start", "end", "stop", "pulse", "handoff"), "Unknown session action.")
        metadata = {
            k: data[k]
            for k in ("model", "skill", "version", "repo", "branch", "worktree", "source")
            if data.get(k)
        }
        totals = {k: data[k] for k in ("tokens", "cost_usd") if data.get(k) is not None}
        require(
            not totals or action in ("end", "stop", "handoff"), "Report totals when closing the session."
        )
        require(not metadata or action == "start", "Set session metadata at start.")
        if action != "pulse":
            require(
                not any(
                    t.status in ("active", "suspended") and (t.user, t.actor) == owner
                    for t in self.tasks.values()
                ),
                "Release your running tasks first.",
            )
            require(
                not any(
                    f.current and (f.current.get("user"), f.current["actor"]) == owner
                    for f in self.flows.values()
                ),
                "End your workflow steps first.",
            )
        if action == "start":
            require(not self.paused, "Resume the feature before starting a session.")
            require(
                not sid and name not in self.sessions, "End the open session or choose a new session ID."
            )
            if data.get("source"):
                prior = self.sessions.get(data["source"])
                require(
                    prior and prior["status"] == "handoff" and not prior["successor"],
                    "Expected an unclaimed handoff.",
                )
        else:
            require(sid == name, "No matching session for this user and agent.")
            if action in ("handoff", "stop"):
                require(data.get("detail"), "Supply a handoff or interruption reason with --note.")
        if data.get("launch_failed"):
            require(action == "stop", "Only stopped sessions can report a failed launch.")
            metadata["launch_failed"] = True
        emit(session=name, action=action, detail=data.get("detail"), **metadata, **totals)

    def _stage(self, data, emit, at):
        delivery = self.delivery
        name = data["name"]
        require(delivery.stages, "Define delivery with dailies stages first.")
        if data.get("reopen"):
            require(
                any(s["name"] == name for s in delivery.stages[: delivery.index]),
                "Reopen a completed stage.",
            )
        else:
            require(
                not delivery.finished and delivery.stages[delivery.index]["name"] == name,
                "Report the next stage shown by dailies delivery.",
            )
            if data.get("resume"):
                require(delivery.waiting, "No stage wait to resume.")
            elif data.get("wait"):
                require(not delivery.waiting, "Already waiting. Use --resume first.")
            elif delivery.index == len(delivery.stages) - 1:
                require(self.counts()[0] == self.counts()[1], "Complete remaining tasks first.")
                outstanding = [lane + "/" + step for lane, step, _ in self.outstanding()]
                require(not outstanding, "Finish workflow steps: " + ", ".join(outstanding))
        decision = {}
        policy = self.profile.get("review")
        if policy and not any(data.get(k) for k in ("reopen", "wait", "resume")):
            gate = evaluate(self.profile, self.prs.values(), at)
            require(not gate.get("hold"), gate.get("hold"))
            if delivery.index >= self.profile["stages"].index(policy["stage"]):
                require(gate["passed"], "Required checks outstanding. Run dailies gate " + self.key)
                if "managed" in self.profile:
                    decision["decision"] = gate
        emit(
            name=name,
            detail=data.get("detail"),
            wait=data.get("wait"),
            resume=data.get("resume", False),
            reopen=data.get("reopen", False),
            **decision,
        )

    def _pull_request(self, data, emit):
        ref = data["ref"]
        prior = self.prs.get(pr_key(ref), {})
        head = data.get("head")
        changed = head and head != prior.get("head")
        require(
            not (changed and prior.get("head") and prior.get("status") == "merged"),
            "A merged head cannot change.",
        )
        status = data.get("status") or (
            "open" if changed and prior.get("status") != "merged" else prior.get("status", "open")
        )
        require(status in PR_STATES, "Unknown pull request status.")
        require(prior.get("status") != "merged" or status == "merged", "A merged PR cannot reopen.")
        tasks = list(dict.fromkeys(data.get("tasks", [])))
        for i in tasks:
            self.task(i)
        emit(
            ref=ref,
            head=head,
            status=status,
            tasks=tasks,
            title=data.get("title"),
            author=data.get("author"),
            detail=data.get("detail"),
        )

    def _check_sibling(self, name, parent):
        require(
            not any(
                x.name == name and x.parent == parent and x.status != "dropped" for x in self.tasks.values()
            ),
            "Duplicate task under this parent.",
        )

    def _add(self, data, emit):
        if data.get("parent") is not None:
            self.task(data["parent"])
        parent = data.get("parent") or 0

        def insert(name, test=False):
            self._check_sibling(name, parent)
            emit(id=len(self.tasks) + 1, name=name, test=test, parent=parent)

        if data.get("milestone"):
            name = data["milestone"]
            parent = next(
                (
                    x.id
                    for x in self.tasks.values()
                    if not x.parent and x.name == name and x.status != "dropped"
                ),
                0,
            )
            if not parent:
                insert(name)
                parent = len(self.tasks)
        if parent:
            p = self.task(parent)
            require(
                not p.test and p.status == "todo",
                "Only queued tasks or existing groups can have children. Pause or reopen first.",
            )
        insert(data["name"], data.get("test", False))

    def _task_change(self, kind, at, actor, user, data, emit):
        task = self.task(data["id"])
        old = task.status
        if task.children:
            pending = list(reversed(task.children)) if kind == "start" else []
            while pending:
                child = self.tasks[pending.pop()]
                if child.children:
                    pending.extend(reversed(child.children))
                elif child.status == "todo":
                    raise Error(
                        f"#{task.id} is a group. Start a task with dailies start {shlex.quote(self.key)} {child.id}"
                    )
            raise Error(
                f"Group progress is calculated from its children. Run dailies show {shlex.quote(self.key)}."
            )
        if kind == "answer":
            self._answer(task, at, user, data, emit)
            return
        if kind == "reopen":
            require(old in ("done", "dropped"), "Task is already open.")
            if old == "dropped":
                self._check_sibling(task.name, task.parent)
            state = "todo"
        else:
            require(old not in ("done", "dropped"), "Task is closed. Use reopen first.")
            if old == "active":
                require(
                    (actor == task.actor and (not task.user or task.user == user))
                    or (task.stale(at) and kind == "start"),
                    f"Task is active under {task.user or 'legacy'}/{task.actor}. Pause it before handing off.",
                )
            state = {
                "start": "active",
                "pause": "todo",
                "wait": "waiting",
                "drop": "dropped",
                "done": "done",
                "result": "done" if data.get("outcome") == "pass" else "failed",
            }[kind]
            if kind == "start":
                require(old != "active" or task.stale(at), "Already running.")
            if kind == "pause":
                require(old in ("active", "waiting"), "Start or wait before pausing.")
            if kind == "done":
                require(not task.test and old != "failed", "Use result pass or result fail for a test.")
            if kind == "result":
                require(task.test, "Use add --test to record a test task.")
                if data.get("partial"):
                    require(data.get("detail"), "Describe the partial check and what remains.")
                    outcome = data["outcome"]
                    label = {"pass": "passed", "fail": "failed"}[outcome]
                    # A note preserves clocks and waits even when replayed by older readers.
                    emit(
                        event_kind="note",
                        id=task.id,
                        # Older clients withdraw the body but retain unknown fields.
                        partial_check=True,
                        detail=f"Partial check {label} · {data['detail']}",
                    )
                    return
        extra = {}
        if kind == "wait":
            if data.get("on"):
                extra["on"] = user if data["on"] == "me" else data["on"]
            require(
                old != "waiting"
                or (task.waits[-1]["on"] or "").casefold() != extra.get("on", "").casefold()
                or task.detail != data["detail"],
                "Already waiting for this response.",
            )
        if old == "waiting":
            extra["wait_seconds"] = at - task.since
        emit(id=task.id, state=state, detail=data.get("detail", ""), outcome=data.get("outcome"), **extra)

    def _answer(self, task, at, user, data, emit):
        """End a wait that names this person, and keep what they decided.

        A shared server passes others, the emails of everyone who may answer. A wait that names none of
        them is for whoever answers first.
        """
        given = task.answer
        if not given and data.get("asked") is not None:
            # The task can have moved on since. The second person still learns who answered, and what.
            given = next(
                (
                    dict(by=e["user"], text=e["detail"])
                    for e in reversed(self.events)
                    if e.get("answer") and e.get("id") == task.id and e["at"] >= data["asked"]
                ),
                None,
            )
        if given:
            raise Error(f"{given['by']} already answered this: “{given['text']}” Nothing was saved.")
        require(task.status == "waiting", "This task is not waiting for an answer.")
        wait = task.waits[-1]
        require(wait["on"], "This wait names nobody. Use wait with --on to choose who answers.")
        on, others = wait["on"].casefold(), data.get("others")
        require(
            on == user.casefold() or (others is not None and on not in others),
            f"This question is for {wait['on']}.",
        )
        require(
            data.get("asked") in (None, wait["start"]),
            "The question changed. Read it again before you answer.",
        )
        text = data["detail"].strip()
        require(
            0 < len(text) <= 2000 and text.isprintable(),
            "Write an answer of up to 2,000 printable characters.",
        )
        # Older readers replay this as a pause that ends the wait, with the answer as its note.
        emit(
            event_kind="pause",
            id=task.id,
            state="todo",
            detail=text,
            outcome=None,
            answer=True,
            wait_seconds=at - task.since,
        )

    def _workflow(self, kind, at, actor, user, data, emit):
        lane = data["lane"]
        f = self.flows.get(lane, Flow())
        if kind == "flow":
            require(
                not f.current and not f.names and not f.attempts,
                "Use a new lane for a different workflow.",
            )
            names = data["names"]
            require(len(set(names)) == len(names), "Use distinct step names. Repeat begin for retries.")
            emit(lane=lane, names=names)
        elif kind == "begin":
            require(not f.current, f"Lane {lane} is busy. End the current step or use another --lane.")
            name = data["name"]

            for i in data.get("tasks", []):
                self.task(i)
            wrapped = data.get("wrapped", False)
            emit(
                lane=lane,
                name=name,
                tasks=data.get("tasks", []),
                wrapped=wrapped,
                idle_seconds=3 * COMMAND_HEARTBEAT if wrapped else IDLE,
            )
        else:
            a = f.current
            require(a and a["name"] == data["name"], "No matching active step.")
            require(
                (actor == a["actor"] and (not a.get("user") or a["user"] == user))
                or (kind == "end" and data.get("outcome") == "stopped" and f.stale(at)),
                "Another agent owns that step.",
            )
            if a.get("wrapped") and data.get("token") is None:
                require(
                    kind == "end" and data.get("outcome") == "stopped" and f.stale(at),
                    "Wait for the timed process to exit.",
                )
            if data.get("token") is not None:
                require(a["at"] == data["token"], "The step was replaced.")
            if kind == "pulse":
                emit(lane=lane, name=a["name"])
            else:
                emit(
                    lane=lane,
                    name=a["name"],
                    outcome=data["outcome"],
                    detail=data.get("detail", ""),
                    exit=data.get("exit"),
                )

    def session_report(self, t):
        for s in reversed(list(self.sessions.values())):
            yield {
                **s,
                "status": session_status(s, t, self.paused),
                "elapsed": (s["end"] if s["end"] is not None else t) - s["at"],
            }

    def times(self, t, lo=0, detailed=False):
        if self.delivery.finished:
            t = min(t, self.delivery.stages[-1]["end"])
        work = [i for task in self.tasks.values() for i in task.intervals(t)]
        activity = [i for f in self.flows.values() for i in f.intervals(t)]
        waiting = []
        pauses = []
        paused_at = None
        held = {}
        reviewing = {}
        reviews = []
        for e in self.events:
            if e["kind"] == "pr":
                key = pr_key(e["ref"])
                if e["status"] == "review":
                    reviewing.setdefault(key, e["at"])
                elif key in reviewing:
                    reviews.append((reviewing.pop(key), e["at"]))
            if e["kind"] == "suspend":
                paused_at = e["at"]
            elif e["kind"] == "resume":
                pauses.append((paused_at, e["at"]))
                paused_at = None
            if "state" not in e:
                continue
            i, when = e["id"], happened(e)
            if i in held:
                start = held.pop(i)
                if start is not None and when is not None and when >= start:
                    waiting.append((start, when))
            if e["state"] == "waiting":
                held[i] = when
        waiting.extend((start, t) for start in held.values() if start is not None)
        if paused_at is not None:
            pauses.append((paused_at, t))
        reviews.extend((at, t) for at in reviewing.values())
        stage_waits = list(self.delivery.waits)
        if self.delivery.waiting:
            stage_waits.append((self.delivery.waiting["at"], t))
        waiting += stage_waits + reviews
        paused = merged(pauses, lo, t)
        times = {
            "paused": paused,
            "active": merged(work + activity, lo, t),
            "workflow": merged(activity, lo, t),
            "waiting": merged(waiting + pauses, lo, t) - paused,
            "elapsed": max(0, t - max(lo, self.events[0]["at"])),
        }
        if detailed:
            # Priority: feature pause, actual work, explicit waiting, unobserved time.
            observed = merged(pauses + work + activity + waiting, lo, t)
            times.update(
                wait_only=max(0, observed - paused - times["active"]),
                untracked=max(0, times["elapsed"] - observed),
                review_wait=merged(reviews + pauses, lo, t) - paused,
                stage_wait=merged(stage_waits + pauses, lo, t) - paused,
            )
        # Every total above leaves out work whose time is not known, so each says that it does.
        if any(
            task.untimed
            or (not task.timed and task.status in ("active", "waiting"))
            or any(wait.get("untimed") for wait in task.waits)
            for task in self.tasks.values()
        ):
            times["partial"] = True
        return times


def historical(features):
    """One successful sample per issue/lane/step. Account for failed attempts."""
    samples = defaultdict(list)
    for feature in features:
        for lane, f in feature.flows.items():
            totals = defaultdict(float)
            for a in f.attempts:
                if a["outcome"] != "stopped":
                    totals[a["name"]] += a["seconds"]
            for name, seconds in totals.items():
                if f.status(name) == "ok" and seconds > 0 and f.current.get("name") != name:
                    samples[lane, name].append(seconds)
    return samples


def flow_eta(f, lane, t, samples):
    pending = [n for n in f.names if f.status(n) != "ok" or f.current.get("name") == n]
    if not f.names or not pending:
        return "Unplanned" if not f.names else "Finished", None
    if f.stale(t):
        return "Stale timer", None
    if any(f.status(n) in ("failed", "stopped") and n != f.current.get("name") for n in pending):
        return "On hold", None
    total = [0.0, 0.0, 0.0]
    for name in pending:
        b = band(samples.get((lane, name), []))
        if not b:
            return "Learning", None
        spent = sum(a["seconds"] for a in f.attempts if a["name"] == name and a["outcome"] != "stopped")
        if f.current.get("name") == name:
            spent += f.open(t)["seconds"]
        if spent >= b[-1]:
            return "Past range", None
        total = [total[i] + max(0, v - spent) for i, v in enumerate(b)]
    return "Step history", total


def task_sample(task):
    """Ignore bookkeeping clicks and idle-capped intervals."""
    if (
        task.status == "done"
        and not task.untimed
        and task.spans
        and all(y - x < IDLE for x, y in task.spans)
    ):
        seconds = merged(task.spans)
        if seconds >= 1:
            return seconds
    return None


def task_history(leaves):
    samples = [seconds for a in leaves if (seconds := task_sample(a)) is not None]
    return len(samples), band(samples)


def combine_estimates(estimates, needed, incomplete):
    complete = estimates and len(estimates) == needed and not incomplete
    return dict(
        estimated=len(estimates),
        unfinished=needed,
        serial=[sum(part) for part in zip(*estimates, strict=True)] if complete else None,
        parallel=[max(part) for part in zip(*estimates, strict=True)] if complete else None,
    )


def task_eta(feature, t):
    leaves = feature.leaves()
    todo = [a for a in leaves if a.status != "done"]
    if not leaves:
        return "No tasks", None
    if not todo:
        return "Finished", None
    return scoped_eta(todo, t, task_history(leaves))


def scoped_eta(todo, t, history):
    """Use same-issue history but charge only the requested unfinished leaves."""
    active = [a for a in todo if a.status == "active"]
    if any(a.stale(t) for a in active):
        return "Stale task", None
    if any(a.status in ("waiting", "failed") for a in todo):
        return "On hold", None
    if len(active) > 1:
        return "Parallel work", None
    count, b = history
    if not b:
        return "Learning", None
    spent = [merged(a.intervals(t)) for a in todo]
    if max(spent) >= b[-1]:
        return "Past range", None
    return f"{count} timed tasks", [sum(max(0, d - x) for x in spent) for d in b]
