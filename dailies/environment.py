"""Compare two explicit scopes without installing, importing or running assistant files."""

import hashlib
import json
import stat
import subprocess
from pathlib import Path

from . import __version__, assistants, integrations, live_tools
from .tracker import require

LIMIT = 512 * 1024
SCOPES = ("either", "user", "project")
NOTICE = "Files only. Client loading, invocation and policy approval remain unverified."


def register(sub, clean):
    parser = sub.add_parser(
        "environment", help="Compare installed assistant skills and hooks across user and project scopes"
    )
    parser.add_argument("providers", nargs="*", type=assistants.provider_id, metavar="ASSISTANT")
    parser.add_argument(
        "--path", type=clean, default=".", help="repository root to compare with your home folder"
    )
    parser.add_argument("--skill-scope", choices=SCOPES, default="either")
    parser.add_argument("--hook-scope", choices=SCOPES, default="either")
    parser.add_argument(
        "--check", action="store_true", help="exit 1 if any selected component needs review"
    )
    parser.add_argument("--json", action="store_true")


def inspect(root, relative, provider=None):
    path = root
    try:
        for part in relative.parts:
            path = path / part
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                return "unverified"
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
            return "unverified"
        with path.open("rb") as stream:
            body = stream.read(LIMIT + 1)
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unverified"
    if provider is None:
        version = assistants.skill_version(body)
    elif provider == "opencode":
        version = integrations.PLUGIN_VERSIONS.get(hashlib.sha256(body).hexdigest())
    else:
        expected = integrations.config(provider).encode()
        if body == expected:
            return "current"
        if body == integrations.config(provider, legacy=True).encode():
            return "legacy"
        if provider in ("claude", "codex"):
            merged = integrations.combined(body, expected)
            if merged == body:
                return "current"
            # Only a valid, mergeable file can be unrelated. Keep partial,
            # disabled and ambiguous registrations visible for review.
            if merged is not None:
                hooks = json.loads(body).get("hooks", {})
                if "dailies" not in json.dumps(hooks).casefold():
                    return "missing"
        return "custom"
    return "current" if version == __version__ else version or "custom"


def comparison(user, project, required):
    states = {"user": user, "project": project}
    present = [name for name, value in states.items() if value != "missing"]
    if len(present) > 1:
        result = "both scopes"
    elif not present:
        result = "missing"
    elif states[present[0]] != "current":
        result = "review"
    elif required not in ("either", present[0]):
        result = "wrong scope"
    else:
        result = "match"
    return dict(**states, required=required, result=result)


def git_location(root):
    """Classify the resolved hook directory without inspecting hook contents."""
    try:
        location = live_tools.git(root, "rev-parse", "--git-path", "hooks")
        if not location:
            return "unknown"
        directory = (root / location).resolve()
        common = live_tools.git(root, "rev-parse", "--git-common-dir")
        if common and directory == (root / common / "hooks").resolve():
            return "Git default"
        return "inside project" if directory.is_relative_to(root) else "outside project"
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        return "unknown"


def report(project, names, skill_scope, hook_scope):
    home = Path.home().resolve()
    require(
        project.is_dir() and project != home, "Choose a project directory distinct from your home folder."
    )
    require(
        all(name in assistants.PROVIDERS for name in names),
        "Unknown assistant. See dailies integrate --help.",
    )
    rows = []
    for name in dict.fromkeys(names or assistants.PROVIDERS):
        assistant = assistants.PROVIDERS[name]
        skill = comparison(inspect(home, assistant.skill), inspect(project, assistant.skill), skill_scope)
        hook = comparison(
            inspect(home, Path(integrations.USER[name]), name),
            inspect(project, Path(integrations.PROJECT[name]), name),
            hook_scope,
        )
        rows.append(dict(name=assistant.name, skill=skill, hook=hook))
    matches = all(row[k]["result"] == "match" for row in rows for k in ("skill", "hook"))
    return dict(
        version=__version__,
        assistants=rows,
        matches=matches,
        git_hooks=git_location(project),
        notice=NOTICE,
    )


def show(path, providers, skill_scope, hook_scope, check, as_json):
    data = report(Path(path).expanduser().resolve(), providers, skill_scope, hook_scope)
    if as_json:
        print(json.dumps(data))
    else:
        print(f"Dailies {__version__} · Git hooks · {data['git_hooks']}")
        print(f"{'Assistant':<16} {'File':<7} {'User':<14} {'Project':<14} {'Required':<10} Result")
        for row in data["assistants"]:
            for kind in ("skill", "hook"):
                pair = row[kind]
                print(
                    f"{row['name']:<16} {kind:<7} {pair['user']:<14} {pair['project']:<14} {pair['required']:<10} {pair['result']}"
                )
        print(NOTICE)
    return int(check and not data["matches"])
