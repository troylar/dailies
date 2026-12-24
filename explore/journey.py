"""Everyday Windows use with default encodings: old release, upgrade, then every normal command."""
import json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
def text(b):
    try: return b.decode("utf-8")
    except UnicodeDecodeError: return b.decode("cp1252", "replace")

HERE = Path(__file__).resolve().parent.parent
ROOT = Path(tempfile.mkdtemp(prefix="Dailies día "))
env = {k: v for k, v in os.environ.items() if not k.startswith(("DAILIES_", "PYTHON"))}
env.update(HOME=str(ROOT), USERPROFILE=str(ROOT), APPDATA=str(ROOT / "AppData"), LOCALAPPDATA=str(ROOT / "Local"))
bad = []
exe = None

def run(*a, ok=True, cwd=ROOT, input=None, quiet=False):
    p = subprocess.run([exe, *a], env=env, cwd=cwd, capture_output=True, input=input, timeout=90)
    out, err = text(p.stdout), text(p.stderr)
    wrong = (p.returncode == 0) != ok or "Traceback" in err
    print(("BAD " if wrong else "ok  "), p.returncode, "dailies", *a)
    if wrong or not quiet:
        print("    " + "\n    ".join((out[:700] + "\n" + err[-900:]).strip().splitlines()))
    if wrong:
        bad.append(" ".join(a))
    return out

def pip(*a):
    subprocess.run([str(venv / "Scripts/python.exe"), "-m", "pip", "install", "-q", *a], check=True, env=env)

venv = ROOT / "venv"
subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
exe = str(venv / "Scripts/dailies.exe")
env["PATH"] = str(venv / "Scripts") + os.pathsep + env["PATH"]
T = "Manila 東京 ✓ café"
print("##### PyPI 0.5.0")
pip("dailies-tracker==0.5.0")
run("plan", "OLD-1", "Old issue", "--project", "Portal")
run("add", "OLD-1", "Old task")
run("start", "OLD-1", "1")
run("init", "--all")
print("##### candidate over 0.5.0")
WHEEL = str(next((HERE / "dist").glob("*.whl")))
pip(WHEEL)
run("--version"); run("info")
run("show", "OLD-1"); run("list")
run("plan", "WIN-1", T, "--project", "Portal")
for name in ("First", T, "Third"):
    run("add", "WIN-1", name)
run("start", "WIN-1", "1"); run("note", "WIN-1", T); run("done", "WIN-1", "1")
run("wait", "WIN-1", "2", "Which?", "--on", "me")
for c in ("show WIN-1", "list", "today WIN-1", "now", "timeline WIN-1", "watch WIN-1", "watch --once", "demo --once", "changelog --latest",  "info", "settings",
          "milestones show Portal", "mcp --help", "--help", "update --help", "storage",  "inbox",
          "sync status", "update --skills", "init --all", "init --all --check", "update --skills", "update"):
    run(*c.split(), quiet=False)
run("publish", "WIN-1", "-o", "out.html"); run("publish", "WIN-1", "-o", "out.md")
print("##### tool on PATH")
run("time", "WIN-1", "build", "--", "npm", "--version")
run("time", "WIN-1", "build", "--", "cmd", "/c", "echo hi")
run("time", "WIN-1", "reinstall", "--", str(venv / "Scripts/python.exe"), "-m", "pip", "install", "-q", "--force-reinstall", "--no-deps", WHEEL)
run("--version")
print("##### Lexi-style second person, git hook, integrate")
run("integrate", "claude", "--user", "--install", "--merge"); run("integrate", "claude", "--user", "--check")
note = json.loads(run("note", "WIN-1", "Oops", "--json"))["note"]; run("withdraw", "WIN-1", "--note", note)
run("project", "--help")
print("##### redirect in PowerShell and cmd")
for shell in (["powershell", "-NoProfile", "-Command", "dailies show WIN-1 | Out-File x.txt; dailies show WIN-1 > y.txt; exit $LASTEXITCODE"],
              ["cmd", "/c", "dailies show WIN-1 > z.txt"], ["cmd", "/c", "dailies show WIN-1 | findstr WIN"]):
    p = subprocess.run(shell, env=env, cwd=ROOT, capture_output=True)
    print(p.returncode, shell[0], p.stdout[-300:], p.stderr[-900:])
    if p.returncode: bad.append("redirect " + shell[0])
print("##### claude hook")
hook = json.dumps(dict(session_id="s1", tool_name="Bash", tool_use_id="t1", hook_event_name="PreToolUse", cwd=str(ROOT), tool_response={}, tool_input=dict(command="git status"))).encode()
run("observe", "claude", "before", input=hook)
for f in ROOT.rglob("*"):
    if "venv" not in f.parts and "pip" not in f.parts and f.is_file(): print("   file", f.relative_to(ROOT), f.stat().st_size)
for f in (ROOT / ".claude/settings.json",):
    if f.exists(): print(f.read_text("utf-8")[:1500])
print("##### mcp")
p = subprocess.Popen([exe, "mcp"], env=env, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
msgs = [dict(jsonrpc="2.0", id=1, method="initialize", params=dict(protocolVersion="2025-06-18", capabilities={}, clientInfo=dict(name="x", version="1"))),
        dict(jsonrpc="2.0", method="notifications/initialized"), dict(jsonrpc="2.0", id=2, method="tools/list"), ]
o, e = p.communicate("".join(json.dumps(m) + "\n" for m in msgs).encode(), timeout=30)
print(p.returncode, o[:300], len(o.splitlines()), e[-500:], b"\r\n" in o)
print("##### sync")
shared = ROOT / "OneDrive" / "Team"; shared.mkdir(parents=True)
run("sync", "--help")
run("sync", "folder", str(shared), "--as", "Riley"); run("sync", "on", "Portal"); run("sync", "run"); run("sync", "start"); time.sleep(3)
run("sync", "status"); run("sync", "stop"); print([str(f.relative_to(shared)) for f in shared.rglob("*") if f.is_file()])
print("##### output to NUL")
for c in ("dailies show WIN-1 > NUL", "dailies publish WIN-1 -o n.html > NUL"):
    p = subprocess.run(["cmd", "/c", c], env=env, cwd=ROOT, capture_output=True); print(p.returncode, c, p.stderr[-300:])
    if p.returncode: bad.append(c)
print("##### web")
for args in ([], ["--demo"], ["--edit"]):
    log = ROOT / "web.txt"
    with log.open("wb") as f:
        p = subprocess.Popen([exe, "web", "--no-open", *args], env=env, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
    url = None
    for _ in range(200):
        m = re.search(rb"http://127[.]0[.]0[.]1:\d+/", log.read_bytes())
        if m or p.poll() is not None: url = m and m.group().decode(); break
        time.sleep(.1)
    print("web", args, url, log.read_bytes()[:900])
    if url:
        for path in ("", "now", "app.js"):
            try: r = urllib.request.urlopen(url + path, timeout=20); print("  ", path, r.status, r.headers["Content-Type"], len(r.read()))
            except Exception as x: print("  ", path, x); bad.append("web " + path)
    else: bad.append("web")
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
run("web", "start", "--no-open", ok=False)
print("BAD:", *bad, sep="\n  ")
sys.exit(bool(bad))
