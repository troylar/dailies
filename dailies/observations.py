"""Local native tool observations. Never store tool input, output or vendor identifiers."""

import hashlib
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from .tracker import IDLE, require

LIMIT = 1024 * 1024
TOOLS = {
    "Shell": {
        "bash",
        "shell",
        "shell_command",
        "exec_command",
        "execute_bash",
        "powershell",
        "executecommand",
    },
    "Edit": {
        "edit",
        "write",
        "apply_patch",
        "applypatch",
        "create",
        "fs_write",
        "str_replace_editor",
        "writefile",
    },
    "Delegate": {"agent", "task", "subagent", "use_subagent"},
}
PREFIX = r"^(?:\S+/)?(?:uv run |poetry run )?(?:\S+/)?(?:python[0-9.]* -m )?"


def classify(command):
    """Recognize direct invocations only. Do not interpret scripts or expand shell syntax."""
    line = " ".join(command[:4096].split())
    if re.match(PREFIX + r"dailies(?:\s|$)", line):
        return None
    if re.match(
        PREFIX + r"(?:pytest|unittest|go test|cargo test|(?:npm|pnpm|yarn|make) test)(?:\s|$)", line
    ):
        return "Tests"
    if re.match(PREFIX + r"(?:build|uv build|cargo build|go build|npm run build|make build)(?:\s|$)", line):
        return "Build"
    if re.match(r"^gh pr (?:create|merge|close|reopen|ready)(?:\s|$)", line):
        return "Pull request"
    return "Shell"


def digest(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:32]


def native_session(data):
    return data.get("session_id") or data.get("sessionId")


def native_call(data):
    return data.get("tool_use_id") or data.get("toolUseId") or data.get("toolCallId")


def copilot_shell_failed(result):
    """Only a terminal Copilot shell trailer can supply this advisory failure hint."""
    text = result.get("textResultForLlm")
    if result.get("resultType") != "success" or not isinstance(text, str):
        return False
    # Search the original string so the start of a suffix cannot mimic a line break.
    start = max(0, len(text) - 96)
    marker = re.compile(
        r"(?:\A|\n)<shellId: [0-9]{1,20} completed with exit code ([1-9][0-9]{0,2})>\Z"
    ).search(text, start)
    return bool(marker and int(marker[1]) <= 255)


def normalize(session, phase, data, *, provider):
    tool = data.get("tool_name") or data.get("toolName")
    group = next((k for k, names in TOOLS.items() if str(tool).lower() in names), None)
    if not group:
        return None
    args = data.get("tool_input") or data.get("toolArgs") or {}
    if isinstance(args, str):
        args = json.loads(args)
    name = group
    if group == "Shell":
        command = args.get("command", "")
        if provider == "codex" and tool == "exec_command" and "command" not in args:
            command = args.get("cmd", "")
        name = classify(command)
        if not name:
            return None
    call = native_call(data)
    source = native_session(data)
    key = digest(session, source, call or group)
    result = data.get("toolResult") or data.get("tool_response") or data.get("tool_result")
    result = result if isinstance(result, dict) else {}
    code = data.get("exit_code", result.get("exit_code", result.get("exitCode")))
    if provider == "copilot":
        codes = (
            data.get("exit_code"),
            data.get("exitCode"),
            result.get("exit_code"),
            result.get("exitCode"),
        )
        code = next((value for value in codes if type(value) is int), None)
    failed = (
        phase == "failure"
        or result.get("resultType") in ("failure", "denied", "error")
        or result.get("is_error") is True
        or (type(code) is int and code != 0)
        or (
            provider == "copilot"
            and phase == "after"
            and tool == "bash"
            and result is data.get("toolResult")
            and code is None
            and copilot_shell_failed(result)
        )
    )
    outcome = "running" if phase == "before" else "failed" if failed else "finished"
    stamp = data.get("timestamp")
    token = digest(key, outcome, None if call else stamp) if call or stamp else None
    return dict(key=key, token=token, name=name, outcome=outcome, anonymous=not call)


class Observations:
    """Replay directly from local records. Keep this history out of workflow forecasts and gates."""

    def __init__(self, events):
        self.attempts = []
        self.pending = {}
        self.anonymous = set()
        self.unpaired = {}
        self.seen = set()
        for e in events:
            if e.get("native_gap"):
                item = e["payload"]
                self.seen.add(item["token"])
                self.unpaired[item["key"]] = item["remaining"]
            elif e.get("native"):
                self.apply(e)
            elif self.pending and (
                e["kind"] == "suspend"
                or (e["kind"] == "session" and e["action"] in ("stop", "handoff", "end"))
            ):
                for key, row in list(self.pending.items()):
                    if e["kind"] == "suspend" or row["session"] == e["session"]:
                        if e["kind"] == "suspend" and key in self.anonymous:
                            self.unpaired[key] = 1
                        self.close(key, e["at"], "stopped")

    def close(self, key, at, outcome):
        row = self.pending.pop(key)
        row.update(end=at, outcome=outcome)

    def apply(self, e):
        item = e["payload"]
        self.seen.add(item["token"])
        key = item["key"]
        if item["outcome"] == "running":
            row = dict(
                session=e["session"],
                actor=e["actor"],
                origin=e.get("origin"),
                user=e["user"],
                name=item["name"],
                at=e["at"],
                end=None,
                outcome="running",
            )
            self.attempts.append(row)
            self.pending[key] = row
            if item.get("anonymous"):
                self.anonymous.add(key)
        else:
            self.close(key, e["at"], item["outcome"])
            if item["outcome"] == "stopped":
                self.unpaired[key] = 2

    def detail(self, item, at, *, paused):
        if item["token"] and item["token"] in self.seen:
            return None
        # Without a call ID, any outstanding completion could belong to an older
        # invocation. Drain the entire group before starting another timer.
        count = self.unpaired.get(item["key"], 0)
        # An anonymous call begun while paused can still finish after resume.
        if count or (paused and item["outcome"] == "running"):
            item["remaining"] = count + (1 if item["outcome"] == "running" else -1)
            item["outcome"] = "unpaired"
            return "Unpaired tool callback · timing unavailable"
        active = self.pending.get(item["key"])
        if item["outcome"] == "running":
            if active:
                # No provider call ID. Overlapping calls cannot be timed safely.
                item["outcome"] = "stopped"
                return active["name"] + " · overlapping or repeated start, timing unavailable"
            return item["name"] + " · started"
        if not active:
            return None
        item["name"] = active["name"]
        return f"{item['name']} · {item['outcome']} · {at - active['at']:.2f}s"

    def rows(self, now):
        rows = []
        for row in self.attempts:
            end = row["end"]
            seconds = None if row["outcome"] == "stopped" else (end if end is not None else now) - row["at"]
            state = row["outcome"]
            if end is None and seconds > IDLE:
                state = "stale"
                seconds = None
            rows.append(dict(row, seconds=seconds, outcome=state))
        return rows


def receive(provider, phase):
    from . import vault

    try:
        env = os.environ
        session = env.get("DAILIES_SESSION", "")
        if session and not session.startswith(provider + "-"):
            return 0
        raw = sys.stdin.buffer.read(LIMIT + 1)
        require(len(raw) <= LIMIT, "Oversize callback")
        payload = json.loads(raw)
        if not session and not native_session(payload):
            return 0
        item = normalize(session or provider, phase, payload, provider=provider)
        if not item:
            return 0
        from . import live_tools
        from .providers import PROVIDERS
        from .storage import Store

        if session:
            path = env["DAILIES_DB"]
            require(Path(path).is_absolute(), "Missing launcher path")
        else:
            path = Path(env.get("DAILIES_DB") or "~/.local/share/dailies/dailies.db").expanduser()
            if not path.is_absolute() or not (vault.selected(path) or path.is_file()):
                return 0
        # Wait inside SQLite for short competing writes. Never replay the callback.
        store = Store(path, existing=True, existing_timeout=1.0)
        store.origin = PROVIDERS[provider].name + " · hook"
        with closing(store.db):
            if session:
                store.write(
                    env["DAILIES_FEATURE"],
                    "observe",
                    env["DAILIES_AGENT"],
                    user=env["DAILIES_USER"],
                    session=session,
                    project=env["DAILIES_PROJECT"],
                    item=item,
                )
            else:
                args = payload.get("tool_input") or payload.get("toolArgs") or {}
                args = json.loads(args) if isinstance(args, str) else args
                directory = args.get("workdir") or args.get("cwd") or payload.get("cwd")
                if directory == ".":
                    directory = os.getcwd()
                finished = live_tools.record(
                    store.db,
                    item,
                    directory,
                    digest(provider, native_session(payload)),
                    PROVIDERS[provider].name,
                    store.clock(),
                )
                if finished:
                    live_tools.schedule_pr(path, finished)
    except (
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        RecursionError,
        sqlite3.Error,
        vault.driver().Error,
        OSError,
    ) as error:
        if isinstance(error, (sqlite3.OperationalError, vault.driver().OperationalError)) and (
            getattr(error, "sqlite_errorcode", 0) & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
            or str(error) in ("database is locked", "database table is locked")
        ):
            print("Dailies database is busy. Check activity for a missing update.", file=sys.stderr)
        else:
            print("Dailies skipped a callback. Check session context and dailies info.", file=sys.stderr)
    return 0
