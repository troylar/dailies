"""Keep version, release notes and generated files out of feature pull requests.

A feature pull request adds one fragment under changes/. A checkpoint turns every pending fragment
into the next version, release notes, digests and generated references in one commit.

Exit codes: 0 pass, 1 rule violation, 2 usage or git error. Messages go to stderr.
"""

import argparse
import ast
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unicodedata
import warnings
import zlib
from datetime import date as calendar_date
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from tools.issues import QUALIFIED, REFERENCES

LINE = 108
FRAGMENT = re.compile(r"[1-9][0-9]*(?:-[a-z0-9]+)*\.toml")
MAINTAINED = {"README.md", "TEMPLATE.toml"}
NUMBER = r"(0|[1-9][0-9]*)"
VERSION = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:\.dev{NUMBER})?")
FILE_KEYS = {"title", "change", "internal", "issues", "reason"}
CHANGE_KEYS = {"label", "issue", "text", "command", "link", "fixes"}
_MARKUP = re.compile(r"\]\(|\]\[|<[A-Za-z/!]|^[ \t>*+\-\d.)]*\[[^\]]+\]:", re.M)


class _Markup:
    """Search text as the handbook renderer sees it: CRLF and bare CR are line breaks."""

    @staticmethod
    def search(text: str) -> re.Match[str] | None:
        return _MARKUP.search(text.replace("\r\n", "\n").replace("\r", "\n"))


MARKUP = _Markup()
LINE_BREAK = re.compile(r"[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")
FENCE = re.compile(r"^\s*(?:`{3,}|~{3,})")


def structure(key, value):
    """Return a problem when plain text could change the structure of the release notes, else None."""
    if LINE_BREAK.search(value):
        return f"{key} is one line. Remove the line break so the note renders as one paragraph"
    if key == "command" and "`" in value:
        return "command is plain text without backticks. The note puts it in one code span"
    if FENCE.match(value):
        return f"{key} cannot start with a code fence"
    return None


REFERENCE_OUTPUTS = (
    "CHANGELOG.md",
    "docs/changelog.md",
    "dailies/static/releases.json",
    "docs/commands.md",
    "docs/features.md",
)
GENERATED_PAGES = ("commands.md", "changelog.md")
UNVERIFIED = ("tools/screens.json",)
HEAD = ("version", "date", "title")


class Violation(Exception):
    """A rule is broken. The command exits with 1."""


class Usage(Exception):
    """The command could not run. It exits with 2."""


def _sub(text, pattern, replacement, label):
    updated, count = re.subn(pattern, lambda _match: replacement, text, count=1, flags=re.M)
    if count != 1:
        raise Violation(f"{label}: expected exactly one match for the pattern {pattern!r}")
    return updated


def _cut(*patterns):
    def split(text):
        reserved = []
        for pattern in patterns:
            reserved.extend(re.findall(pattern, text, re.M | re.S))
            text = re.sub(pattern, "", text, flags=re.M | re.S)
        return "".join(reserved), text

    return split


PROJECT_VERSION = re.compile(r'^version = "([^"\n]*)"(?:\n|\Z)', re.M)


def project_version(text):
    """The line of pyproject.toml that sets [project].version, as a match, or None.

    A version setting in another table is not it. Only the one-line form the checkpoint writes counts.
    """
    try:
        version = tomllib.loads(text)["project"]["version"]
        for match in PROJECT_VERSION.finditer(text):
            rest = tomllib.loads(text[: match.start()] + text[match.end() :])
            if match.group(1) == version and "version" not in rest["project"]:
                return match
    except (KeyError, TypeError, tomllib.TOMLDecodeError):
        pass
    return None


def _pyproject(text):
    match = project_version(text)
    if match is None:
        return "", text
    return match.group(), text[: match.start()] + text[match.end() :]


def bump(text, requested=None):
    """The next version and pyproject.toml with only its [project].version changed."""
    line = project_version(text)
    new = line and next_version(line.group(1), requested)
    updated = new and text[: line.start(1)] + new + text[line.end(1) :]
    checked = updated and project_version(updated)
    if not checked or checked.group(1) != new:
        raise Violation('pyproject.toml: set [project].version on one line, version = "X.Y.Z"')
    return new, updated


DIGEST = r"^    \"[0-9a-f]{64}\": \"[^\"\n]*\",\n"
PARTS = {
    "pyproject.toml": _pyproject,
    "dailies/__init__.py": _cut(r"^__version__ = \"[^\"\n]*\"\n"),
    "SKILL.md": _cut(r"^  version: \"[^\"\n]*\"\n", r"^# Track work with Dailies · [^\n]*\n"),
    "dailies/assistants.py": _cut(DIGEST),
    "dailies/integrations.py": _cut(DIGEST),
    "dailies/changelog.py": _cut(r"^RELEASES = \[\n.*?^\]\n"),
    "tools/updates.py": _cut(r"^    links = \{\n.*?^    \}\n"),
    "docs/features.md": _cut(r"^\*\*Guide build · [^*\n]+\*\*"),
}
WHOLE = {
    "CHANGELOG.md",
    "docs/changelog.md",
    "docs/commands.md",
    "dailies/static/releases.json",
    "dailies/SKILL.md",
    "dailies/opencode.ts",
    "tools/screens.json",
}


def whole(path, captures=frozenset()):
    """True for a file only a checkpoint may touch at all: its presence, bytes and mode.

    Only PNGs named in the screenshot inventory (`captures`) are generated. Other images are ordinary assets.
    """
    if path in WHOLE:
        return True
    name = path[len("docs/images/") : -len(".png")]
    return (
        path.startswith("docs/images/") and path.endswith(".png") and "/" not in name and name in captures
    )


def split(path, data, captures=frozenset()):
    """Return the part of a file that only a checkpoint may change and the part that anyone may."""
    if whole(path, captures):
        return data, b""
    if path in PARTS:
        reserved, rest = PARTS[path](data.decode("utf-8"))
        return reserved.encode("utf-8"), rest.encode("utf-8")
    return b"", data


def version_key(version):
    match = VERSION.fullmatch(version)
    if not match:
        raise Violation(f"{version!r} is not X.Y.Z or X.Y.Z.devN")
    *release, preview = match.groups()
    return tuple(map(int, release)), preview is None, int(preview or 0)


def check_date(value):
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError(value)
        calendar_date.fromisoformat(value)
    except ValueError:
        raise Violation(f"{value!r} is not a calendar date. Use YYYY-MM-DD") from None


def next_version(current, requested=None):
    key = version_key(current)
    if requested:
        if version_key(requested) <= key:
            raise Violation(f"Version {requested} does not sort after {current}")
        return requested
    if key[1]:
        raise Violation(f"{current} is a stable release. Choose the next version with --version")
    return re.sub(r"\d+$", str(key[2] + 1), current)


def parse(name, raw):
    """Return a fragment dict and a list of problems. raw is the file's bytes."""
    problems = []

    def bad(message):
        problems.append(f"changes/{name}: {message}")

    if not FRAGMENT.fullmatch(name):
        bad("name the file <issue>.toml or <issue>-<slug>.toml with a lowercase slug")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        bad(f"not valid UTF-8. Byte {exc.start} is {raw[exc.start]:#04x}")
        return None, problems
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        bad(f"not valid TOML. {exc}")
        return None, problems
    for key in sorted(set(data) - FILE_KEYS):
        bad(f"unknown key {key!r}")
    issues = set()
    if data.get("internal") is not None:
        found = data.get("issues")
        if data["internal"] is not True:
            bad("internal must be true")
        if not isinstance(data.get("reason"), str) or not data["reason"].strip():
            bad("an internal fragment needs a reason")
        if not _numbers(found):
            bad("an internal fragment needs issues = [numbers]")
        else:
            issues.update(found)
        for key in ("title", "change"):
            if key in data:
                bad(f"an internal fragment cannot have {key!r}")
        changes = []
    else:
        for key in ("issues", "reason"):
            if key in data:
                bad(f"{key!r} belongs only in an internal fragment")
        if not isinstance(data.get("title"), str) or not data["title"].strip():
            bad("add a title")
        elif MARKUP.search(data["title"]):
            bad("title is plain text. Put the one link in link, not Markdown links or HTML in the title")
        elif problem := structure("title", data["title"]):
            bad(problem)
        changes = data.get("change")
        if not isinstance(changes, list) or not changes or not all(isinstance(c, dict) for c in changes):
            bad("add at least one [[change]]")
            changes = []
        for index, change in enumerate(changes, 1):
            problems.extend(_change(name, index, change, issues))
    match = re.match(r"[0-9]+", name)
    if match and issues and int(match.group()) not in issues:
        bad(f"the file number {match.group()} must be one of the fragment's issues")
    labels = [c["label"] for c in changes if isinstance(c.get("label"), str)]
    for label in sorted({x for x in labels if labels.count(x) > 1}):
        bad(f"label {label!r} appears more than once")
    covers = set(issues)
    for change in changes:
        if _numbers(change.get("fixes")):
            covers.update(change["fixes"])
    fragment = {"name": name, "data": data, "issues": issues, "covers": covers, "changes": changes}
    return {**fragment, "raw": raw}, problems


def _numbers(value):
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in value)
    )


def _change(name, index, change, issues):
    problems = []
    where = f"changes/{name}: change {index}: "
    for key in sorted(set(change) - CHANGE_KEYS):
        problems.append(where + f"unknown key {key!r}")
    for key in ("label", "text", "command"):
        if not isinstance(change.get(key), str) or not change[key].strip():
            problems.append(where + f"add {key}")
        elif MARKUP.search(change[key]):
            problems.append(
                where
                + f"{key} is plain text. Put the one link in link, not Markdown links or HTML in the text"
            )
        elif problem := structure(key, change[key]):
            problems.append(where + problem)
    issue = change.get("issue")
    if isinstance(issue, int) and not isinstance(issue, bool) and issue > 0:
        issues.add(issue)
    else:
        problems.append(where + "add issue = <positive number>")
    if not valid_link(change.get("link")):
        problems.append(where + 'link must be ["action text", "page.md#anchor"]')
    elif MARKUP.search(change["link"][0]) or re.search(r"[\[\]\\]", change["link"][0]):
        problems.append(
            where + "link action text is plain text, without Markdown links, HTML, brackets or backslashes"
        )
    elif problem := structure("link action text", change["link"][0]):
        problems.append(where + problem)
    if "fixes" in change and not _numbers(change["fixes"]):
        problems.append(where + "fixes must be a list of issue numbers")
    return problems


def valid_link(link):
    return (
        isinstance(link, list)
        and len(link) == 2
        and all(isinstance(part, str) and part.strip() for part in link)
        and re.fullmatch(r"[\w./-]+(?:#[\w-]+)?", link[1]) is not None
    )


def fragments(source):
    """Parse every fragment in a mapping of file name to bytes. Return fragments and problems."""
    found, problems = [], []
    for name in sorted(source, key=lambda n: (int(re.match(r"\d*", n).group() or 0), n)):
        fragment, errors = parse(name, source[name])
        problems.extend(errors)
        if fragment:
            found.append(fragment)
    labels = {}
    for fragment in found:
        for change in fragment["changes"]:
            if isinstance(change.get("label"), str):
                labels.setdefault(change["label"], []).append(fragment["name"])
    for label, names in sorted(labels.items()):
        if len(names) > 1:
            problems.append(f"label {label!r} is used by {', '.join(names)}. Use one label per change")
    return found, problems


def read_fragments(root):
    folder = Path(root) / "changes"
    names = [p.name for p in folder.glob("*.toml") if p.name != "TEMPLATE.toml"] if folder.is_dir() else []
    return fragments({n: (folder / n).read_bytes() for n in names})


def pending_count(root="."):
    folder = Path(root) / "changes"
    return len([p for p in folder.glob("*.toml") if p.name != "TEMPLATE.toml"]) if folder.is_dir() else 0


def pending_notice(root="."):
    count = pending_count(root)
    if count:
        plural = "" if count == 1 else "s"
        print(
            f"{count} pending fragment{plural}; generated files are checked at the next checkpoint",
            file=sys.stderr,
        )
    return count


def quote(text):
    """A Python string literal in the quotes ruff format chooses: double unless the text has more."""
    body = json.dumps(text, ensure_ascii=False)[1:-1]
    if text.count('"') <= text.count("'"):
        return f'"{body}"'
    return "'" + body.replace('\\"', '"').replace("'", "\\'") + "'"


def width(line):
    """Columns as ruff format counts them: wide and full-width characters take two."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line)


def bundle(version, source):
    """The packaged OpenCode plugin: the editable root opencode.ts under its version line."""
    return f"// Dailies plugin {version}\n{source}"


def _mapping(name, pairs, indent):
    inline = f"{indent}{name}={{" + ", ".join(f"{quote(k)}: {v}" for k, v in pairs) + "},"
    if width(inline) <= LINE:
        return inline + "\n"
    inner = "".join(_pair(f"{indent}    ", k, v) for k, v in pairs)
    return f"{indent}{name}={{\n{inner}{indent}}},\n"


def _pair(indent, key, value):
    one = f"{indent}{quote(key)}: {value},"
    if not isinstance(value, list) or width(one) <= LINE:
        return one + "\n"
    items = "".join(f"{indent}    {item},\n" for item in value)
    return f"{indent}{quote(key)}: [\n{items}{indent}],\n"


def entry_text(version, date, status, title, changes):
    """Format one RELEASES entry the way ruff format leaves it."""
    issues = [(c["label"], c["issue"]) for c in changes]
    fixes = [(c["label"], list(c["fixes"])) for c in changes if c.get("fixes")]
    lines = [
        "    dict(\n",
        f"        version={quote(version)},\n",
        f"        date={quote(date)},\n",
        f"        status={quote(status)},\n",
        f"        title={quote(title)},\n",
        _mapping("issues", issues, "        "),
    ]
    if fixes:
        lines.append(_mapping("fixes", fixes, "        "))
    if not changes:
        return "".join([*lines, "        changes=[],\n", "    ),\n"])
    lines.append("        changes=[\n")
    for change in changes:
        lines.append("            (\n")
        lines.extend(f"                {quote(change[k])},\n" for k in ("label", "text", "command"))
        lines.append("            ),\n")
    lines.extend(["        ],\n", "    ),\n"])
    return "".join(lines)


def link_text(label, action, target):
    one = f"        {quote(label)}: ({quote(action)}, {quote(target)}),\n"
    if width(one) - 1 <= LINE:
        return one
    return f"        {quote(label)}: (\n            {quote(action)},\n            {quote(target)},\n        ),\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(root, *args, check=True):
    try:
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, check=False)
    except OSError as exc:
        raise Usage(f"git is not available. {exc}") from exc
    if check and done.returncode:
        raise Usage(f"git {' '.join(args)} failed. {done.stderr.decode('utf-8', 'replace').strip()}")
    return done


def missing_issues(root, known, rev="HEAD"):
    """Issues cited by work the last checkpoint did not release, or since fragments began, without a fragment.

    The boundary is the commit that brought the current version onto rev's branch, found on its
    first-parent history. For a merged checkpoint that is the merge commit, which repeats the
    released references, so it and the checkpoint branch are left out. Work merged to the branch
    while the checkpoint was open is not in that release and is still counted.
    """
    start, parents = version_bump(root, rev)
    # Work that landed before fragments existed has none to cite. Count only what came after the
    # commit that brought them onto rev's branch: a merge or squash, not the side branch's own commit.
    added = git(
        root,
        "log",
        "--first-parent",
        "--diff-merges=first-parent",
        "--no-patch",
        "--diff-filter=A",
        "--format=%H",
        rev,
        "--",
        "changes/README.md",
    ).stdout.split()
    first = added[-1].decode() if added else ""
    windows = [[rev]]
    if first and (
        not start or git(root, "merge-base", "--is-ancestor", start, first, check=False).returncode == 0
    ):
        windows = [[f"{first}..{rev}"]]
    elif start:
        windows = [[f"{start}..{rev}"]]
        if len(parents) > 1:
            windows.append([parents[0], "--not", *parents[1:]])
    found = set().union(*(cited(root, *window) for window in windows))
    return sorted(found - known)


def version_bump(root, rev):
    """The last commit on rev's first-parent history that changed [project].version, and its parents.

    A version line under another table, such as a tool's settings, does not count.
    """
    log = git(
        root,
        "log",
        "--first-parent",
        "--format=%H %P",
        "-Gversion[[:space:]]*=",
        rev,
        "--",
        "pyproject.toml",
    ).stdout.decode()
    for line in log.splitlines():
        commit, *parents = line.split()
        if package_version(root, commit) != (package_version(root, parents[0]) if parents else None):
            return commit, parents
    return "", []


def package_version(root, rev):
    """[project].version in pyproject.toml at a revision, or None when it cannot be read."""
    try:
        return tomllib.loads(blob(root, rev, "pyproject.toml").decode("utf-8"))["project"]["version"]
    except (AttributeError, KeyError, TypeError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None


def cited(root, *revisions):
    """Issue numbers that commit messages in a git log range reference, by the commit policy's rule."""
    log = git(root, "log", "--format=%B%x00", *revisions).stdout.decode("utf-8", "replace")
    numbers = set()
    for message in log.split("\0"):
        for group in REFERENCES.findall(message):
            numbers.update(int(n) for n in re.findall(r"#([0-9]+)", group))
        numbers.update(int(n) for n in QUALIFIED.findall(message))
    return numbers


def assigned(text, name):
    """The expression first assigned to name in Python source, or None."""
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return node.value
    return None


def existing_links(updates):
    """The link table in tools/updates.py by value, so quoting and line wrapping do not matter."""
    try:
        links = ast.literal_eval(assigned(updates, "links"))
    except (SyntaxError, ValueError):
        return {}
    return links if isinstance(links, dict) else {}


MKDOCS_BUILTINS = ("toc", "tables", "fenced_code")


def settings(read):
    """The Markdown extensions and options MkDocs renders the handbook with, from mkdocs.yml.

    MkDocs always loads its built-in extensions first and then the configured ones, as here.
    """
    import yaml

    config = yaml.safe_load(read("mkdocs.yml") or b"") or {}
    names, options = list(MKDOCS_BUILTINS), {}
    for item in config.get("markdown_extensions") or []:
        name, value = next(iter(item.items())) if isinstance(item, dict) else (item, None)
        names += [] if name in names else [name]
        options[name] = value or {}
    return names, options


def anchors(text, extensions):
    """Every element id on a handbook page as the handbook renderer produces it."""
    import markdown

    found = set()

    class Ids(HTMLParser):
        def handle_starttag(self, tag, attrs):
            found.update(value for key, value in attrs if key == "id" and value)

    names, options = extensions
    Ids().feed(markdown.Markdown(extensions=names, extension_configs=options).convert(text))
    return found


def pages(read):
    """A function from a link path to the element ids of that rendered handbook page, or None."""

    def page(path):
        if not path.endswith(".md") or any(part in ("", ".", "..") for part in path.split("/")):
            return None
        data = read("docs/" + path)
        try:
            text = None if data is None else data.decode("utf-8")
        except UnicodeDecodeError:
            return None
        return None if text is None else anchors(text, settings(read))

    return page


def disk_pages(root):
    return pages(lambda path: (Path(root) / path).read_bytes() if (Path(root) / path).is_file() else None)


def git_pages(root, rev):
    return pages(lambda path: blob(root, rev, path))


def target_problem(page, target):
    path, anchor = target.split("#", 1)
    if path in GENERATED_PAGES:
        return (
            f"link target {path!r} is generated at the checkpoint, so its sections can change."
            " Link to the prose page that describes the feature instead"
        )
    ids = page(path)
    if ids is None:
        return f"link target {path!r} is not a page under docs/"
    if anchor not in ids:
        return f"link target {path!r} has no section #{anchor}"
    return None


def link_entries(updates, name, changes, page):
    """Return the link rows a fragment adds to tools/updates.py and the problems with its links.

    page reads the candidate handbook, so a new label must link to a section that exists there.
    """
    known = existing_links(updates)
    additions, problems = "", []
    for change in changes:
        if not isinstance(change.get("label"), str) or not valid_link(change.get("link")):
            continue
        label, link = change["label"], tuple(change["link"])
        if label not in known:
            missing = target_problem(page, link[1]) if "#" in link[1] else "add #anchor to the link target"
            if missing:
                problems.append(f"changes/{name}: label {label!r}: {missing}")
            additions += link_text(label, *link)
        elif known[label] != link:
            problems.append(
                f"changes/{name}: label {label!r} already has a different link in tools/updates.py."
                " Choose another label or reuse its link"
            )
    return additions, problems


def plan(root, *, date, version=None, title=None, refs=True, history=None):
    """Compute every file the checkpoint writes, without touching the disk.

    history is (git checkout, revision) when root is an unpacked archive of that revision.
    """
    root = Path(root)
    check_date(date)
    if title is not None and (not title.strip() or MARKUP.search(title)):
        raise Violation("--title is plain text: no Markdown links or HTML, and not empty")
    if title is not None and (problem := structure("--title", title)):
        raise Violation(problem)
    found, problems = read_fragments(root)
    if problems:
        raise Violation("Fix the fragments first:\n" + "\n".join(problems))
    if not found:
        raise Violation("nothing to release: add a fragment under changes/")
    known = set().union(*(f["covers"] for f in found))
    if refs:
        repository, rev = history or (root, "HEAD")
        absent = missing_issues(repository, known, rev)
        if absent:
            numbers = ", ".join(f"#{n}" for n in absent)
            raise Violation(f"Commits cite {numbers} but no fragment covers them. Add or extend a fragment")
    # By issue, then fragment file and order within it: the sort is stable and found is in file order.
    changes = sorted((c for f in found for c in f["changes"]), key=lambda c: c["issue"])
    titles = [f["data"]["title"] for f in found if "title" in f["data"]]
    title = title or (titles[0] if len(set(titles)) == 1 else None)
    if not title and not changes:
        raise Violation("only internal fragments are pending. Choose the release title with --title")
    if not title:
        raise Violation("several fragments have titles. Choose the release title with --title")

    def read(path):
        return (root / path).read_text(encoding="utf-8")

    new, project = bump(read("pyproject.toml"), version)
    status = "Preview" if ".dev" in new else "Released"
    files = {"pyproject.toml": project}
    files["dailies/__init__.py"] = _sub(
        read("dailies/__init__.py"), r'^__version__ = "[^"\n]*"$', f'__version__ = "{new}"', "__init__"
    )
    skill = _sub(read("SKILL.md"), r'^  version: "[^"\n]*"$', f'  version: "{new}"', "SKILL.md")
    files["SKILL.md"] = _sub(
        skill, r"^# Track work with Dailies · .*$", f"# Track work with Dailies · {new}", "SKILL.md"
    )
    files["dailies/SKILL.md"] = files["SKILL.md"]
    files["dailies/opencode.ts"] = bundle(new, read("opencode.ts"))
    for path, name, data in (
        ("dailies/assistants.py", "SKILL_VERSIONS", files["SKILL.md"]),
        ("dailies/integrations.py", "PLUGIN_VERSIONS", files["dailies/opencode.ts"]),
    ):
        row = f'    "{sha(data.encode("utf-8"))}": "{new}",\n'
        files[path] = _insert(read(path), f"{name} = {{\n", row, path)
    files["dailies/changelog.py"] = _insert(
        read("dailies/changelog.py"),
        "RELEASES = [\n",
        entry_text(new, date, status, title, [_flat(c) for c in changes]),
        "changelog.py",
    )
    updates = read("tools/updates.py")
    additions, conflicts = "", []
    for fragment in found:
        added, problems = link_entries(updates, fragment["name"], fragment["changes"], disk_pages(root))
        additions += added
        conflicts.extend(problems)
    if conflicts:
        raise Violation("Fix the fragments first:\n" + "\n".join(conflicts))
    files["tools/updates.py"] = (
        _insert(updates, "    links = {\n", additions, "updates.py") if additions else updates
    )
    return {"version": new, "status": status, "title": title, "date": date}, files, found


def _insert(text, anchor, addition, label):
    if text.count(anchor) != 1:
        raise Violation(f"{label}: expected one line {anchor.strip()!r}")
    return text.replace(anchor, anchor + addition, 1)


def _flat(change):
    return {**change, "fixes": change.get("fixes", [])}


def modules(root, *commands):
    env = {**os.environ, "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1"}
    for command in commands:
        done = subprocess.run(
            [sys.executable, "-B", "-m", *command], cwd=root, env=env, capture_output=True, text=True
        )
        if done.returncode:
            raise Violation(f"python -m {' '.join(command)} failed. {(done.stderr or done.stdout).strip()}")


def generate(root):
    """Write the outputs that come from importing the package, then check the version rules."""
    modules(root, ["tools.reference"], ["tools.release"])


def capture(root):
    """Refresh the screenshots and their manifest from the new release."""
    modules(root, ["tools.screens", "--refresh"])


@contextlib.contextmanager
def exclusive(root):
    """Hold this checkout's checkpoint lock for the whole apply, or refuse while another apply holds it."""
    import fcntl

    try:
        handle = os.open(root, os.O_RDONLY)
    except OSError as exc:
        raise Usage(f"Could not open the checkout to lock it: {exc}. No file was written") from None
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Usage(
                "Another checkpoint is running in this checkout. Let it finish, then run again"
            ) from None
        except OSError as exc:
            raise Usage(f"Could not lock the checkout: {exc}. No file was written") from None
        yield
    finally:
        os.close(handle)


def drifted(root, found):
    """Fragment files added, edited or removed since the release was planned from them."""
    planned = {fragment["name"]: fragment["raw"] for fragment in found}
    folder = Path(root) / "changes"
    now = {p.name: p.read_bytes() for p in folder.glob("*.toml") if p.name != "TEMPLATE.toml"}
    return sorted(name for name in planned.keys() | now.keys() if planned.get(name) != now.get(name))


def apply(
    root, *, date, version=None, title=None, refs=True, run=None, history=None, screens=None, kept=None
):
    """Write the next version, then the screenshots when asked, and delete the consumed fragments last.

    A fragment is deleted only when its bytes are still the ones the release was made from.
    Return the release and the paths that a checkpoint pull request must reproduce exactly.
    The recovery folder this run created, if any, is appended to `kept`.
    """
    root = Path(root)
    held = kept if kept is not None else []
    with exclusive(root):
        try:
            info, files, found = plan(
                root, date=date, version=version, title=title, refs=refs, history=history
            )
        except OSError as exc:
            raise Usage(f"Could not read the pending fragments: {exc}. No file was written") from None
        consumed = [root / "changes" / fragment["name"] for fragment in found]
        try:
            for path, text in files.items():
                (root / path).write_bytes(text.encode("utf-8"))
            (run or generate)(root)
            if screens:
                screens(root)
            moved = drifted(root, found)
            if moved:
                names = ", ".join(f"changes/{name}" for name in moved)
                raise Violation(
                    f"{names} changed while the checkpoint ran, so this release does not match it."
                    " No fragment was deleted"
                )
            consume(root, found, held)
        except OSError as exc:
            raise Usage(stopped(exc, consumed, held)) from None
        except Violation as exc:
            raise Violation(stopped(exc, consumed, held)) from None
    return info, [*files, *REFERENCE_OUTPUTS]


def consume(root, found, held):
    """Move each fragment aside atomically and keep the moved files until the integrator deletes them.

    An editor save after the last scan either lands in the moved file, which then differs from the plan,
    or recreates the original path. Either way every fragment is put back and the edit is preserved.
    A writer that still holds a moved file open can save into it at any time, so a successful run never
    deletes the moved files. They stay in a `.checkpoint-*` folder that ignores itself in Git.
    """
    folder = Path(root) / "changes"
    planned = {fragment["name"]: fragment["raw"] for fragment in found}
    recovery = Path(tempfile.mkdtemp(prefix=".checkpoint-", dir=root))
    held.append(recovery)
    moved = []
    try:
        (recovery / ".gitignore").write_text("*\n")
        for name in planned:
            os.replace(folder / name, recovery / name)
            moved.append(name)
        edited = [n for n in moved if (recovery / n).read_bytes() != planned[n]]
        recreated = sorted(pending_names(folder))
    except OSError as exc:
        kept = restore(folder, recovery, moved)
        if kept:
            raise OSError(f"{exc}. {kept_text(recovery, kept)}") from exc
        raise
    if not edited and not recreated:
        return
    kept = restore(folder, recovery, moved)
    names = ", ".join(f"changes/{n}" for n in sorted({*edited, *recreated}))
    where = f" {kept_text(recovery, kept)}" if kept else ""
    raise Violation(
        f"{names} changed while the fragments were being consumed, so this release does not match it."
        f" No fragment was deleted.{where}"
    )


def pending_names(folder):
    return {p.name for p in Path(folder).glob("*.toml") if p.name != "TEMPLATE.toml"}


def kept_text(recovery, kept):
    """Say where the saved copy of each fragment that could not be put back is."""
    return (
        f"The latest saved copy of {', '.join(f'changes/{n}' for n in kept)} is in {recovery.name}/."
        " Copy any that is missing from changes/ back before running again"
    )


def put_back(source, target):
    """Link target to source without ever replacing a file. Return False and keep source when that fails."""
    try:
        os.link(source, target)
    except OSError:
        return False
    with contextlib.suppress(OSError):
        Path(source).unlink()
    return True


def restore(folder, recovery, moved):
    """Move fragments back to changes/ unless that path was recreated or cannot be linked.

    Return the names whose only or newest copy stays in recovery. A copy is never written in place, so a
    failed restore cannot leave a truncated fragment.
    """
    kept = [name for name in moved if not put_back(recovery / name, folder / name)]
    if not kept:
        shutil.rmtree(recovery, ignore_errors=True)
    return kept


def stopped(exc, consumed, held=()):
    """Explain how to return to the base, keeping every fragment and the folder that holds any moved copy.

    Only the recovery folders this run created are searched, so an older run's copy is never offered.
    """
    folders = list(held)
    saved, lost = [], []
    for path in consumed:
        if path.exists():
            continue
        copy = next((d / path.name for d in folders if (d / path.name).is_file()), None)
        if copy:
            saved.append(f"cp {copy.parent.name}/{path.name} changes/{path.name}")
        else:
            lost.append(f"changes/{path.name}")
    state = "Every pending fragment is still present"
    if saved or lost:
        parts = []
        if saved:
            parts.append(f"Saved aside, not in changes/: copy each back with {' && '.join(saved)}")
        if lost:
            parts.append(f"Not put back: {', '.join(lost)}. Restore with git checkout -- {' '.join(lost)}")
        state = ". ".join(parts)
    return (
        f"The checkpoint stopped part way: {exc}. {state}."
        " Run git checkout -- . ':(exclude)changes/' && git clean -fd docs/images/ to discard the"
        " generated files and keep every fragment, fix the cause and run again"
    )


def head_entry(text):
    """Version, date and title of the first RELEASES entry, read by value."""
    try:
        first = assigned(text, "RELEASES").elts[0]
        found = {k.arg: ast.literal_eval(k.value) for k in first.keywords if k.arg in HEAD}
    except (AttributeError, IndexError, SyntaxError, ValueError):
        found = {}
    if set(found) != set(HEAD) or not all(isinstance(v, str) for v in found.values()):
        raise Violation("dailies/changelog.py: could not read the first release entry")
    return found


def tree(root, rev):
    data = git(root, "archive", "--format=tar", rev).stdout
    folder = tempfile.TemporaryDirectory()
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(folder.name, filter="data")
    return folder


def mode(root, rev, path):
    """Git entry mode of a path at a revision, or None when it is absent."""
    listing = git(root, "ls-tree", "-z", rev, "--", path, check=False).stdout.decode()
    return listing.split(" ", 1)[0] or None


def generated(path, captures=frozenset()):
    return whole(path, captures) or path in PARTS


def inventory(root, *revs):
    """Names of the screenshots registered in tools/screens.json at any of the revisions."""
    names = set()
    for rev in revs:
        try:
            listed = json.loads((blob(root, rev, "tools/screens.json") or b"{}").decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        names.update(listed if isinstance(listed, dict) else ())
    return frozenset(names)


def blob(root, rev, path):
    done = git(root, "show", f"{rev}:{path}", check=False)
    return None if done.returncode else done.stdout


MAX_IMAGE_BYTES = 1 << 28


def valid_png(data):
    """True when the bytes decode as a PNG: signature, checksummed chunks, one header, a palette when needed.

    The compressed pixel data must hold exactly the scanlines the header declares, and every scanline must
    start with a defined filter byte. A structurally sound image is then loaded with Pillow, because chunk
    order and ancillary chunks can still make a decoder refuse a file whose scanlines are complete.
    """
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return False
    at, kinds, packed = 8, [], bytearray()
    while at + 12 <= len(data):
        size = struct.unpack(">I", data[at : at + 4])[0]
        kind, body = data[at + 4 : at + 8], data[at + 8 : at + 8 + size]
        if len(body) != size or data[at + 8 + size : at + 12 + size] != struct.pack(
            ">I", zlib.crc32(kind + body)
        ):
            return False
        kinds.append(kind)
        if kind == b"IHDR":
            if size != 13 or 0 in struct.unpack(">II", body[:8]):
                return False
            header = body
        if kind == b"IDAT":
            packed += body
        at += 12 + size
    if at != len(data) or kinds[:1] != [b"IHDR"] or kinds[-1:] != [b"IEND"] or kinds.count(b"IHDR") != 1:
        return False
    rows = scanlines(header)
    if rows is None or (header[9] == 3 and b"PLTE" not in kinds):
        return False
    stream, pending, held, need = zlib.decompressobj(), bytes(packed), bytearray(), next(rows, None)
    try:
        while pending and not stream.eof:
            held += stream.decompress(pending, 1 << 20)
            pending = stream.unconsumed_tail
            used = 0
            while need is not None and len(held) - used >= need:
                if held[used] > 4:
                    return False
                used, need = used + need, next(rows, None)
            del held[:used]
            if need is None and held:
                return False
    except zlib.error:
        return False
    if not (stream.eof and need is None and not held and not stream.unused_data):
        return False
    return decodes(data)


def decodes(data):
    """True when Pillow loads every pixel of the image. Raises Usage when Pillow is not installed."""
    try:
        from PIL import Image
    except ImportError:
        raise Usage(
            "Pillow is required to check screenshots. Install it with python -m pip install Pillow"
        ) from None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with Image.open(io.BytesIO(data)) as image:
                image.load()
    except Exception:
        return False
    return True


def scanlines(header):
    """Iterator of the byte length of each scanline (filter byte included) a PNG header declares.

    None for a colour type, bit depth or method that PNG does not define, or an image too large to check.
    """
    width, height, depth, colour, method, filtering, interlace = struct.unpack(">IIBBBBB", header)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
    legal = {0: (1, 2, 4, 8, 16), 3: (1, 2, 4, 8)}.get(colour, (8, 16))
    if channels is None or depth not in legal or method or filtering or interlace not in (0, 1):
        return None
    passes = (
        [(width, height)]
        if not interlace
        else [
            ((width - x + dx - 1) // dx, (height - y + dy - 1) // dy)
            for x, y, dx, dy in (
                (0, 0, 8, 8),
                (4, 0, 8, 8),
                (0, 4, 4, 8),
                (2, 0, 4, 4),
                (0, 2, 2, 4),
                (1, 0, 2, 2),
                (0, 1, 1, 2),
            )
        ]
    )
    sizes = [(1 + (across * channels * depth + 7) // 8, down) for across, down in passes if across and down]
    if sum(row * down for row, down in sizes) > MAX_IMAGE_BYTES:
        return None
    return (row for row, down in sizes for _ in range(down))


def expected_screens(folder):
    """Source hash of every screenshot the generator in a checkout publishes, from `tools.screens --sources`."""
    env = {**os.environ, "PYTHONPATH": str(folder), "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run(
        [sys.executable, "-B", "-m", "tools.screens", "--sources"],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
    )
    if done.returncode:
        raise Violation(
            "the base generator cannot list its screenshots, so the images cannot be checked."
            f" python -m tools.screens --sources failed. {(done.stderr or done.stdout).strip()}"
        )
    try:
        found = json.loads(done.stdout)
    except ValueError:
        found = None
    if not isinstance(found, dict) or not all(isinstance(v, str) for v in found.values()):
        raise Violation("python -m tools.screens --sources did not print a JSON object of source hashes")
    return found


def screen_violations(root, base, head, expected):
    """Check the proposed screenshot manifest and images against the screens the base generator publishes.

    The manifest and its images are the only generated files whose bytes may differ between platforms, so
    they are checked by content instead of replayed: every published screen needs an entry whose source
    matches the generator, and a PNG that matches its entry. A changed or new PNG must also be complete.
    """
    try:
        listed = json.loads((blob(root, head, "tools/screens.json") or b"").decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        listed = None
    if not isinstance(listed, dict):
        return ["tools/screens.json: a checkpoint must leave a readable screenshot manifest"]
    problems = []
    for name in sorted(listed.keys() - expected.keys()):
        problems.append(f"tools/screens.json: lists {name!r}, which the generator does not publish")
    for name in sorted(expected):
        entry = listed.get(name)
        path = f"docs/images/{name}.png"
        if not isinstance(entry, dict) or entry.get("source") != expected[name]:
            problems.append(f"tools/screens.json: the entry for {name!r} does not match the generator")
            continue
        image = blob(root, head, path)
        if image is None:
            problems.append(f"{path}: the generator publishes this screenshot but the file is missing")
        elif entry.get("image") != hashlib.sha256(image).hexdigest():
            problems.append(f"{path}: differs from the image fingerprint in tools/screens.json")
        elif image != blob(root, base, path) and not valid_png(image):
            problems.append(f"{path}: is not a complete PNG image")
    return problems


def git_path(raw):
    """A path from git's raw bytes. Bytes that are not UTF-8 become lone surrogates and survive a round trip."""
    return raw.decode("utf-8", "surrogateescape")


def invalid_bytes(path):
    """True when the path (from git_path) holds bytes that are not valid UTF-8."""
    return any("\udc80" <= char <= "\udcff" for char in path)


def escaped_path(path):
    """The path for messages: each non-UTF-8 byte as \\xNN and a backslash doubled, the same on every platform."""
    return "".join(
        f"\\x{ord(char) - 0xDC00:02x}" if "\udc80" <= char <= "\udcff" else "\\\\" if char == "\\" else char
        for char in path
    )


def check_pr(root, base, head, *, run=None, group=False):
    """Return (kind, violations) for a pull request from base to head.

    A merge group holds several pull requests, so group=True allows more than one added fragment and
    checks every pending fragment against the others."""
    for rev in (base, head):
        if not re.fullmatch(r"[0-9a-f]{40}", rev):
            raise Usage("Expected full git SHAs for --base and --head")
    merge_base = git(root, "merge-base", base, head).stdout.decode().strip()
    raw = git(root, "diff", "--name-status", "--no-renames", "-z", merge_base, head).stdout
    parts = [git_path(part) for part in raw.split(b"\0")[:-1]]
    changed = dict(zip(parts[1::2], parts[::2], strict=True))
    unreadable = sorted(p for p in changed if invalid_bytes(p))
    if unreadable:
        return "feature", [
            f"{escaped_path(p)}: the file name is not valid UTF-8."
            " Rename it so the pull request can be checked"
            for p in unreadable
        ]
    touched, outside, violations, undecodable = [], [], [], []
    merged = git(root, "merge-tree", "--write-tree", base, head, check=False)
    if merged.returncode > 1:
        raise Usage(f"git merge-tree failed. {merged.stderr.decode('utf-8', 'replace').strip()}")
    target = merged.stdout.decode().split()[0] if merged.returncode == 0 else None
    revs = [r for r in dict.fromkeys((merge_base, base, head, target)) if r]
    captures = inventory(root, *revs)
    unlisted = [
        p for p in changed if re.fullmatch(r"docs/images/[^/]+\.png", p) and p[12:-4] not in captures
    ]
    if unlisted:
        # A screen registered by this pull request or by the target is in no manifest until its first
        # checkpoint. An ancestor from before `--sources` existed cannot list its screens and adds none.
        failures = []
        for rev in revs:
            try:
                with tree(root, rev) as folder:
                    captures |= expected_screens(folder).keys()
            except Violation as exc:
                failures.append(exc)
        if len(failures) == len(revs):
            return "feature", [
                f"{unlisted[0]}: cannot tell whether this is a generated screenshot. {failures[0]}"
            ]
    for path in changed:
        if path.startswith("changes/") and "/" not in path[8:]:
            continue
        old, new = blob(root, merge_base, path), blob(root, head, path)
        try:
            before, after = split(path, old or b"", captures), split(path, new or b"", captures)
        except UnicodeDecodeError:
            undecodable.append(path)
            continue
        if before[0] != after[0] or (whole(path, captures) and old != new):
            touched.append(path)
        elif (
            generated(path, captures)
            and None not in (old, new)
            and mode(root, merge_base, path) != mode(root, head, path)
        ):
            touched.append(path)
        if before[1] != after[1]:
            outside.append(path)
    if undecodable:
        return "checkpoint" if touched else "feature", [
            f"{path}: this file is not valid UTF-8, so its generated content cannot be checked"
            for path in sorted(undecodable)
        ]
    names = {p[8:]: s for p, s in changed.items() if p.startswith("changes/") and "/" not in p[8:]}
    if touched:
        if merge_base != base:
            return "checkpoint", [
                f"{path}: a new generated screenshot. Only a checkpoint may add it"
                for path in sorted(touched)
                if changed[path] == "A" and whole(path, captures)
            ] + [
                f"the target moved to {base} after this checkpoint started."
                " Run the checkpoint again from the current target so it releases every pending fragment"
            ]
        return "checkpoint", _checkpoint(
            root, merge_base, head, touched, outside, changed, names, run, captures
        )
    if merged.returncode:
        return "feature", [
            "this pull request does not merge cleanly into the target. Merge the target into it and"
            " resolve the conflicts"
        ]
    updates = (blob(root, target, "tools/updates.py") or b"").decode("utf-8", "replace")
    broken = invalid_names(fragment_source(root, merge_base), updates, git_pages(root, merge_base))
    repairs = []
    for path in sorted(names):
        status = names[path]
        if path in MAINTAINED:
            continue
        if status in "MD" and path in broken and FRAGMENT.fullmatch(path):
            repairs.append(path)
        elif status != "A" or not FRAGMENT.fullmatch(path):
            violations.append(
                f"changes/{path}: only add new fragments named <issue>.toml. Do not edit, delete or invent files"
            )
    added = [n for n, s in names.items() if s == "A" and n not in MAINTAINED]
    elsewhere = [p for p in changed if not (p.startswith("changes/") and "/" not in p[8:])]
    if not added and (not repairs or elsewhere):
        violations.append("add a fragment under changes/ (see changes/README.md)")
    if len(added) > 1 and not group:
        extra = ", ".join(f"changes/{n}" for n in sorted(added))
        violations.append(
            f"add one fragment per pull request, found {extra}. One fragment can hold several changes and issues"
        )
    # Fragments and handbook pages as they will be after the merge, so a target that moved on is included.
    page = git_pages(root, target)
    found, problems = fragments(fragment_source(root, target))
    violations.extend(problems)
    for fragment in found:
        violations.extend(link_entries(updates, fragment["name"], fragment["changes"], page)[1])
    own = [f for f in found if f["name"] in added] if added and not group else found
    absent = sorted(cited(root, f"{merge_base}..{head}") - set().union(*(f["covers"] for f in own)))
    if absent and not problems:
        numbers = ", ".join(f"#{n}" for n in absent)
        violations.append(
            f"Commits in this pull request cite {numbers} but no fragment covers them."
            " Add each issue to this pull request's fragment as a change, a fixes entry or an internal issue"
        )
    if repairs and not problems and not violations:
        covered = set().union(*(f["covers"] for f in found))
        lost = [n for n in missing_issues(root, covered, base) if n not in absent]
        if lost:
            numbers = ", ".join(f"#{n}" for n in lost)
            violations.append(
                f"this repair leaves {numbers} without a fragment, so the next checkpoint would refuse."
                " Keep or replace a valid fragment that covers each, or remove only a redundant one"
            )
    return "feature", violations


def fragment_source(root, rev):
    """Map the name of each fragment at a revision to its bytes."""
    listing = git(root, "ls-tree", "--name-only", rev, "changes/").stdout.decode().split()
    return {
        path[8:]: blob(root, rev, path)
        for path in listing
        if path.endswith(".toml") and path != "changes/TEMPLATE.toml"
    }


def invalid_names(source, updates, page):
    """Names of the fragments that break a rule alone or together, so a repair pull request may touch them."""
    names = set()
    found = []
    for name, text in source.items():
        fragment, problems = parse(name, text)
        if problems:
            names.add(name)
        if fragment:
            found.append(fragment)
            if link_entries(updates, name, fragment["changes"], page)[1]:
                names.add(name)
    labels = {}
    for fragment in found:
        for change in fragment["changes"]:
            if isinstance(change.get("label"), str):
                labels.setdefault(change["label"], set()).add(fragment["name"])
    for users in labels.values():
        if len(users) > 1:
            names.update(users)
    return names


def _checkpoint(root, base, head, touched, outside, changed, names, run, captures):
    violations = []
    for path in sorted(outside):
        violations.append(
            f"{path}: a checkpoint changes only generated content, but this also changes other content"
        )
    for path in sorted(changed):
        if not generated(path, captures) and not (
            path.startswith("changes/") and names.get(path[8:]) == "D"
        ):
            violations.append(f"{path}: a checkpoint pull request cannot change this file")
    for path in sorted(touched):
        if None not in (blob(root, base, path), blob(root, head, path)) and mode(root, base, path) != mode(
            root, head, path
        ):
            violations.append(f"{path}: a checkpoint cannot change the file mode")
    if "pyproject.toml" not in touched:
        violations.append("pyproject.toml: a checkpoint must bump the version")
    in_base = {p[8:] for p in git(root, "ls-tree", "--name-only", base, "changes/").stdout.decode().split()}
    pending = {n for n in in_base if n.endswith(".toml") and n != "TEMPLATE.toml"}
    deleted = {n for n, s in names.items() if s == "D"}
    if deleted != pending:
        violations.append(
            f"a checkpoint deletes every pending fragment. Expected {sorted(pending)}, found {sorted(deleted)}"
        )
    if violations:
        named = [f"{p}: generated file changed. Only a checkpoint may change it" for p in sorted(touched)]
        return named + violations
    try:
        release = head_entry((blob(root, head, "dailies/changelog.py") or b"").decode("utf-8", "replace"))
    except Violation as exc:
        return [str(exc)]
    with tree(root, base) as folder:
        try:
            info, written = apply(
                folder,
                date=release["date"],
                version=release["version"],
                title=release["title"],
                run=run,
                history=(root, base),
            )
        except Violation as exc:
            return [f"the checkpoint cannot be reproduced from the base. {exc}"]
        for path in written:
            if (Path(folder) / path).read_bytes() != blob(root, head, path):
                violations.append(f"{path}: differs from the output of the checkpoint command")
        try:
            violations.extend(screen_violations(root, base, head, expected_screens(folder)))
        except Violation as exc:
            violations.append(str(exc))
    return violations


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-pr", help="check a pull request against the fragment rules")
    check.add_argument("--base", required=True)
    check.add_argument("--head", required=True)
    check.add_argument("--json", action="store_true", help="print a result object on stdout")
    check.add_argument(
        "--group",
        action="store_true",
        help="check a merge group: several pull requests, each with its own fragment",
    )
    for name, text in (
        ("preview", "show the next release without writing"),
        ("apply", "write the next release"),
    ):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--date", help="release date YYYY-MM-DD. Default is today in UTC")
        sub.add_argument("--version", help="next version, for example 0.6.0. Default is the next devN")
        sub.add_argument("--title", help="release title. Required when fragment titles differ")
    commands.choices["apply"].add_argument(
        "--no-screens",
        action="store_true",
        help="skip the screenshot refresh. Run python -m tools.screens --refresh before committing",
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "check-pr":
            kind, violations = check_pr(".", args.base, args.head, group=args.group)
            if args.json:
                result = {
                    "result": "fail" if violations else "pass",
                    "kind": kind,
                    "violations": violations,
                }
                print(json.dumps(result, indent=2))
            for message in violations:
                print(message, file=sys.stderr)
            return 1 if violations else 0
        date = args.date or datetime.now(timezone.utc).date().isoformat()
        try:
            check_date(date)
        except Violation as exc:
            raise Usage(str(exc)) from None
        print(f"Release date {date}", file=sys.stderr)
        if args.command == "preview":
            try:
                info, files, found = plan(".", date=date, version=args.version, title=args.title)
            except OSError as exc:
                raise Usage(f"Could not read the pending fragments: {exc}. No file was written") from None
            print(f"{info['version']} ({info['status']}) {info['title']}")
            print("Fragments: " + ", ".join(f["name"] for f in found))
            print("Writes: " + ", ".join([*files, *REFERENCE_OUTPUTS]))
            return 0
        screens = None if args.no_screens else capture
        kept = []
        info, written = apply(
            ".", date=date, version=args.version, title=args.title, screens=screens, kept=kept
        )
        print(f"Wrote {info['version']} ({info['status']}) from the pending fragments")
        for held in kept:
            print(
                f"Kept the consumed fragments in {held.name}/. Review the checkpoint, then delete it with"
                f" rm -r {held.name} once nobody can still save a fragment.",
                file=sys.stderr,
            )
        if args.no_screens:
            print("Next: python -m tools.screens --refresh, then review the images and commit.")
        else:
            print("Next: review the refreshed images in docs/images, then commit.")
        return 0
    except Violation as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Usage as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
