"""Exercise the installed launcher and reporting workflow without a model or network."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from dailies.assistants import PROVIDERS

# Local processes stand in for the interactive tools. No user configuration is loaded.
REPORTER = """#!/bin/sh
set -eu
test "$DAILIES_FEATURE" = APP-42
test "$DAILIES_PROJECT" = Portal
test "$DAILIES_USER" = Riley
test -n "$DAILIES_SESSION"
test -n "$DAILIES_AGENT"
test -s "$EXPECTED_SKILL"
$OBSERVE
dailies show APP-42 --json
dailies add APP-42 'Draft invitation'
dailies start APP-42 1
dailies note APP-42 'Check the invitation link' --task 1
dailies pause APP-42 1
dailies add APP-42 'Verify whitespace' --test
dailies start APP-42 2
dailies time APP-42 unit-tests --task 2 -- python -c "assert ' Jo '.strip() == 'Jo'"
dailies show APP-42 --json | python -c 'import json,sys; assert json.load(sys.stdin)["done"] == 0'
dailies result APP-42 2 pass 'Whitespace verified'
"""


CANDIDATE = Path(__file__).resolve().parents[1] / "opencode.ts"


def opencode_probe(folder):
    """Run the installed plugin and the checkout's plugin source with stand-ins for both OpenCode APIs.

    A feature edits the source and the bundle follows at the next checkpoint, so exercise both.
    """
    package = folder / "node_modules/@opencode/plugin"
    package.mkdir(parents=True)
    (package / "package.json").write_text('{"type":"module","exports":"./index.js"}')
    (package / "index.js").write_text("export const Plugin = { define: spec => spec }")
    plugin = folder / ".opencode/plugins/dailies/index.ts"
    (folder / "installed.mjs").write_bytes(plugin.read_bytes())
    (folder / "candidate.mjs").write_bytes(CANDIDATE.read_bytes())
    (folder / "probe.mjs").write_text(
        """
const name = process.argv[2]
const {default: plugin} = await import(`./${name}.mjs`)
const hooks = {}
await plugin.setup({tool: {hook: (hook, fn) => { hooks[hook] = fn }}})
const event = {tool: "bash", sessionID: "test", callID: `${name}-one`, input: {command: "pytest"}}
await hooks["execute.before"](event)
await hooks["execute.after"]({...event, status: "success"})
const old = await plugin.server()
const next = {...event, callID: `${name}-two`, args: {command: "go build"}}
await old["tool.execute.before"](next, {args: next.args})
await old["tool.execute.after"](next, {metadata: {exit: 1}})
"""
    )
    return "node probe.mjs installed\nnode probe.mjs candidate"


def check_launcher(name, provider, folder):
    folder.mkdir()
    executable = folder / provider.command[0]
    env = {
        "PATH": str(folder) + os.pathsep + os.environ["PATH"],
        "HOME": str(folder),
        "DAILIES_DB": str(folder / "tracker.db"),
        "DAILIES_USER": "Riley",
        "EXPECTED_SKILL": str(folder / provider.skill),
    }

    def run(*args):
        result = subprocess.run(
            ["dailies", *args], env=env, cwd=folder, text=True, capture_output=True, timeout=30
        )
        if result.returncode != 0:
            raise RuntimeError(f"{name} {args} failed\n{result.stdout}\n{result.stderr}")
        return result.stdout

    run("integrate", name, "--install")
    run("integrate", name, "--check")
    # Exercise the actual POSIX command lines inside an active launch. OpenCode uses a JS plugin.
    if name == "opencode":
        observe = opencode_probe(folder)
    else:
        hooks = json.loads(run("integrate", name, "--print"))["hooks"]
        if name == "kiro":
            commands = [h["action"]["command"] for h in hooks]
        elif name == "copilot":
            commands = [hooks[k][0]["bash"] for k in ("preToolUse", "postToolUse")]
        else:
            commands = [hooks[k][0]["hooks"][0]["command"] for k in ("PreToolUse", "PostToolUse")]
        body = (
            dict(toolName="bash", toolArgs=dict(command="pytest"), sessionId="test")
            if name == "copilot"
            else dict(
                tool_name="execute_bash" if name == "kiro" else "Bash",
                tool_input=dict(command="pytest"),
                session_id="test",
            )
        )
        if name == "codex":
            body.update(tool_name="exec_command", tool_input=dict(cmd="pytest"))
        observe = "\n".join(f"echo '{json.dumps(body)}' | {cmd}" for cmd in commands)
    executable.write_text(REPORTER.replace("$OBSERVE", observe), encoding="utf-8")
    executable.chmod(0o700)
    run("init", name)
    check = json.loads(run("init", name, "--check", "--json"))["assistants"][0]
    assert check["status"] == "ready" and Path(check["executable"]).samefile(executable)
    assert json.loads(run("info", "--json"))["schema"] is None
    run("plan", "APP-42", "Invite a user", "--project", "Portal")
    run("run", "APP-42", name)
    report = json.loads(run("activity", "APP-42", "--json"))
    assert (report["done"], report["total"]) == (1, 2)
    assert not report["working"] and not report["delivery"]["finished"]
    expected = [("Tests", "finished")]
    if name == "opencode":
        expected = [("Tests", "finished"), ("Build", "failed")] * 2
    assert [(tool["name"], tool["outcome"]) for tool in report["observations"]] == expected
    step = report["flows"][0]["steps"][0]
    assert step["name"] == "unit-tests" and step["status"] == "ok" and step["seconds"] >= 0
    events = [json.loads(line) for line in run("events", "--feature", "APP-42").splitlines()]
    sessions = [event["data"]["action"] for event in events if event["kind"] == "session"]
    assert sessions == ["start", "end"]
    assert all(e["user"] == "Riley" and e["agent"] == provider.name for e in events[1:])
    assert not any(e["kind"] in ("stage", "review") for e in events)
    print(f"Passed installed {name} launcher with local stand-in")


def check_assistants():
    with tempfile.TemporaryDirectory() as root:
        for name, provider in PROVIDERS.items():
            check_launcher(name, provider, Path(root) / name)


if __name__ == "__main__":
    check_assistants()
