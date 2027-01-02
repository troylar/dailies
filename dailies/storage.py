"""Atomic SQLite event writes and rebuildable feature summaries."""

import json
import sqlite3
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

from . import (
    artifacts,
    decisions,
    dependencies,
    file_limits,
    hierarchy,
    hook_scope,
    privacy,
    projects,
    roadmap,
    rollouts,
    status_updates,
    upgrade,
    vault,
    withdrawals,
    workflow,
)
from .observations import Observations
from .reports import outdated, overview
from .tracker import (
    DESCRIPTION_PREFIX,
    IDLE,
    Error,
    Feature,
    historical,
    is_description,
    is_routine,
    require,
)

SCHEMA_VERSION = 6


PREFIX = DESCRIPTION_PREFIX


def description(feature):
    """Read only dedicated revisions and explicitly marked legacy issue notes."""
    for event in reversed(feature.events):
        if is_description(event):
            text = event["detail"]
            return "" if event.get("withdrawn") or event.get("cleared") else text.removeprefix(PREFIX)
    return ""


class Store:
    def __init__(
        self,
        path,
        *,
        clock=None,
        read_only=False,
        existing=False,
        existing_timeout=0.25,
        _create_vault=False,
        _staged=False,
    ):
        self.clock = clock or time.time
        self.origin = "Python"
        self.stamp = None  # A server adds to each new event who wrote it and when the work happened.
        self.chain = None  # A server chains new history in the transaction that writes it.
        self.binding = None
        self.together = False  # True while one transaction covers several writes.
        self.workspace = None
        if vault.selected(path):
            require(
                _staged or not vault.archive(Path(path)),
                "Restore an encrypted backup to a new workspace before opening it.",
            )
            self.workspace = str(Path(path).expanduser().absolute())
            self.db = vault.connect(
                path,
                read_only=read_only,
                timeout=2 if read_only else existing_timeout if existing else 8,
                create=_create_vault,
                schema=SCHEMA_VERSION,
                suffix=".staged" if _staged else ".cipher",
            )
            if _create_vault:
                self._initialize()
            return
        require(not vault.selected(Path(path).parent), "Select the .vault directory itself.")
        if read_only or existing:
            mode = "ro" if read_only else "rw"
            uri = Path(path).expanduser().resolve().as_uri() + "?mode=" + mode
            self.db = sqlite3.connect(uri, uri=True, timeout=2 if read_only else existing_timeout)
            schema = self.db.execute("PRAGMA user_version").fetchone()[0]
            if schema != SCHEMA_VERSION:
                self.db.close()
                if 0 < schema < SCHEMA_VERSION:
                    raise upgrade.Outdated(schema)
                raise Error("Database version differs. Run dailies info and check the upgrade guide.")
            return
        if path != ":memory:":
            path = Path(path).expanduser()
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not path.exists():
                path.touch(exist_ok=True, mode=0o600)
        self.db = sqlite3.connect(path, timeout=8)
        self._initialize()

    def _initialize(self):
        schema = self.db.execute("PRAGMA user_version").fetchone()[0]
        if schema > SCHEMA_VERSION:
            self.db.close()
            raise Error(
                f"Database schema {schema} requires a newer version of Dailies. "
                f"This client supports up to {SCHEMA_VERSION}. Run dailies info."
            )
        if self.db.execute("PRAGMA journal_mode").fetchone()[0] == "delete":
            self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, feature TEXT NOT NULL, event TEXT NOT NULL)"
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS by_feature ON events(feature,seq)")

        # Keep the latest shift lookup sparse even on large activity histories.
        self.db.execute("""CREATE INDEX IF NOT EXISTS shift_events ON events(feature,seq)
                        WHERE instr(event,'"shift"')>0""")

        if schema < SCHEMA_VERSION:
            # Upgrade under the writer lock. Keep existing v3 feature projections intact.
            self._upgrade()

    def _upgrade(self):
        """Recheck the version under lock in case another opener upgraded first."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            previous = self.db.execute("PRAGMA user_version").fetchone()[0]
            require(previous <= SCHEMA_VERSION, "This database requires a newer version of Dailies.")
            if previous < 3:
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS summaries(feature TEXT PRIMARY KEY,project TEXT,revision INTEGER,body TEXT,samples TEXT)"
                )
                self.db.execute("CREATE INDEX IF NOT EXISTS changed ON summaries(revision)")
                self.db.execute("CREATE INDEX IF NOT EXISTS projects ON summaries(project,revision)")
                self.rebuild_summaries()
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS stage_defaults(project TEXT PRIMARY KEY,names TEXT)"
                )
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS hook_cursors(name TEXT PRIMARY KEY,selection TEXT NOT NULL,seq INTEGER NOT NULL)"
                )
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL)"
                )
                self.db.execute("INSERT OR IGNORE INTO metadata VALUES ('source',?)", (str(uuid.uuid4()),))
            if previous < 4:
                self.db.execute(
                    """CREATE TABLE IF NOT EXISTS milestone_plans(
                        project TEXT NOT NULL, revision INTEGER NOT NULL, base TEXT NOT NULL,
                        plan TEXT NOT NULL, created REAL NOT NULL, author TEXT NOT NULL,
                        agent TEXT NOT NULL, approved REAL, approver TEXT,
                        PRIMARY KEY(project,revision))"""
                )
            if previous < 5:
                self.db.execute(
                    """CREATE TABLE IF NOT EXISTS policy_rollouts(
                        project TEXT NOT NULL, rollout INTEGER NOT NULL, revision TEXT NOT NULL,
                        digest TEXT NOT NULL, state TEXT NOT NULL, PRIMARY KEY(project, rollout))"""
                )
            if previous < 6:
                self.db.execute(
                    f"CREATE INDEX IF NOT EXISTS by_parent ON summaries({hierarchy.PARENT}, feature)"
                )
            self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def rebuild_summaries(self):
        """Recreate the derived index from events under the caller's writer lock."""
        self.db.execute("DELETE FROM summaries")
        for key, seq in self.db.execute("SELECT feature,max(seq) FROM events GROUP BY feature"):
            self.publish(self.read(key), seq)

    def defaults(self, project, names=(), clear=False):
        stages, _ = self.stage_defaults(project, names, clear)
        return stages

    def stage_defaults(self, project, names=(), clear=False):
        """Return effective stages and the managed rollout, if any."""
        privacy.screen((project, names), "stage defaults")
        require(not (clear and names), "Use either stage names or --clear.")
        require(len(names) == len(set(names)), "Delivery stages must be distinct.")
        with self.db:
            if clear or names:
                self.db.execute("BEGIN IMMEDIATE")
            binding = rollouts.current(self.db, project)
            if binding:
                require(not (names or clear), "Managed project. Stages come from Team Policy.")
                body = binding["package"]["body"]
                return body["rules"]["stages"], body["rollout"]
            if clear:
                removed = self.db.execute("DELETE FROM stage_defaults WHERE project=?", (project,))
                if removed.rowcount:
                    projects.register(self.db, project, self.clock(), None, self.origin)
            elif names:
                projects.register(self.db, project, self.clock(), None, self.origin)
                self.db.execute(
                    "INSERT OR REPLACE INTO stage_defaults VALUES (?,?)", (project, json.dumps(names))
                )
            row = self.db.execute("SELECT names FROM stage_defaults WHERE project=?", (project,)).fetchone()
            return (json.loads(row[0]) if row else []), None

    def publish(self, f, seq):
        durations = [[a, b, v[0]] for (a, b), v in historical([f]).items()]
        body = overview(f, f.events[-1]["at"])
        body["marks_unknown_times"] = True  # Lets outdated() find summaries that predate the marks.
        # Routine reports belong in the timeline without changing the sidebar's recency.
        if edges := dependencies.current(f.events):
            body["dependencies"] = edges
            if details := dependencies.task_details(f):
                body["dependency_tasks"] = details
        if is_routine(f.events[-1]):
            body["change_seq"], body["change_at"] = self.db.execute(
                """SELECT seq,json_extract(event, '$.at') FROM events
                   WHERE feature=? AND json_extract(event, '$.kind') != 'pulse'
                   AND json_extract(event, '$.action') IS NOT 'pulse'
                   AND json_extract(event, '$.check_in') IS NOT 1 ORDER BY seq DESC LIMIT 1""",
                (f.key,),
            ).fetchone()
        recent = []
        for flow in f.flows.values():
            if flow.attempts:
                recent.append(flow.attempts[-1]["end"])
            if flow.current:
                recent.append(flow.current["last"])
        if any(e.get("native") for e in f.events):
            observed = Observations(f.events)
            body["observing"] = bool(observed.pending)
            if observed.pending:
                body["tool_expires"] = max(tool["at"] for tool in observed.pending.values()) + IDLE
            recent.extend(a["end"] or a["at"] for a in observed.attempts)
        for task in f.tasks.values():
            if task.waits:
                recent.append(task.waits[-1]["end"] if task.status != "waiting" else f.events[-1]["at"])
        body["workflow_at"] = max(recent, default=None)
        self.db.execute(
            "INSERT OR REPLACE INTO summaries VALUES (?,?,?,?,?)",
            (f.key, f.project, seq, json.dumps(body), json.dumps(durations)),
        )

    def refresh(self, cache, after=0, keys=(), projects=(), *, decode=json.loads, revisions=None):
        sql = "SELECT revision,feature,body FROM summaries WHERE revision>?"
        values = [after]
        for field, items in (("feature", keys), ("project", projects)):
            if items:
                sql += " AND " + field + " IN (" + ",".join("?" for _ in items) + ")"
                values.extend(items)
        for seq, key, body in self.db.execute(sql, values):
            if revisions is not None:
                revisions[key] = seq
            row = decode(body)
            row.pop("dependency_tasks", None)  # Private to explicit dependency queries.
            # Fill the row in place. A caller that keeps decoded rows then replays each history once.
            if outdated(row):
                row.update(overview(self.read(key), row["updated"]))
            cache[key] = row
            after = max(after, seq)
        return after

    def history(self, f):
        samples = defaultdict(list)
        for (row,) in self.db.execute(
            "SELECT samples FROM summaries WHERE project=? AND feature<>? AND samples<>'[]'",
            (f.project, f.key),
        ):
            for lane, name, seconds in json.loads(row):
                samples[lane, name].append(seconds)
        return samples

    def read(self, key):
        return Feature(
            json.loads(e)
            for (e,) in self.db.execute("SELECT event FROM events WHERE feature=? ORDER BY seq", (key,))
        )

    def identify(self, detail):
        """Attach local references to a selected issue without changing stored events."""
        source, first = self.db.execute(
            "SELECT value, (SELECT min(seq) FROM events WHERE feature=?) FROM metadata WHERE key='source'",
            (detail["key"],),
        ).fetchone()
        # The source, creation sequence and stored ID survive backup and summary rebuild.
        # Never derive the identity from user names, task titles or external refs.
        workspace = uuid.uuid5(uuid.NAMESPACE_URL, f"dailies:workspace:{source}")
        # Issues created before stored IDs keep their derived value.
        stored = projects.issue_id(self.db, first)
        issue = uuid.UUID(stored) if stored else uuid.uuid5(workspace, f"issue:{first}")
        detail["workspace_id"] = str(workspace)
        detail["issue_id"] = str(issue)
        for task in detail["tasks"]:
            task["task_id"] = str(uuid.uuid5(issue, f"task:{task['id']}"))

    @contextmanager
    def transaction(self):
        """Hold the write lock. Writes inside are saved together, or not at all if one is refused."""
        if self.together:
            yield
            return
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.together = True
            try:
                yield
            finally:
                self.together = False

    def write(self, key, action, actor, now=None, *, writer_request=None, session_actor=None, **data):
        """Save one change. session_actor is the launched assistant that makes a person's own change."""
        require(action != "record" or data.get("topic") != withdrawals.TOPIC, "Reserved withdrawal topic.")
        require(action != "record" or data.get("topic") != workflow.TOPIC, "Reserved workflow topic.")
        require(
            action != "record" or data.get("topic") != status_updates.TOPIC,
            "Reserved update topic. Use dailies post.",
        )
        privacy.screen((key, actor, self.origin), "issue identity")
        privacy.screen(
            data,
            {
                "note": "note",
                "decision": "decision",
                "answer": "answer",
                "link": "link",
                "record": "observation",
                "roadmap": "planning fields",
            }.get(action, "issue update"),
        )
        if action == "attach" and data.get("add"):
            data["add"] = artifacts.prepare(data["add"])
        with self.transaction():
            if writer_request is not None:
                require(action == "note" and writer_request.feature == key, "Invalid writer target.")
                now = self.clock()
                if receipt := writer_request.authorize(self, now, data):
                    return [receipt]
            feature = self.read(key)
            feature.origin, feature.stamp = self.origin, self.stamp
            if self.binding:
                bound_key, sid = self.binding
                require(
                    key == bound_key
                    and sid == feature.live_sessions.get((data.get("user"), session_actor or actor)),
                    "Update does not match this active assistant session.",
                )
            if (expected := data.pop("expected_events", None)) is not None:
                require(expected == len(feature.events), "Issue changed. Refresh and try again.")
            new_branch = None
            if action in ("link", "start") and (candidates := data.pop("branch_candidates", None)):
                from .live_tools import MATCH

                # Match and append under the same writer lock, including alternate URL spellings.
                owners = self.db.execute(MATCH + " LIMIT 2", (json.dumps(candidates),)).fetchall()
                if owners:
                    require(
                        owners == [(key,)], "Branch already linked to another issue. Check the assignment."
                    )
                    if action == "link":
                        return []
                elif action == "start":
                    new_branch = candidates[0]
            if action == "correct":
                require(type(expected) is int, "Supply the current issue revision.")
            t = self.clock() if now is None else now
            if feature.events:
                require(t >= feature.events[-1]["at"], "Clock moved backwards. Check the system time.")
            if action == "plan":
                data["key"] = key
            if action in ("plan", "stages"):
                project = (data.get("project") or "Personal") if action == "plan" else feature.project
                row = self.db.execute(
                    "SELECT names FROM stage_defaults WHERE project=?", (project,)
                ).fetchone()
                defaults = json.loads(row[0]) if row else []
                binding = rollouts.current(self.db, project)
                if binding:
                    require(
                        action == "plan" and not data.get("profile"),
                        "Managed project. Omit local team or stage overrides.",
                    )
                    data["profile"] = rollouts.managed(binding)
                if action == "plan" and data.get("profile"):
                    defaults = data["profile"]["stages"]
                if action == "stages" and not data.get("names"):
                    data["names"] = defaults
            if action == "stage" and not any(data.get(k) for k in ("reopen", "wait", "resume")):
                binding = rollouts.current(self.db, feature.project)
                if binding:
                    expected = rollouts.managed(binding, feature.events[0].get("profile"))
                    require(
                        feature.profile.get("digest") == expected["digest"]
                        and feature.profile.get("managed", {}).get("rollout")
                        == expected["managed"]["rollout"],
                        "Feature policy out of sync. Reconcile the project before confirming delivery.",
                    )
                    require(not binding["hold"], binding["hold"])
            if action == "parent":
                hierarchy.validate_parent(self.db, key, data["parent"])
            if action == "observe":
                user = data["user"]
                require(
                    feature.live_sessions.get((user, actor)) == data["session"]
                    and feature.project == data["project"]
                    and (
                        not feature.paused
                        or data["item"]["outcome"] != "running"
                        or data["item"]["anonymous"]
                    ),
                    "No matching active session.",
                )
                item = data["item"]
                detail = Observations(feature.events).detail(item, t, paused=feature.paused)
                if not detail:
                    return []
                changes = feature.change("record", t, actor, user, topic="dailies.tool", payload=item)
                flag = "native_gap" if item["outcome"] == "unpaired" else "native"
                changes[0].update({flag: True, "detail": detail})
                self.append(feature, changes)
                return changes
            context = data.pop("description", None) if action in ("plan", "describe") else None
            was_finished = feature.delivery.finished
            if action == "describe":
                require(feature.key and context is not None, "Choose an existing issue and a description.")
                changes = []
            elif action == "client-feedback":
                from . import client_board

                changes = client_board.record_feedback(self, feature, t, actor, **data)
                if changes[-1]["payload"].get("duplicate"):
                    return changes
            elif action == "thread":
                from . import discussions

                entry = discussions.change(self.db, feature, t, self.origin, **data)
                if entry.get("duplicate") or entry.get("private"):
                    return [dict(payload=entry)]
                changes = feature.change(
                    "record", t, actor, data["user"], topic=discussions.TOPIC, payload=entry
                )
                changes[0].update(detail="Discussion · " + entry["action"], check_in=True)
            elif action == "attach":
                require(feature.key, "Unknown issue.")
                item = artifacts.change(
                    self.db,
                    key,
                    rules=file_limits.effective(
                        self.db, feature, t, measure=bool(data.get("add") or data.get("restore"))
                    ),
                    author=data.get("user") or actor,
                    at=t,
                    origin=self.origin,
                    **data,
                )
                changes = feature.change(
                    "record", t, actor, data.get("user", ""), topic=artifacts.TOPIC, payload=item
                )
                changes[0].update(detail="Local attachment " + item["action"], check_in=True)
            elif action == "decision":
                metadata = decisions.change(self.db, key, t, actor, self.origin, **data)
                changes = feature.change(
                    "record", t, actor, data.get("user", ""), topic=decisions.TOPIC, payload=metadata
                )
                changes[0]["detail"] = "Decision " + metadata["action"]
            elif action == "shift":
                from . import shifts

                state = shifts.transition(self, feature, t, **data)
                changes = feature.change(
                    "record", t, actor, data["user"], topic=shifts.TOPIC, payload=state
                )
                changes[0].update(shift=True, detail="Shift · " + state["operation"])
            elif action == "depends":
                edges, scoped = dependencies.update(
                    self.db,
                    feature,
                    add=data.get("add"),
                    remove=data.get("remove"),
                    condition=data.get("condition"),
                    tasks=data.get("tasks"),
                    set_tasks=data.get("set_tasks"),
                    whole_issue=data.get("whole_issue", False),
                )
                changes = feature.change(
                    "record", t, actor, data.get("user", ""), topic=dependencies.TOPIC, payload=edges
                )
                changes[0].update(dependency=True, detail="Dependencies updated")
                if scoped:
                    changes[0]["dependency_tasks"] = scoped
            elif action == "workflow":
                require(type(expected) is int, "Supply the current issue revision.")
                require(
                    not rollouts.current(self.db, feature.project),
                    "Managed project. Local workflow changes are disabled.",
                )
                changes = workflow.change(self.db, feature, t, actor, **data)
            elif action == "roadmap":
                plan = roadmap.revise(feature.events, data)
                changes = feature.change(
                    "record", t, actor, data.get("user", ""), topic=roadmap.TOPIC, payload=plan
                )
                changes[0].update(planning=True, detail="Roadmap updated")
            else:
                # Stage both events in memory. A rejected start cannot persist a partial link.
                changes = []
                if new_branch:
                    changes = feature.change(
                        "link", t, actor, data.get("user", ""), refs=[new_branch], category="branch"
                    )
                changes += feature.change(action, t, actor, **data)
            if action == "result" and changes[0]["kind"] == "note":
                action = "note"
            if action == "note":
                changes[0]["nonce"] = uuid.uuid4().hex
            if action == "plan" and defaults:
                changes += feature.change("stages", t, actor, user=data.get("user", ""), names=defaults)
            if action == "plan":
                for lane, names in data.get("profile", {}).get("workflows", {}).items():
                    changes += feature.change(
                        "flow", t, actor, user=data.get("user", ""), lane=lane, names=names
                    )
            if action == "stages" and data.get("project_default"):
                self.db.execute(
                    "INSERT OR REPLACE INTO stage_defaults VALUES (?,?)",
                    (project, json.dumps(data["names"])),
                )
            if context is not None:
                require(
                    isinstance(context, str)
                    and len(context) <= 2000
                    and context.replace("\n", "").isprintable()
                    and context.count("\n") < 32
                    and (context.strip() or action == "describe" and context == ""),
                    "Use up to 2,000 printable characters and 32 lines.",
                )
                revision = feature.change(
                    "note",
                    t,
                    actor,
                    data.get("user", ""),
                    detail=PREFIX + context.strip() if context else "Issue description cleared",
                    check_in=True,
                    markdown=True,
                )
                revision[0].update(context=True, cleared=not context, nonce=uuid.uuid4().hex)
                changes += revision
            if was_finished and action == "stage" and data.get("reopen"):
                binding = rollouts.current(self.db, feature.project)
                if binding:
                    changes.append(rollouts.transition(feature, binding, t))
            seq = self.append(feature, changes)
            if action == "plan":
                projects.register_issue(self.db, seq - len(changes) + 1)
            if action == "note":
                # Resolve under the same writer lock. Another client may append
                # immediately after commit, before the CLI prints a receipt.
                uid = withdrawals.identity(withdrawals.source(self.db), seq, key, changes[0])
                if writer_request is not None:
                    return [writer_request.record(self.db, seq, uid, t)]
                return [dict(changes[0], note=uid)]
            if action == "decision" and data.get("redact"):
                withdrawals.receipt(self.db, "decision", data["redact"])
            return changes

    def append(self, feature, changes):
        """Append inside the caller's transaction and update the same projection."""
        privacy.screen(changes, "event")
        projects.register(
            self.db, feature.project, changes[-1]["at"], changes[-1].get("actor"), self.origin
        )
        self.db.executemany(
            "INSERT INTO events(feature,event) VALUES (?,?)",
            [(feature.key, json.dumps(e)) for e in changes],
        )
        seq = self.db.execute("SELECT last_insert_rowid()").fetchone()[0]
        if self.chain:
            self.chain(self.db, seq - len(changes) + 1)
        self.publish(feature, seq)
        return seq

    def latest_sequence(self) -> int:
        return self.db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]

    def event_batch(self, after: int, limit: int) -> list:
        """Materialize a bounded page before invoking outside code."""
        source = self.db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        rows = self.db.execute(
            """
            SELECT e.seq,e.feature,(
                SELECT CASE WHEN json_extract(event,'$.kind')='plan'
                            THEN json_extract(event,'$.project') END
                FROM events WHERE feature=e.feature ORDER BY seq LIMIT 1
            ),e.event
            FROM events e
            WHERE e.seq>? ORDER BY e.seq LIMIT ?
            """,
            (after, limit),
        )
        batch = []
        for seq, key, project, raw in rows:
            require(project, "Issue plan unavailable. Review the workspace history before delivery.")
            event = json.loads(raw)
            if event.get("shift"):
                event["payload"] = {"operation": event["payload"]["operation"]}
            batch.append(
                {
                    "schema": "dailies.event.v1",
                    "id": f"{source}:{seq}",
                    "seq": seq,
                    "feature": key,
                    "project": project,
                    "kind": event["kind"],
                    "at": event["at"],
                    "user": event.get("user") or None,
                    "agent": event["actor"],
                    "session": event.get("session"),
                    "origin": event.get("origin"),
                    "data": event,
                }
            )
        return batch

    def checkpoint(self, name: str, selection: str) -> int:
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO hook_cursors VALUES (?,?,0)", (name, selection))
            saved, seq = self.db.execute(
                "SELECT selection,seq FROM hook_cursors WHERE name=?", (name,)
            ).fetchone()
            require(
                saved == selection,
                "Hook filters changed. Choose a new hook name for a different subscription.",
            )
            return seq

    def acknowledge(
        self,
        name: str,
        after: int,
        seq: int,
        *,
        accepted: tuple[int, ...] = (),
        check_scan: Callable[[], None] | None = None,
    ) -> None:
        with self.db:
            update = self.db.execute(
                "UPDATE hook_cursors SET seq=? WHERE name=? AND seq=?", (seq, name, after)
            )
            require(update.rowcount == 1, "Hook checkpoint changed. Run only one worker per name.")
            # The cursor write holds the writer lock. Roll it back if a pause
            # arrived while scanning a page without an external invocation.
            if check_scan is not None:
                check_scan()
            if accepted:
                hook_scope.ensure_acceptances(self.db)
                self.db.executemany(
                    "INSERT INTO hook_acceptances(seq,name) VALUES(?,?)",
                    [(position, name) for position in accepted],
                )
