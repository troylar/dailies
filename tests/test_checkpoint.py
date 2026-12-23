"""Fragments, the pull request guard and the checkpoint, on synthetic repositories."""

import ast
import contextlib
import errno
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import yaml

from dailies import changelog
from tools import checkpoint, reference, release

ROOT = Path(__file__).resolve().parents[1]
HANDBOOK = checkpoint.settings(lambda path: (ROOT / path).read_bytes())

SKILL = """---
name: sample
metadata:
  version: "0.1.0.dev1"
description: Sample skill.
---

# Track work with Dailies · 0.1.0.dev1

Prose.
"""
RELEASE = """RELEASES = [
    dict(
        version="0.1.0.dev1",
        date="2026-01-01",
        status="Preview",
        title="First",
        issues={"Alpha": 1},
        changes=[
            (
                "Alpha",
                "Text.",
                "dailies alpha",
            ),
        ],
    ),
]
"""
UPDATES = """def updates():
    links = {
        "Alpha": ("Read alpha", "web.md#alpha"),
    }
    return links
"""
ALPHA = '["Read alpha", "web.md#alpha"]'
OLD = "a" * 64


def png(seed):
    """A complete 1x1 PNG whose pixel depends on the seed."""

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    pixel = bytes([sum(seed.encode()) % 256, 0, 0])
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\0" + pixel))
        + chunk(b"IEND", b"")
    )


def short_scanline_png():
    """A 2x1 RGB PNG with valid checksums and a complete zlib stream that holds only two bytes of pixels."""

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\0x"))
        + chunk(b"IEND", b"")
    )


def filter_png(kind):
    """A 1x1 RGB PNG with valid checksums, a complete zlib stream and the whole scanline, but a bad filter byte."""

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes([kind]) + b"xyz"))
        + chunk(b"IEND", b"")
    )


SCREENS = ("web", "empty", "new")


def source(name):
    return hashlib.sha256(f"source of {name}".encode()).hexdigest()


def manifest(images, sources=None):
    """A screenshot manifest for a name to PNG bytes mapping and the sources the generator reports."""
    return (
        json.dumps(
            {
                name: {
                    "source": (sources or {}).get(name, source(name)),
                    "image": hashlib.sha256(data).hexdigest(),
                }
                for name, data in images.items()
            },
            indent=2,
        )
        + "\n"
    )


FILES = {
    "pyproject.toml": '[project]\nname = "sample"\nversion = "0.1.0.dev1"\n[tool.other]\nx = 1\n',
    "dailies/__init__.py": '"""Sample."""\n\n__version__ = "0.1.0.dev1"\n',
    "SKILL.md": SKILL,
    "dailies/SKILL.md": SKILL,
    "opencode.ts": "export const x = 1\n",
    "dailies/opencode.ts": "// Dailies plugin 0.1.0.dev1\nexport const x = 1\n",
    "dailies/assistants.py": f'SKILL_VERSIONS = {{\n    "{OLD}": "0.1.0.dev1",\n}}\n',
    "dailies/integrations.py": f'PLUGIN_VERSIONS = {{\n    "{OLD}": "0.1.0.dev1",\n}}\n',
    "dailies/changelog.py": "import json\n\n" + RELEASE + "\n\ndef other():\n    return 1\n",
    "tools/updates.py": UPDATES,
    "dailies/code.py": "x = 1\n",
    "docs/features.md": "# Guide\n\n**Guide build · 0.1.0.dev1 (preview)** Keep.\n",
    "docs/web.md": "# Web\n\n## It\n\n## Alpha\n\n## Other\n\n## New\n\nProse.\n",
    "docs/images/web.png": png("web"),
    "docs/images/empty.png": png("empty"),
    "docs/images/new.png": png("new"),
    "docs/images/handoff-preview.png": "handbook png",
    "docs/images/banner.svg": "<svg/>\n",
    "tools/screens.json": manifest({name: png(name) for name in SCREENS}),
    "CHANGELOG.md": "old\n",
    "docs/changelog.md": "old\n",
    "docs/commands.md": "old\n",
    "dailies/static/releases.json": "[]\n",
    "mkdocs.yml": (ROOT / "mkdocs.yml").read_text(encoding="utf-8"),
}


def fragment(issue, label="Alpha", title="Title", link='["Read it", "web.md#it"]', extra=""):
    return (
        f'title = "{title}"\n\n[[change]]\nlabel = "{label}{issue}"\nissue = {issue}\n'
        f'text = "Text {issue}."\ncommand = "dailies x"\nlink = {link}\n{extra}'
    )


def internal(issue, reason="No visible change."):
    return f'internal = true\nissues = [{issue}]\nreason = "{reason}"\n'


def stub(root):
    """Stand in for the package generators: derive the outputs from the release notes."""
    notes = (Path(root) / "dailies/changelog.py").read_bytes()
    version = tomllib.loads((Path(root) / "pyproject.toml").read_text())["project"]["version"]
    for name in checkpoint.REFERENCE_OUTPUTS:
        path = Path(root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        text = f"{name} {version} {hashlib.sha256(notes).hexdigest()}\n"
        if name == "docs/features.md":
            text = re.sub(
                r"\*\*Guide build · [^*]+\*\*", f"**Guide build · {version} (preview)**", FILES[name]
            )
        path.write_text(text)


class Repo:
    def __init__(self, tmp):
        self.root = Path(tmp)
        self.env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
        self.git("init", "-q", "-b", "main")

    def git(self, *args, data=None):
        done = subprocess.run(
            ["git", *args], cwd=self.root, env=self.env, capture_output=True, input=data, check=True
        )
        return done.stdout.decode("utf-8", "replace").strip()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            target.write_bytes(text)
        else:
            target.write_text(text, encoding="utf-8")

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "--no-verify", "-m", message)
        return self.git("rev-parse", "HEAD")

    def sha(self):
        return self.git("rev-parse", "HEAD")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Repo(tmp.name)
        self.root = self.repo.root
        self.screens = {name: source(name) for name in SCREENS}
        for path, text in FILES.items():
            self.repo.write(path, text)
        self.repo.write("changes/README.md", "Readme.\n")
        self.repo.commit("Start (Refs #1)")
        self.base = self.repo.sha()

    def branch(self, name, files, message="Work (Refs #9001)"):
        self.repo.git("checkout", "-q", "-b", name, self.base)
        for path, text in files.items():
            if text is None:
                (self.root / path).unlink()
            else:
                self.repo.write(path, text)
        self.repo.commit(message)
        return self.repo.sha()

    def check(self, head, base=None):
        with patch.object(checkpoint, "expected_screens", side_effect=lambda folder: dict(self.screens)):
            return checkpoint.check_pr(self.root, base or self.base, head, run=stub)

    def publish(self, **images):
        """Write the manifest and PNGs a refresh would leave: the stub generator's screens plus these images."""
        shown = {name: png(name) for name in self.screens} | images
        for name, data in shown.items():
            self.repo.write(f"docs/images/{name}.png", data)
        self.repo.write("tools/screens.json", manifest(shown, self.screens))


class FragmentTests(unittest.TestCase):
    def problems(self, name, text):
        return checkpoint.parse(name, text.encode())[1]

    def test_valid_fragments(self):
        found, problems = checkpoint.parse("7.toml", fragment(7).encode())
        self.assertEqual((problems, found["issues"]), ([], {7}))
        found, problems = checkpoint.parse("7-more.toml", internal(7).encode())
        self.assertEqual((problems, found["issues"]), ([], {7}))
        text = fragment(7, extra="fixes = [8, 9]\n")
        self.assertEqual(self.problems("7.toml", text), [])

    def test_invalid_fragments(self):
        cases = {
            "Bad.toml": (fragment(7), "name the file"),
            "7.toml": ("title = ", "not valid TOML"),
        }
        for name, (text, expected) in cases.items():
            self.assertIn(expected, "\n".join(self.problems(name, text)), name)
        good = fragment(7)
        invalid = [
            ("mystery = 1\n" + good, "unknown key 'mystery'"),
            (good.replace('label = "Alpha7"', "label = 5"), "add label"),
            (good.replace('title = "Title"\n', ""), "add a title"),
            (good.replace('title = "Title"', 'title = " "'), "add a title"),
            ("title = 'x'\n", "add at least one [[change]]"),
            ('title = "x"\nchange = [1]\n', "add at least one [[change]]"),
            (good.replace("issue = 7", 'issue = "7"'), "add issue"),
            (good.replace("issue = 7", "issue = true"), "add issue"),
            (good.replace("issue = 7", "issue = 0"), "add issue"),
            (good.replace('command = "dailies x"\n', ""), "add command"),
            (good + "oops = 1\n", "unknown key 'oops'"),
            (good.replace('["Read it", "web.md#it"]', '["Read it", "web.md#"]'), "link must be"),
            (good.replace('["Read it", "web.md#it"]', '["Read it"]'), "link must be"),
            (good.replace('link = ["Read it", "web.md#it"]\n', ""), "link must be"),
            (good + "fixes = []\n", "fixes must be"),
            ('issues = [7]\nreason = "x"\n' + good, "belongs only in an internal"),
            (good.replace("issue = 7", "issue = 8"), "file number 7 must be one of"),
            (internal(7).replace("internal = true", "internal = false"), "internal must be true"),
            (internal(7, reason=" "), "needs a reason"),
            ("internal = true\nreason = 'x'\n", "needs issues"),
            (internal(7) + 'title = "x"\n', "cannot have 'title'"),
            (internal(7) + "change = []\n", "cannot have 'change'"),
        ]
        for text, expected in invalid:
            self.assertIn(expected, "\n".join(self.problems("7.toml", text)), text)
        twice = good + good.split("\n\n", 1)[1]
        self.assertIn("appears more than once", "\n".join(self.problems("7.toml", twice)))

    def test_collections(self):
        source = {
            "10.toml": fragment(10),
            "9-b.toml": fragment(9),
            "9-a.toml": fragment(9).replace("Alpha9", "Beta9"),
            "x.toml": "title = ",
        }
        found, problems = checkpoint.fragments({k: v.encode() for k, v in source.items()})
        self.assertEqual([f["name"] for f in found], ["9-a.toml", "9-b.toml", "10.toml"])
        self.assertEqual(len(problems), 2)
        odd = {"7.toml": fragment(7).replace('label = "Alpha7"', "label = 5")}
        self.assertEqual(len(checkpoint.fragments({k: v.encode() for k, v in odd.items()})[1]), 1)
        clash = {"1.toml": fragment(1), "2.toml": fragment(2).replace("Alpha2", "Alpha1")}
        self.assertIn(
            "used by 1.toml, 2.toml", checkpoint.fragments({k: v.encode() for k, v in clash.items()})[1][0]
        )

    def test_pending_counts_only_real_fragments(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(checkpoint.pending_count(tmp), 0)
            self.assertEqual(checkpoint.read_fragments(tmp), ([], []))
            folder = Path(tmp) / "changes"
            folder.mkdir()
            (folder / "TEMPLATE.toml").write_text("title = 'x'")
            (folder / "README.md").write_text("x")
            self.assertEqual(checkpoint.pending_count(tmp), 0)
            (folder / "5.toml").write_text(internal(5))
            self.assertEqual(checkpoint.pending_count(tmp), 1)
            self.assertEqual(len(checkpoint.read_fragments(tmp)[0]), 1)
            for count, text in ((1, "1 pending fragment;"), (2, "2 pending fragments;")):
                if count == 2:
                    (folder / "6.toml").write_text(internal(6))
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(checkpoint.pending_notice(tmp), count)
                self.assertIn(text, err.getvalue())
            (folder / "5.toml").unlink()
            (folder / "6.toml").unlink()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(checkpoint.pending_notice(tmp), 0)
            self.assertEqual(err.getvalue(), "")


class FormatTests(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(checkpoint.next_version("0.5.1.dev96"), "0.5.1.dev97")
        self.assertEqual(checkpoint.next_version("0.5.1.dev9", "0.5.1"), "0.5.1")
        self.assertEqual(checkpoint.next_version("0.5.1", "0.5.2.dev1"), "0.5.2.dev1")
        for current, requested, expected in [
            ("0.5.1", None, "stable release"),
            ("0.5.1", "0.5.1", "does not sort after"),
            ("0.5.1", "0.5.1.dev9", "does not sort after"),
            ("0.5.1.dev3", "0.5.1.dev3", "does not sort after"),
            ("0.5.1.dev3", "next", "is not X.Y.Z"),
        ]:
            with self.assertRaisesRegex(checkpoint.Violation, expected):
                checkpoint.next_version(current, requested)

    def test_entry_text_matches_the_existing_layout(self):
        change = {
            "label": "Status icons",
            "issue": 573,
            "text": "The selected issue’s label.",
            "command": "dailies web --demo",
            "fixes": [],
        }
        text = checkpoint.entry_text("0.5.1.dev96", "2026-12-18", "Preview", "Read “it”", [change])
        self.assertEqual(
            text,
            """    dict(
        version="0.5.1.dev96",
        date="2026-12-18",
        status="Preview",
        title="Read “it”",
        issues={"Status icons": 573},
        changes=[
            (
                "Status icons",
                "The selected issue’s label.",
                "dailies web --demo",
            ),
        ],
    ),
""",
        )
        many = [
            {**change, "label": f"A long label number {n}", "issue": n, "fixes": [n + 1]}
            for n in range(100, 104)
        ]
        text = checkpoint.entry_text("1.0.0", "2026-01-01", "Released", "T", many)
        self.assertIn('        issues={\n            "A long label number 100": 100,\n', text)
        self.assertIn('        fixes={\n            "A long label number 100": [101],\n', text)
        short = checkpoint.entry_text("1.0.0", "2026-01-01", "Released", "T", [{**change, "fixes": [5]}])
        self.assertIn('        fixes={"Status icons": [5]},\n', short)

    def test_entry_text_without_user_facing_changes(self):
        self.assertEqual(
            checkpoint.entry_text("0.6.0", "2026-12-19", "Released", "Maintenance", []),
            '    dict(\n        version="0.6.0",\n        date="2026-12-19",\n        status="Released",\n'
            '        title="Maintenance",\n        issues={},\n        changes=[],\n    ),\n',
        )

    def test_link_text_wraps_like_ruff(self):
        self.assertEqual(checkpoint.link_text("A", "Read", "a.md#b"), '        "A": ("Read", "a.md#b"),\n')
        long = checkpoint.link_text("Publisher recovery", "Restore restrictions", "recovery.md#" + "x" * 60)
        self.assertEqual(
            long,
            '        "Publisher recovery": (\n            "Restore restrictions",\n'
            f'            "recovery.md#{"x" * 60}",\n        ),\n',
        )

    def test_split_separates_reserved_content(self):
        for path in checkpoint.PARTS:
            self.assertTrue(
                checkpoint.split(path, FILES.get(path, "").encode())[0] or path not in FILES, path
            )
        reserved, rest = checkpoint.split("pyproject.toml", FILES["pyproject.toml"].encode())
        self.assertEqual(reserved, b'version = "0.1.0.dev1"\n')
        self.assertNotIn(b"version =", rest)
        self.assertEqual(checkpoint.split("docs/images/a.png", b"x", frozenset({"a"})), (b"x", b""))
        self.assertEqual(checkpoint.split("docs/images/a.png", b"x"), (b"", b"x"))
        self.assertEqual(checkpoint.split("docs/images/sub/a.png", b"x", frozenset({"sub/a"})), (b"", b"x"))
        self.assertEqual(checkpoint.split("docs/web.md", b"x"), (b"", b"x"))
        self.assertEqual(checkpoint.split("CHANGELOG.md", b"x"), (b"x", b""))


class ApplyTests(Base):
    def add(self, **fragments):
        for name, text in fragments.items():
            self.repo.write(f"changes/{name.replace('_', '-')}.toml".replace("-toml", ".toml"), text)

    def apply(self, **kwargs):
        kwargs.setdefault("date", "2026-12-18")
        kwargs.setdefault("run", stub)
        return checkpoint.apply(self.root, **kwargs)

    def read(self, path):
        return (self.root / path).read_text(encoding="utf-8")

    def test_one_fragment_writes_every_file(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Add fragment (Refs #9001)")
        info, written = self.apply()
        self.assertEqual(info["version"], "0.1.0.dev2")
        self.assertEqual(info["status"], "Preview")
        self.assertIn("pyproject.toml", written)
        self.assertIn('version = "0.1.0.dev2"\n[tool.other]', self.read("pyproject.toml"))
        self.assertIn('__version__ = "0.1.0.dev2"', self.read("dailies/__init__.py"))
        skill = self.read("SKILL.md")
        self.assertIn('  version: "0.1.0.dev2"', skill)
        self.assertIn("# Track work with Dailies · 0.1.0.dev2\n", skill)
        self.assertEqual(self.read("dailies/SKILL.md"), skill)
        self.assertEqual(
            self.read("dailies/opencode.ts"), "// Dailies plugin 0.1.0.dev2\nexport const x = 1\n"
        )
        self.assertEqual(self.read("opencode.ts"), FILES["opencode.ts"])
        digest = hashlib.sha256(skill.encode()).hexdigest()
        self.assertIn(
            f'SKILL_VERSIONS = {{\n    "{digest}": "0.1.0.dev2",\n    "{OLD}"',
            self.read("dailies/assistants.py"),
        )
        digest = hashlib.sha256(self.read("dailies/opencode.ts").encode()).hexdigest()
        self.assertIn(f'    "{digest}": "0.1.0.dev2",\n', self.read("dailies/integrations.py"))
        notes = self.read("dailies/changelog.py")
        self.assertTrue(
            notes.startswith('import json\n\nRELEASES = [\n    dict(\n        version="0.1.0.dev2",')
        )
        self.assertIn(
            '        date="2026-12-18",\n        status="Preview",\n        title="Title",\n', notes
        )
        self.assertIn('        issues={"Alpha9001": 9001},\n', notes)
        self.assertIn(
            '        "Alpha9001": ("Read it", "web.md#it"),\n        "Alpha": (',
            self.read("tools/updates.py"),
        )
        self.assertTrue(
            (self.root / "docs/changelog.md").read_text().startswith("docs/changelog.md 0.1.0.dev2")
        )
        self.assertFalse((self.root / "changes/9001.toml").exists())
        self.assertTrue((self.root / "changes/README.md").exists())

    def test_several_fragments_make_one_entry_in_a_fixed_order(self):
        self.repo.write("changes/9002.toml", fragment(9002, title="Second"))
        self.repo.write("changes/9001-b.toml", fragment(9001, label="Beta", title="First"))
        self.repo.write("changes/9001.toml", internal(9001))
        self.repo.commit("Fragments (Refs #9001, #9002)")
        with self.assertRaisesRegex(checkpoint.Violation, "--title"):
            self.apply()
        self.assertTrue((self.root / "changes/9001.toml").exists())
        self.repo.write("changes/9002.toml", fragment(9002, title="First"))
        self.repo.commit("Same title (Refs #9002)")
        self.assertEqual(checkpoint.plan(self.root, date="2026-12-18", refs=False)[0]["title"], "First")
        self.repo.write("changes/9002.toml", fragment(9002, title="Second"))
        self.repo.commit("Different title (Refs #9002)")
        info, _ = self.apply(title="Both", version="0.1.0")
        self.assertEqual((info["version"], info["status"], info["title"]), ("0.1.0", "Released", "Both"))
        notes = self.read("dailies/changelog.py")
        self.assertLess(notes.index("Beta9001"), notes.index("Alpha9002"))
        self.assertIn('issues={"Beta9001": 9001, "Alpha9002": 9002}', notes)
        self.assertEqual(list((self.root / "changes").iterdir()), [self.root / "changes/README.md"])

    def test_missing_fragment_for_a_cited_issue_writes_nothing(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.write("dailies/code.py", "x = 2\n")
        self.repo.commit("Both (Refs #9001 and #9002)")
        self.repo.write("dailies/code.py", "x = 3\n")
        self.repo.commit("Also troylar/dailies#9003")
        before = self.repo.git("status", "--porcelain")
        with self.assertRaisesRegex(checkpoint.Violation, "#9002, #9003 .* no fragment"):
            self.apply()
        self.assertEqual(self.repo.git("status", "--porcelain"), before)
        self.repo.write("changes/9002.toml", internal(9002))
        self.repo.write("changes/9003.toml", internal(9003))
        self.apply()

    def test_nothing_to_release(self):
        with self.assertRaisesRegex(checkpoint.Violation, "nothing to release"):
            self.apply()
        self.repo.write("changes/9001.toml", internal(9001))
        with self.assertRaisesRegex(checkpoint.Violation, "only internal fragments"):
            self.apply()
        self.repo.write("changes/9002.toml", "title = ")
        with self.assertRaisesRegex(checkpoint.Violation, "Fix the fragments first"):
            self.apply()

    def test_second_apply_is_refused_and_failures_are_reported(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")

        def broken(root):
            raise checkpoint.Violation("generator failed")

        with self.assertRaisesRegex(checkpoint.Violation, "generator failed"):
            self.apply(run=broken)
        self.assertTrue((self.root / "changes/9001.toml").exists())
        self.repo.git("checkout", "--", ".")
        self.repo.git("clean", "-fdq", "changes/")
        self.assertEqual(self.repo.git("status", "--porcelain"), "")
        self.apply()
        self.repo.commit("Checkpoint (Refs #9001)")
        with self.assertRaisesRegex(checkpoint.Violation, "nothing to release"):
            self.apply()
        self.assertIn('version = "0.1.0.dev2"', self.read("pyproject.toml"))

    def test_existing_link_labels(self):
        same = fragment(1, label="Alph", link='["Read alpha", "web.md#alpha"]').replace("Alph1", "Alpha")
        self.repo.write("changes/1.toml", same)
        self.apply(refs=False)
        self.assertEqual(self.read("tools/updates.py"), UPDATES)
        self.repo.git("checkout", "--", ".")
        self.repo.write("changes/1.toml", same.replace("Read alpha", "Different"))
        with self.assertRaisesRegex(checkpoint.Violation, "different link"):
            self.apply(refs=False)
        long = same.replace("Alpha", "Wide").replace("Read alpha", "R" * 80)
        self.repo.write("changes/1.toml", long)
        self.apply(refs=False)
        self.assertIn('"Wide": (\n            "' + "R" * 80, self.read("tools/updates.py"))
        self.repo.git("checkout", "--", ".")
        self.repo.write(
            "tools/updates.py",
            UPDATES.replace(
                '"Alpha": ("Read alpha", "web.md#alpha"),',
                '"Alpha": (\n            "Read alpha",\n            "web.md#alpha",\n        ),',
            ),
        )
        self.repo.write("changes/1.toml", same)
        wrapped = self.read("tools/updates.py")
        self.apply(refs=False)
        self.assertEqual(self.read("tools/updates.py"), wrapped)

    def test_files_that_cannot_be_edited_are_reported(self):
        self.repo.write("changes/1.toml", fragment(1))
        for path, text in (
            ("dailies/assistants.py", "x = 1\n"),
            ("tools/updates.py", "x = 1\n"),
            ("pyproject.toml", "[project]\n"),
            ("dailies/__init__.py", "x = 1\n"),
        ):
            original = self.read(path)
            self.repo.write(path, text)
            with self.assertRaises((checkpoint.Violation, AttributeError)):
                self.apply(refs=False)
            self.repo.write(path, original)

    def test_history_before_fragments_is_not_required_to_have_them(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old = Repo(tmp.name)
        for path, text in FILES.items():
            old.write(path, text)
        old.commit("Early work (Refs #1)")
        old.write("dailies/code.py", "x = 2\n")
        old.commit("Another (Refs #500)")
        old.write("changes/README.md", "Readme\n")
        old.write("changes/7.toml", fragment(7))
        old.commit("Introduce fragments (Refs #7)")
        old.write("dailies/code.py", "x = 3\n")
        old.commit("Later (Refs #8)")
        self.assertEqual(checkpoint.missing_issues(old.root, {7}), [8])
        old.git("checkout", "-q", "--orphan", "fresh")
        old.git("rm", "-rfq", "changes")
        old.commit("Fresh (Refs #2)")
        old.write("dailies/code.py", "x = 5\n")
        old.commit("Fresh work (Refs #3)")
        self.assertEqual(checkpoint.missing_issues(old.root, set()), [3])
        old.write("pyproject.toml", FILES["pyproject.toml"].replace("dev1", "dev5"))
        old.write("changes/README.md", "x")
        old.commit("Bump and README (Refs #4)")
        old.write("dailies/code.py", "x = 4\n")
        old.commit("After (Refs #5)")
        self.assertEqual(checkpoint.missing_issues(old.root, set()), [5])
        bare = Repo(tempfile.mkdtemp(dir=tmp.name))
        bare.write("dailies/code.py", "x = 1\n")
        bare.commit("No version yet (Refs #6)")
        self.assertEqual(checkpoint.missing_issues(bare.root, set()), [6])

    def test_generators_failures_are_reported(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaisesRegex(checkpoint.Violation, "tools.reference failed"),
        ):
            checkpoint.generate(tmp)

    def test_git_failures_are_usage_errors(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(checkpoint.Usage, "git log"):
            checkpoint.missing_issues(tmp, set())
        with patch("subprocess.run", side_effect=FileNotFoundError("git")):
            with self.assertRaisesRegex(checkpoint.Usage, "not available"):
                checkpoint.git(self.root, "status")


class GuardTests(Base):
    def test_a_feature_with_one_fragment_passes(self):
        head = self.branch(
            "feature",
            {
                "dailies/code.py": "x = 2\n",
                "docs/web.md": FILES["docs/web.md"] + "More.\n",
                "changes/9001.toml": fragment(9001),
            },
        )
        self.assertEqual(self.check(head), ("feature", []))

    def test_each_generated_file_is_protected(self):
        edits = {
            "pyproject.toml": FILES["pyproject.toml"].replace("dev1", "dev2"),
            "dailies/__init__.py": FILES["dailies/__init__.py"].replace("dev1", "dev2"),
            "SKILL.md": SKILL.replace("dev1", "dev2"),
            "dailies/SKILL.md": SKILL.replace("dev1", "dev2"),
            "dailies/opencode.ts": FILES["dailies/opencode.ts"].replace("x = 1", "x = 2"),
            "dailies/assistants.py": FILES["dailies/assistants.py"].replace(OLD, "b" * 64),
            "dailies/integrations.py": FILES["dailies/integrations.py"].replace(OLD, "b" * 64),
            "dailies/changelog.py": FILES["dailies/changelog.py"].replace("First", "Second"),
            "tools/updates.py": UPDATES.replace("Read alpha", "Read more"),
            "docs/features.md": FILES["docs/features.md"].replace("dev1", "dev2"),
            "docs/images/web.png": "other",
            "docs/images/empty.png": "other",
            "docs/images/new.png": "other",
            "tools/screens.json": '{ "web": {}, "empty": {}, "new": {} }\n',
            "CHANGELOG.md": "new\n",
            "docs/changelog.md": "new\n",
            "docs/commands.md": "new\n",
            "dailies/static/releases.json": "[1]\n",
        }
        self.assertEqual(
            set(edits),
            set(FILES)
            - {
                "dailies/code.py",
                "docs/web.md",
                "opencode.ts",
                "mkdocs.yml",
                "docs/images/banner.svg",
                "docs/images/handoff-preview.png",
            },
        )
        for index, (path, text) in enumerate(edits.items()):
            head = self.branch(f"b{index}", {path: text, "changes/9001.toml": fragment(9001)})
            kind, violations = self.check(head)
            self.assertEqual(kind, "checkpoint", path)
            self.assertTrue(any(v.startswith(path) for v in violations), (path, violations))
            self.repo.git("checkout", "-q", "main")

    def test_deleting_a_generated_file_is_protected(self):
        head = self.branch("gone", {"CHANGELOG.md": None, "changes/9001.toml": fragment(9001)})
        self.assertEqual(self.check(head)[0], "checkpoint")

    def test_prose_in_the_root_skill_is_allowed_and_the_bundle_is_generated(self):
        prose = SKILL.replace("Prose.", "Better prose.")
        head = self.branch(
            "prose",
            {
                "SKILL.md": prose,
                "dailies/changelog.py": FILES["dailies/changelog.py"].replace("return 1", "return 2"),
                "changes/9001.toml": internal(9001),
            },
        )
        self.assertEqual(self.check(head), ("feature", []))
        self.repo.git("checkout", "-q", "main")
        head = self.branch("bundle", {"dailies/SKILL.md": prose, "changes/9001.toml": internal(9001)})
        kind, violations = self.check(head)
        self.assertEqual(kind, "checkpoint")
        self.assertTrue(any(v.startswith("dailies/SKILL.md") for v in violations), violations)

    def test_a_checkpoint_after_a_skill_prose_change_carries_the_new_prose(self):
        prose = SKILL.replace("Prose.", "Better prose.")
        self.repo.git("checkout", "-q", "-b", "feature")
        self.repo.write("SKILL.md", prose)
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Prose (Refs #9001)")
        self.assertEqual(self.check(self.repo.sha()), ("feature", []))
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--ff-only", "feature")
        self.base = self.repo.sha()
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        self.assertIn("Better prose.", (self.root / "dailies/SKILL.md").read_text())
        head = self.repo.commit("Checkpoint (Refs #9001)")
        self.assertEqual(self.check(head), ("checkpoint", []))
        self.repo.git("checkout", "-q", "main")
        self.repo.git("checkout", "-q", "-b", "cp2")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        self.repo.write(
            "dailies/SKILL.md", (self.root / "dailies/SKILL.md").read_text().replace("Better", "Worse")
        )
        head = self.repo.commit("Checkpoint (Refs #9001)")
        self.assertIn("dailies/SKILL.md: differs from the output", "\n".join(self.check(head)[1]))

    def test_fragment_rules(self):
        cases = {
            "none": ({"dailies/code.py": "x = 2\n"}, "add a fragment"),
            "malformed": ({"changes/9001.toml": 'title = "x"\n'}, "add at least one"),
            "name": ({"changes/notes.txt": "x"}, "only add new fragments"),
            "badname": ({"changes/Bad.toml": internal(9001)}, "only add new fragments"),
            "readme": ({"changes/README.md": "Changed.\n"}, "add a fragment"),
        }
        for name, (files, expected) in cases.items():
            head = self.branch(name, files)
            kind, violations = self.check(head)
            self.assertEqual(kind, "feature", name)
            self.assertIn(expected, "\n".join(violations), name)
            self.repo.git("checkout", "-q", "main")

    def test_existing_fragments_belong_to_their_pull_requests(self):
        self.repo.write("changes/5.toml", internal(5))
        self.repo.commit("Pending (Refs #5)")
        self.base = self.repo.sha()
        for name, files in {
            "edit": {"changes/5.toml": internal(5, reason="Changed.")},
            "drop": {"changes/5.toml": None},
        }.items():
            head = self.branch(name, {**files, "changes/6.toml": internal(6)})
            kind, violations = self.check(head)
            self.assertIn("only add new fragments", "\n".join(violations), name)
            self.repo.git("checkout", "-q", "main")
        head = self.branch(
            "clash",
            {"changes/6.toml": fragment(6, label="Alph", link=ALPHA).replace("Alph6", "Alpha")},
            message="Work (Refs #6)",
        )
        self.assertEqual(self.check(head), ("feature", []))
        self.repo.write("changes/7.toml", fragment(7, label="Alph", link=ALPHA).replace("Alph7", "Alpha"))
        head = self.repo.commit("Duplicate label (Refs #7)")
        self.assertIn("used by 6.toml, 7.toml", "\n".join(self.check(head)[1]))

    def checkpoint(self, name="cp", tweak=None):
        self.repo.git("checkout", "-q", "main")
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        self.base = self.repo.sha()
        self.repo.git("checkout", "-q", "-b", name)
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        if tweak:
            tweak()
        self.repo.commit("Checkpoint (Refs #9001)")
        return self.repo.sha()

    def test_a_reproducible_checkpoint_passes(self):
        def screens():
            self.screens["a"] = source("a")
            self.publish(web=png("refreshed"))

        head = self.checkpoint(tweak=screens)
        self.assertEqual(self.check(head), ("checkpoint", []))

    def test_a_checkpoint_cannot_change_a_png_the_generator_never_writes(self):
        for path in ("docs/images/handoff-preview.png", "docs/images/unrelated.png"):
            with self.subTest(path=path):
                head = self.checkpoint(name=path[12:-4], tweak=lambda path=path: self.repo.write(path, ""))
                kind, violations = self.check(head)
                self.assertEqual(kind, "checkpoint")
                self.assertTrue(any(v.startswith(path) for v in violations), violations)

    def test_a_checkpoint_may_add_a_newly_registered_capture(self):
        def screens():
            self.screens["fresh"] = source("fresh")
            self.publish()

        self.assertEqual(self.check(self.checkpoint(tweak=screens)), ("checkpoint", []))

    def screen_problems(self, tweak):
        self.cases = getattr(self, "cases", 0) + 1
        kind, violations = self.check(self.checkpoint(name=f"cp{self.cases}", tweak=tweak))
        self.assertEqual(kind, "checkpoint")
        return violations

    def test_a_manifest_entry_cannot_authorize_an_image_the_generator_does_not_publish(self):
        def screens():
            self.publish(**{"handoff-preview": b""})

        violations = self.screen_problems(screens)
        self.assertTrue(
            any(v.startswith("tools/screens.json: lists 'handoff-preview'") for v in violations), violations
        )

    def test_a_registered_screenshot_must_be_a_complete_png(self):
        good = png("web")
        broken = {
            "empty bytes": b"",
            "wrong signature": b"x" + good[1:],
            "truncated": good[:-5],
            "bad checksum": good[:-5] + b"\0" + good[-4:],
            "trailing bytes": good + b"junk",
            "no end": good[:-12],
            "no data": good[:33] + good[-12:],
            "short scanline": short_scanline_png(),
            "undefined filter byte": filter_png(5),
        }
        for label, data in broken.items():
            with self.subTest(label):
                violations = self.screen_problems(lambda data=data: self.publish(web=data))
                self.assertTrue(any(v.startswith("docs/images/web.png: ") for v in violations), violations)

    def test_the_png_check_agrees_with_a_real_decoder(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        samples = [png("web"), short_scanline_png(), filter_png(5), filter_png(0), filter_png(4)]
        for data in samples:
            try:
                Image.open(io.BytesIO(data)).load()
                decodes = True
            except Exception:
                decodes = False
            with self.subTest(data[:0] or len(data), decodes=decodes):
                self.assertEqual(checkpoint.valid_png(data), decodes)

    def screen_feature(self, name, *, png_too=True):
        """A feature branch whose generator registers a screen the manifests do not list yet."""
        files = {"tools/registered.txt": name, "changes/9001.toml": fragment(9001)}
        if png_too:
            files[f"docs/images/{name}.png"] = png(name)
        return self.branch(f"shot-{name}-{png_too}", files)

    def check_registered(self, head):
        def listed(folder):
            extra = Path(folder, "tools/registered.txt")
            return dict(self.screens) | ({extra.read_text(): source("x")} if extra.exists() else {})

        with patch.object(checkpoint, "expected_screens", side_effect=listed):
            return checkpoint.check_pr(self.root, self.base, head, run=stub)

    def test_a_feature_cannot_add_a_screenshot_before_its_first_checkpoint(self):
        kind, violations = self.check_registered(self.screen_feature("fresh"))
        self.assertEqual(kind, "checkpoint")
        self.assertTrue(any(v.startswith("docs/images/fresh.png") for v in violations), violations)
        self.repo.git("checkout", "-q", "main")
        self.assertEqual(
            self.check_registered(self.screen_feature("fresh", png_too=False)), ("feature", [])
        )

    def test_a_feature_may_still_add_a_handbook_png_beside_a_new_screen(self):
        head = self.branch(
            "both",
            {
                "tools/registered.txt": "fresh",
                "docs/images/diagram.png": "handbook",
                "changes/9001.toml": fragment(9001),
            },
        )
        self.assertEqual(self.check_registered(head), ("feature", []))

    def test_an_unlisted_png_cannot_be_classified_without_the_generator_inventory(self):
        head = self.branch("blind", {"docs/images/diagram.png": "x", "changes/9001.toml": fragment(9001)})
        with patch.object(checkpoint, "expected_screens", side_effect=checkpoint.Violation("no listing")):
            kind, violations = checkpoint.check_pr(self.root, self.base, head, run=stub)
        self.assertEqual(kind, "feature")
        self.assertTrue(
            any(v.startswith("docs/images/diagram.png: cannot tell") for v in violations), violations
        )

    def test_a_manifest_must_match_the_generator_and_its_images(self):
        cases = {
            "source": (
                lambda: self.repo.write(
                    "tools/screens.json",
                    manifest({n: png(n) for n in SCREENS}, {n: "0" * 64 for n in SCREENS}),
                ),
                "does not match the generator",
            ),
            "image": (
                lambda: self.repo.write("docs/images/web.png", png("other")),
                "differs from the image fingerprint",
            ),
            "missing": (lambda: (self.root / "docs/images/new.png").unlink(), "file is missing"),
            "unreadable": (
                lambda: self.repo.write("tools/screens.json", "["),
                "readable screenshot manifest",
            ),
            "unlisted": (
                lambda: self.repo.write("tools/screens.json", "{}\n"),
                "the entry for 'empty' does not match",
            ),
        }
        for label, (tweak, expected) in cases.items():
            with self.subTest(label):
                violations = self.screen_problems(tweak)
                self.assertIn(expected, "\n".join(violations))

    def test_the_base_generator_must_list_its_screens(self):
        self.repo.git("checkout", "-q", "main")
        self.repo.write("changes/9001.toml", fragment(9001))
        self.base = self.repo.commit("Fragment (Refs #9001)")
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        head = self.repo.commit("Checkpoint (Refs #9001)")
        kind, violations = checkpoint.check_pr(self.root, self.base, head, run=stub)
        self.assertEqual(kind, "checkpoint")
        self.assertTrue(any("cannot list its screenshots" in v for v in violations), violations)

    def test_png_validation_rejects_a_bad_header_and_a_bad_data_stream(self):
        def build(header, data):
            def chunk(kind, body):
                return (
                    struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
                )

            return (
                b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", data) + chunk(b"IEND", b"")
            )

        header, data = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0), zlib.compress(b"\0abc")
        self.assertTrue(checkpoint.valid_png(build(header, data)))
        self.assertFalse(checkpoint.valid_png(build(header[:-1], data)))
        self.assertFalse(checkpoint.valid_png(build(struct.pack(">IIBBBBB", 0, 1, 8, 2, 0, 0, 0), data)))
        self.assertFalse(checkpoint.valid_png(build(header, b"not zlib data")))
        self.assertFalse(checkpoint.valid_png(build(header, data[:-4])))

    def test_png_validation_requires_every_declared_scanline(self):
        def build(header, data):
            def chunk(kind, body):
                return (
                    struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
                )

            return (
                b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", data) + chunk(b"IEND", b"")
            )

        rgb = struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)
        self.assertTrue(checkpoint.valid_png(build(rgb, zlib.compress(b"\0" + b"x" * 6))))
        self.assertFalse(checkpoint.valid_png(build(rgb, zlib.compress(b"\0x"))))
        self.assertFalse(checkpoint.valid_png(build(rgb, zlib.compress(b"\0" + b"x" * 7))))
        packed = struct.pack(">IIBBBBB", 3, 2, 1, 0, 0, 0, 0)
        self.assertTrue(checkpoint.valid_png(build(packed, zlib.compress(b"\0\xe0" * 2))))
        interlaced = struct.pack(">IIBBBBB", 3, 3, 8, 0, 0, 0, 1)
        self.assertEqual(sum(checkpoint.scanlines(interlaced)), 15)
        self.assertTrue(checkpoint.valid_png(build(interlaced, zlib.compress(b"\0" * 15))))
        self.assertFalse(checkpoint.valid_png(build(interlaced, zlib.compress(b"\0" * 14))))
        for odd in (
            struct.pack(">IIBBBBB", 1, 1, 8, 5, 0, 0, 0),
            struct.pack(">IIBBBBB", 1, 1, 7, 2, 0, 0, 0),
            struct.pack(">IIBBBBB", 1, 1, 8, 2, 1, 0, 0),
            struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 2),
        ):
            self.assertIsNone(checkpoint.scanlines(odd))
            self.assertFalse(checkpoint.valid_png(build(odd, zlib.compress(b"\0abc"))))
        pixels = {
            "an undefined filter byte": (rgb, b"\5" + b"x" * 6),
            "a filter byte past the first scanline": (
                struct.pack(">IIBBBBB", 1, 2, 8, 0, 0, 0, 0),
                b"\0x\x09x",
            ),
            "one-bit RGB": (struct.pack(">IIBBBBB", 1, 1, 1, 2, 0, 0, 0), b"\0\0"),
            "sixteen-bit palette": (struct.pack(">IIBBBBB", 1, 1, 16, 3, 0, 0, 0), b"\0\0\0"),
            "an enormous image": (struct.pack(">IIBBBBB", 1 << 20, 1 << 20, 8, 2, 0, 0, 0), b"\0"),
        }
        for label, (header, raw) in pixels.items():
            with self.subTest(label):
                self.assertFalse(checkpoint.valid_png(build(header, zlib.compress(raw))))
        self.assertFalse(
            checkpoint.valid_png(
                build(struct.pack(">IIBBBBB", 1, 1, 8, 3, 0, 0, 0), zlib.compress(b"\0\0"))
            )
        )

    def test_the_real_generator_lists_screens_as_a_clean_json_document(self):
        listed = checkpoint.expected_screens(ROOT)
        self.assertTrue(listed)
        for name, digest in listed.items():
            self.assertRegex(digest, r"^[0-9a-f]{64}$", name)
        done = subprocess.run(
            [sys.executable, "-B", "-m", "tools.screens", "--sources"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), listed)

    def test_listing_screens_reports_pages_without_a_browser_or_stdout_noise(self):
        from tools import screens

        pages = {"alpha": "<p>one</p>", "beta": "<p>two</p>"}

        def prepare():
            print("Published report")
            return dict(pages), {}

        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["screens", "--sources"]),
            patch.object(screens, "prepare", prepare),
            patch.object(screens, "derive"),
            patch.object(screens, "capture") as capture,
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            screens.main()
        capture.assert_not_called()
        self.assertEqual(
            json.loads(out.getvalue()),
            {name: hashlib.sha256(text.encode()).hexdigest() for name, text in pages.items()},
        )
        self.assertIn("Published report", err.getvalue())

    def test_listing_and_refreshing_screens_are_mutually_exclusive(self):
        from tools import screens

        err = io.StringIO()
        with (
            patch.object(sys, "argv", ["screens", "--sources", "--refresh"]),
            patch.object(screens, "prepare") as prepare,
            patch.object(screens, "capture") as capture,
            contextlib.redirect_stderr(err),
            self.assertRaises(SystemExit) as stopped,
        ):
            screens.main()
        self.assertEqual(stopped.exception.code, 2)
        prepare.assert_not_called()
        capture.assert_not_called()
        self.assertIn("cannot be combined", err.getvalue())

    def test_an_unreadable_listing_is_a_violation(self):
        for output in ("", "not json\n", "[1]\n", '{"a": 1}\n'):
            done = subprocess.CompletedProcess([], 0, stdout=output, stderr="")
            with self.subTest(output), patch("subprocess.run", return_value=done):
                with self.assertRaisesRegex(checkpoint.Violation, "JSON object of source hashes"):
                    checkpoint.expected_screens(self.root)

    def test_an_unreadable_inventory_registers_nothing(self):
        for text in (b"{", b"\xff", b"[1]", b"7"):
            with self.subTest(text=text):
                self.repo.git("checkout", "-q", "-B", "bad", self.base)
                self.repo.write("tools/screens.json", text.decode("latin-1"))
                head = self.repo.commit("Bad inventory (Refs #9001)")
                self.assertEqual(checkpoint.inventory(self.root, head), frozenset())

    def test_a_feature_may_change_a_handbook_png(self):
        head = self.branch(
            "png", {"docs/images/handoff-preview.png": "new", "changes/9001.toml": fragment(9001)}
        )
        self.assertEqual(self.check(head), ("feature", []))

    def test_a_merge_group_allows_distinct_fragments_and_rejects_a_shared_label(self):
        self.repo.git("checkout", "-q", "-b", "group", self.base)
        self.repo.write("changes/6.toml", fragment(6, label="Beta", link=ALPHA).replace("Beta6", "Beta"))
        self.repo.write("changes/7.toml", fragment(7, label="Gamma", link=ALPHA).replace("Gamma7", "Gamma"))
        head = self.repo.commit("Two features (Refs #6, Refs #7)")
        self.assertEqual(
            checkpoint.check_pr(self.root, self.base, head, run=stub, group=True), ("feature", [])
        )
        kind, violations = checkpoint.check_pr(self.root, self.base, head, run=stub)
        self.assertIn("one fragment per pull request", "\n".join(violations))
        self.repo.write("changes/7.toml", fragment(7, label="Beta", link=ALPHA).replace("Beta7", "Beta"))
        head = self.repo.commit("Same label (Refs #7)")
        kind, violations = checkpoint.check_pr(self.root, self.base, head, run=stub, group=True)
        self.assertIn("used by 6.toml, 7.toml", "\n".join(violations))

    def test_a_merge_group_checkpoint_must_replay_from_the_updated_target(self):
        head = self.checkpoint()
        self.repo.git("checkout", "-q", "main")
        self.repo.write("changes/6.toml", fragment(6))
        self.repo.commit("Feature lands first (Refs #6)")
        target = self.repo.sha()
        kind, violations = checkpoint.check_pr(self.root, target, head, run=stub, group=True)
        self.assertEqual(kind, "checkpoint")
        self.assertIn("target moved", "\n".join(violations))

    def test_the_group_flag_reaches_the_command_line(self):
        self.repo.git("checkout", "-q", "-b", "cli", self.base)
        self.repo.write("changes/6.toml", fragment(6, label="Beta", link=ALPHA).replace("Beta6", "Beta"))
        self.repo.write("changes/7.toml", fragment(7, label="Gamma", link=ALPHA).replace("Gamma7", "Gamma"))
        head = self.repo.commit("Two features (Refs #6, Refs #7)")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checkpoint.main(["check-pr", "--group", "--base", self.base, "--head", head])
        self.assertEqual(code, 0, err.getvalue())

    def test_a_checkpoint_must_match_what_apply_writes(self):
        head = self.checkpoint(tweak=lambda: self.repo.write("CHANGELOG.md", "tampered\n"))
        self.assertEqual(
            self.check(head)[1], ["CHANGELOG.md: differs from the output of the checkpoint command"]
        )

    def test_a_checkpoint_cannot_change_other_content(self):
        head = self.checkpoint(tweak=lambda: self.repo.write("dailies/code.py", "x = 9\n"))
        self.assertIn(
            "dailies/code.py: a checkpoint pull request cannot change", "\n".join(self.check(head)[1])
        )
        head = self.checkpoint(
            "prose",
            lambda: self.repo.write(
                "dailies/SKILL.md", self.repo.root.joinpath("dailies/SKILL.md").read_text() + "More.\n"
            ),
        )
        self.assertIn("dailies/SKILL.md: differs from the output", "\n".join(self.check(head)[1]))

    def test_a_checkpoint_must_bump_and_consume_every_fragment(self):
        def keep():
            self.repo.write("changes/9001.toml", fragment(9001))

        head = self.checkpoint("keep", keep)
        self.assertIn("deletes every pending fragment", "\n".join(self.check(head)[1]))
        self.repo.git("checkout", "-q", "main")
        self.base = self.branch("unbumped", {"changes/9001.toml": None}, message="Delete (Refs #9001)")
        self.repo.git("checkout", "-q", "main")
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        base = self.repo.sha()
        self.repo.git("checkout", "-q", "-b", "nobump")
        self.repo.write("CHANGELOG.md", "new\n")
        self.repo.write("changes/9001.toml", None) if False else (self.root / "changes/9001.toml").unlink()
        head = self.repo.commit("Delete (Refs #9001)")
        violations = self.check(head, base)[1]
        self.assertIn("must bump the version", "\n".join(violations))

    def test_a_checkpoint_that_cannot_be_reproduced_is_reported(self):
        head = self.checkpoint()
        self.repo.git("checkout", "-q", "main")
        head = self.branch(
            "badbase",
            {"pyproject.toml": FILES["pyproject.toml"].replace("dev1", "dev9"), "changes/9001.toml": None},
        )
        self.assertIn("cannot be reproduced", "\n".join(self.check(head)[1]))

    def test_head_entry_reads_the_first_release(self):
        self.assertEqual(
            checkpoint.head_entry(FILES["dailies/changelog.py"]),
            {"version": "0.1.0.dev1", "date": "2026-01-01", "title": "First"},
        )
        quoted = FILES["dailies/changelog.py"].replace(
            'title="First"', "title=(\n            'Say \"hi\"'\n        )"
        )
        self.assertEqual(checkpoint.head_entry(quoted)["title"], 'Say "hi"')
        for text in (
            "RELEASES = []\n",
            "RELEASES = [\n",
            "OTHER = 1\n",
            "RELEASES = [dict(version=V, date='d', title='t')]\n",
            "RELEASES = [dict(version=1, date='d', title='t')]\n",
            "RELEASES = [dict(date='d', title='t')]\n",
        ):
            with self.assertRaisesRegex(checkpoint.Violation, "first release entry"):
                checkpoint.head_entry(text)

    def test_revisions_must_be_full_shas(self):
        with self.assertRaisesRegex(checkpoint.Usage, "full git SHAs"):
            checkpoint.check_pr(self.root, "main", self.base)
        with self.assertRaisesRegex(checkpoint.Usage, "merge-base"):
            checkpoint.check_pr(self.root, "0" * 40, self.base)


class ReviewFindingTests(Base):
    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checkpoint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def uncovered_base(self, text):
        self.repo.write("changes/9001.toml", text)
        self.repo.commit("Both (Refs #9001 and #9002)")
        self.base = self.repo.sha()

    def make_checkpoint(self):
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub, refs=False)
        return self.repo.commit("Checkpoint (Refs #9001)")

    def test_checkpoint_ci_names_uncovered_history(self):
        self.uncovered_base(fragment(9001))
        with self.assertRaisesRegex(checkpoint.Violation, "#9002"):
            checkpoint.apply(self.root, date="2026-12-18", run=stub)
        head = self.make_checkpoint()
        violations = self.check(head)[1]
        self.assertEqual(len(violations), 1)
        self.assertIn("#9002", violations[0])
        self.assertIn("cannot be reproduced", violations[0])

    def test_fixes_count_toward_release_coverage(self):
        self.uncovered_base(fragment(9001, extra="fixes = [9002]\n"))
        feature = self.branch("two", {"changes/9003.toml": internal(9003)}, message="Work (Refs #9003)")
        self.assertEqual(self.check(feature), ("feature", []))
        self.repo.git("checkout", "-q", "main")
        head = self.make_checkpoint()
        self.assertEqual(self.check(head), ("checkpoint", []))
        self.repo.git("checkout", "-q", "main")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)

    def test_a_feature_fragment_must_cover_the_issues_its_own_commits_cite(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Earlier (Refs #9001)")
        self.base = self.repo.sha()
        other = self.branch("other", {"changes/9002.toml": fragment(9002)})
        kind, violations = self.check(other)
        self.assertEqual(kind, "feature")
        self.assertEqual(len(violations), 1)
        self.assertIn("cite #9001 but no fragment covers them", violations[0])
        self.repo.git("checkout", "-q", "main")
        for covered in (
            fragment(9002, extra="fixes = [9001]\n"),
            internal(9002).replace("[9002]", "[9001, 9002]"),
        ):
            with self.subTest(covered[:40]):
                head = self.branch(f"ok{len(covered)}", {"changes/9002.toml": covered})
                self.assertEqual(self.check(head), ("feature", []))
                self.repo.git("checkout", "-q", "main")

    def test_a_reused_label_with_another_link_fails_feature_ci(self):
        clash = fragment(9001, label="Alph", link='["Other", "web.md#other"]').replace("Alph9001", "Alpha")
        head = self.branch("clash", {"changes/9001.toml": clash})
        kind, violations = self.check(head)
        self.assertEqual(kind, "feature")
        self.assertEqual(len(violations), 1)
        self.assertIn("changes/9001.toml: label 'Alpha' already has a different link", violations[0])
        same = fragment(9001, label="Alph", link='["Read alpha", "web.md#alpha"]').replace(
            "Alph9001", "Alpha"
        )
        self.repo.git("checkout", "-q", "main")
        self.assertEqual(self.check(self.branch("same", {"changes/9001.toml": same})), ("feature", []))
        self.repo.git("checkout", "-q", "main")
        fresh = self.branch("fresh", {"changes/9002.toml": fragment(9002)}, message="Work (Refs #9002)")
        self.assertEqual(self.check(fresh), ("feature", []))

    def test_a_merged_invalid_fragment_can_be_repaired_or_removed(self):
        clash = fragment(9001, label="Alph", link='["Other", "web.md#other"]').replace("Alph9001", "Alpha")
        self.repo.write("changes/9001.toml", clash)
        self.repo.write("changes/9002.toml", fragment(9002))
        self.repo.write("changes/9003.toml", "title = ")
        self.repo.write("changes/9004.toml", fragment(9004).replace('label = "Alpha9004"', 'label = ["a"]'))
        self.repo.commit("Merged late (Refs #9001)")
        self.base = self.repo.sha()
        fixed = self.branch(
            "repair",
            {"changes/9001.toml": fragment(9001), "changes/9003.toml": None, "changes/9004.toml": None},
        )
        self.assertEqual(self.check(fixed), ("feature", []))
        self.repo.git("checkout", "-q", "main")
        sound = self.branch(
            "sound", {"changes/9002.toml": fragment(9002, title="Other"), "changes/9001.toml": None}
        )
        kind, violations = self.check(sound)
        self.assertIn("changes/9002.toml: only add new fragments", "\n".join(violations))

    def test_two_fragments_that_share_a_label_can_both_be_repaired(self):
        self.repo.write("changes/9001.toml", fragment(9001, label="Same").replace("Same9001", "Same"))
        self.repo.write("changes/9002.toml", fragment(9002, label="Same").replace("Same9002", "Same"))
        self.repo.commit("Merged late (Refs #9001)")
        self.base = self.repo.sha()
        head = self.branch("repair", {"changes/9002.toml": fragment(9002)})
        self.assertEqual(self.check(head), ("feature", []))

    def test_malformed_values_are_violations_not_tracebacks(self):
        bad = {
            "scalar": 'title = "Example"\nchange = 1\n',
            "labels": 'title = "Example"\n' + '[[change]]\nlabel = ["a"]\nissue = 9001\n' * 2,
        }
        for name, text in bad.items():
            head = self.branch(name, {"changes/9001.toml": text})
            code, out, err = self.run_main("check-pr", "--base", self.base, "--head", head, "--json")
            self.assertEqual(code, 1, name)
            self.assertEqual(json.loads(out)["result"], "fail", name)
            self.assertIn("changes/9001.toml:", err, name)
            self.assertNotIn("Traceback", err, name)
            self.repo.git("checkout", "-q", "main")

    def test_dates_and_versions_are_checked_before_anything_is_written(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        for args, code in (
            (("--date", "2026-02-31"), 2),
            (("--date", "2026-12-18", "--version", "0.02.0"), 1),
            (("--date", "2026-12-18", "--version", "1.0.00"), 1),
            (("--date", "2026-12-18", "--version", "1.0.0.dev01"), 1),
        ):
            for command in ("preview", "apply"):
                result = self.run_main(command, *args)
                self.assertEqual(result[0], code, (command, args))
            self.assertEqual(self.repo.git("status", "--porcelain"), "")
            self.assertIn('version = "0.1.0.dev1"', (self.root / "pyproject.toml").read_text())
        with self.assertRaisesRegex(checkpoint.Violation, "not a calendar date"):
            checkpoint.plan(self.root, date="2026-13-01")


class ReviewRoundThreeTests(Base):
    """Regression tests for the review of 3edc739."""

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checkpoint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_quotes_follow_ruff_format(self):
        cases = {
            'Open the "What’s new" panel.': """'Open the "What’s new" panel.'""",
            "It's here": '"It\'s here"',
            "Say \"a\" and 'b'": '"Say \\"a\\" and \'b\'"',
            'One "quote" and it\'s': """'One "quote" and it\\'s'""",
            'Back\\slash "q"': """'Back\\\\slash "q"'""",
            "Tab\there": '"Tab\\there"',
        }
        for text, literal in cases.items():
            self.assertEqual(checkpoint.quote(text), literal, text)
            self.assertEqual(ast.literal_eval(literal), text)
        self.assertEqual(checkpoint.width("ab界"), 4)
        wide = checkpoint.link_text("界" * 45, "Read", "web.md#a")
        self.assertTrue(wide.endswith('(\n            "Read",\n            "web.md#a",\n        ),\n'))

    def test_a_checkpoint_with_straight_quotes_replays(self):
        quoted = (
            "title = 'Open the \"What’s new\" panel'\n\n[[change]]\nlabel = 'The \"new\" label'\n"
            'issue = 9001\ntext = \'Open the "What’s new" panel.\'\ncommand = "dailies web"\n'
            'link = [\'Read "web"\', "web.md#new"]\n'
        )
        self.repo.write("changes/9001.toml", quoted)
        self.repo.commit("Fragment (Refs #9001)")
        self.base = self.repo.sha()
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        notes = (self.root / "dailies/changelog.py").read_text()
        self.assertIn("""        title='Open the "What’s new" panel',\n""", notes)
        self.assertIn("""        issues={'The "new" label': 9001},\n""", notes)
        self.assertIn("""                'Open the "What’s new" panel.',\n""", notes)
        links = (self.root / "tools/updates.py").read_text()
        self.assertIn("""        'The "new" label': ('Read "web"', "web.md#new"),\n""", links)
        head = self.repo.commit("Checkpoint (Refs #9001)")
        self.assertEqual(self.check(head), ("checkpoint", []))

    def merged_checkpoint(self, how):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        self.repo.commit("Checkpoint (Refs #9001)")
        self.repo.git("checkout", "-q", "main")
        if how == "merge":
            self.repo.write("changes/9003.toml", internal(9003))
            self.repo.commit("Feature merged while the checkpoint was open (Refs #9003)")
            self.repo.git("merge", "-q", "--no-ff", "cp", "-m", "Merge checkpoint (Refs #9001)")
        elif how == "squash":
            self.repo.git("merge", "-q", "--squash", "cp")
            self.repo.commit("Checkpoint (#10) (Refs #9001)")
        else:
            self.repo.git("merge", "-q", "--ff-only", "cp")

    def test_a_merged_checkpoint_releases_the_references_it_repeats(self):
        for how, pending in (("merge", {9003}), ("squash", set()), ("ff", set())):
            with self.subTest(how):
                self.setUp()
                self.merged_checkpoint(how)
                self.assertEqual(checkpoint.missing_issues(self.root, set()), sorted(pending))
                self.assertEqual(checkpoint.missing_issues(self.root, pending), [])
                self.repo.write("dailies/code.py", "x = 7\n")
                self.repo.write("changes/9004.toml", fragment(9004))
                self.repo.commit("Later feature (Refs #9004, #9005)")
                self.assertEqual(checkpoint.missing_issues(self.root, pending | {9004}), [9005])
                with self.assertRaisesRegex(checkpoint.Violation, r"cite #9005 but"):
                    checkpoint.apply(self.root, date="2026-12-19", run=stub, title="T")

    def test_malformed_link_arrays_are_reported_not_raised(self):
        for size, link in (("one", '["web.md#a"]'), ("three", '["Read", "web.md#a", "x"]')):
            bad = fragment(9001, link=link)
            head = self.branch(size, {"changes/9001.toml": bad})
            code, out, err = self.run_main("check-pr", "--base", self.base, "--head", head, "--json")
            self.assertEqual(code, 1, size)
            self.assertEqual(json.loads(out)["result"], "fail", size)
            self.assertIn('changes/9001.toml: change 1: link must be ["action text"', err)
            self.repo.git("checkout", "-q", "main")
            self.repo.write("changes/9001.toml", bad)
            self.repo.commit("Merged late (Refs #9001)")
            base = self.repo.sha()
            self.repo.git("checkout", "-q", "-b", f"repair-{size}")
            self.repo.write("changes/9001.toml", fragment(9001))
            repair = self.repo.commit("Repair (Refs #9001)")
            self.assertEqual(self.check(repair, base), ("feature", []), size)
            self.repo.git("checkout", "-q", "main")
            self.repo.git("rm", "-q", "changes/9001.toml")
            self.repo.commit("Reset (Refs #9001)")
        self.assertEqual(checkpoint.existing_links("links = 5\n"), {})
        self.assertEqual(checkpoint.existing_links("links = {\n"), {})
        self.assertEqual(checkpoint.existing_links("x = 1\n"), {})

    def test_screenshots_refresh_before_fragments_are_consumed(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        order = []

        def broken(root):
            order.append("screens")
            self.assertTrue((Path(root) / "changes/9001.toml").exists())
            self.assertIn("0.1.0.dev2", (Path(root) / "CHANGELOG.md").read_text())
            raise checkpoint.Violation("python -m tools.screens --refresh failed")

        with self.assertRaisesRegex(checkpoint.Violation, "screens --refresh failed"):
            checkpoint.apply(self.root, date="2026-12-18", run=stub, screens=broken)
        self.assertEqual(order, ["screens"])
        self.assertTrue((self.root / "changes/9001.toml").exists())
        self.repo.git("checkout", "--", ".")
        self.assertEqual(self.repo.git("status", "--porcelain"), "")
        checkpoint.apply(self.root, date="2026-12-18", run=stub, screens=order.append)
        self.assertEqual(order, ["screens", self.root])
        self.assertFalse((self.root / "changes/9001.toml").exists())
        with (
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaisesRegex(checkpoint.Violation, "tools.screens --refresh failed"),
        ):
            checkpoint.capture(tmp)

    def test_plugin_source_changes_reach_the_bundle_only_at_a_checkpoint(self):
        source = "export const x = 2\n"
        head = self.branch("plugin", {"opencode.ts": source, "changes/9001.toml": fragment(9001)})
        self.assertEqual(self.check(head), ("feature", []))
        self.assertEqual((self.root / "dailies/opencode.ts").read_text(), FILES["dailies/opencode.ts"])
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--ff-only", "plugin")
        self.base = self.repo.sha()
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        bundled = (self.root / "dailies/opencode.ts").read_text()
        self.assertEqual(bundled, checkpoint.bundle("0.1.0.dev2", source))
        digest = hashlib.sha256(bundled.encode()).hexdigest()
        self.assertIn(
            f'PLUGIN_VERSIONS = {{\n    "{digest}": "0.1.0.dev2",\n    "{OLD}": "0.1.0.dev1",\n',
            (self.root / "dailies/integrations.py").read_text(),
        )
        head = self.repo.commit("Checkpoint (Refs #9001)")
        self.assertEqual(self.check(head), ("checkpoint", []))


class ReviewRoundFourTests(Base):
    """Regression tests for the review of db45515."""

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checkpoint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_a_long_fixes_list_is_wrapped_like_ruff_and_replays(self):
        fixes = list(range(9002, 9026))
        self.repo.write("changes/9001.toml", fragment(9001, extra=f"fixes = {fixes}\n"))
        self.repo.commit("Fragment (Refs #9001)")
        self.base = self.repo.sha()
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        notes = (self.root / "dailies/changelog.py").read_text()
        items = "".join(f"                {n},\n" for n in fixes)
        self.assertIn(
            '        fixes={\n            "Alpha9001": [\n' + items + "            ],\n        },\n", notes
        )
        first = checkpoint.assigned(notes, "RELEASES").elts[0]
        found = {k.arg: ast.literal_eval(k.value) for k in first.keywords if k.arg == "fixes"}
        self.assertEqual(found, {"fixes": {"Alpha9001": fixes}})
        head = self.repo.commit("Checkpoint (Refs #9001)")
        self.assertEqual(self.check(head), ("checkpoint", []))

    def test_a_fixes_row_wraps_only_past_the_line_length(self):
        for size, wrapped in ((87, False), (88, True)):
            change = {"label": "a" * size, "issue": 1, "text": "T.", "command": "d", "fixes": [10]}
            text = checkpoint.entry_text("1.0.0", "2026-12-18", "Released", "T", [change])
            row = f'            "{"a" * size}": [10],\n'
            self.assertEqual(checkpoint.width(row) - 1, 108 if not wrapped else 109)
            self.assertEqual(row in text, not wrapped, size)
            self.assertEqual(
                f'"{"a" * size}": [\n                10,\n            ],\n' in text, wrapped, size
            )

    def test_invalid_utf8_is_reported_and_can_be_repaired(self):
        raw = internal(9001, reason="Caf\u00e9").encode("latin-1")
        self.repo.git("checkout", "-q", "-b", "bad", self.base)
        (self.root / "changes/9001.toml").write_bytes(raw)
        head = self.repo.commit("Bad bytes (Refs #9001)")
        expected = f"changes/9001.toml: not valid UTF-8. Byte {raw.index(0xE9)} is 0xe9"
        code, out, err = self.run_main("check-pr", "--base", self.base, "--head", head, "--json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["violations"], [expected])
        self.assertIn(expected, err)
        code, out, err = self.run_main("apply", "--date", "2026-12-18", "--no-screens")
        self.assertEqual((code, out), (1, ""))
        self.assertIn(expected, err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.repo.git("status", "--porcelain"), "")
        self.assertEqual((self.root / "pyproject.toml").read_text(), FILES["pyproject.toml"])
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--ff-only", "bad")
        self.base = self.repo.sha()
        fixed = self.branch("repair", {"changes/9001.toml": internal(9001, reason="Caf\u00e9")})
        self.assertEqual(self.check(fixed), ("feature", []))

    def test_new_links_must_reach_a_section_of_the_candidate_handbook(self):
        absent = fragment(9001, link='["Read", "not-a-dailies-guide-page.md#overview"]')
        missing = "changes/9001.toml: label 'Alpha9001': link target 'not-a-dailies-guide-page.md'"
        head = self.branch("absent", {"changes/9001.toml": absent})
        code, out, err = self.run_main("check-pr", "--base", self.base, "--head", head, "--json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["violations"], [missing + " is not a page under docs/"])
        self.assertIn(missing, err)
        cases = {
            "web.md#overview": "'web.md' has no section #overview",
            "../README.md#x": "'../README.md' is not a page",
            "./web.md#it": "'./web.md' is not a page",
            "images/web.png#x": "'images/web.png' is not a page",
        }
        for target, problem in cases.items():
            self.repo.git("checkout", "-q", "main")
            text = fragment(9001, link=f'["Read", "{target}"]')
            violations = self.check(self.branch(f"t{len(target)}", {"changes/9001.toml": text}))[1]
            self.assertEqual(len(violations), 1, target)
            self.assertIn(problem, violations[0], target)
        self.repo.git("checkout", "-q", "main")
        added = self.branch(
            "added",
            {
                "docs/guide.md": "# Guide\n\n## Overview\n",
                "changes/9001.toml": fragment(9001, link='["Read", "guide.md#overview"]'),
            },
        )
        self.assertEqual(self.check(added), ("feature", []))
        self.repo.git("checkout", "-q", "main")
        self.repo.write("changes/9001.toml", absent)
        self.repo.commit("Merged before the rule (Refs #9001)")
        self.base = self.repo.sha()
        with self.assertRaisesRegex(checkpoint.Violation, "is not a page under docs/"):
            checkpoint.plan(self.root, date="2026-12-18")
        self.assertEqual(self.repo.git("status", "--porcelain"), "")
        fixed = self.branch("repair", {"changes/9001.toml": fragment(9001)})
        self.assertEqual(self.check(fixed), ("feature", []))
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--ff-only", "repair")
        self.base = self.repo.sha()
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        self.assertIn('"web.md#it"', (self.root / "tools/updates.py").read_text())
        self.assertEqual(self.check(self.repo.commit("Checkpoint (Refs #9001)")), ("checkpoint", []))

    def test_anchors_follow_the_handbook_headings(self):
        page = (
            "# Title\n\n## Run `dailies web` now\n\n```sh\n# not a heading\n```\n~~~\n## Hidden\n```\n"
            "## Still hidden\n~~~\n## Title\n## Custom {#chosen}\n## [Linked](x.md) &amp; more {.wide}\n"
            '<a id="raw"></a>\n#Tight ###\n## Caf\u00e9\n'
        )
        self.assertEqual(
            checkpoint.anchors(page, HANDBOOK),
            {"title", "run-dailies-web-now", "title_1", "chosen", "linked-more", "raw", "tight", "cafe"},
        )
        unreadable = checkpoint.pages(lambda path: b"\xff")
        self.assertIsNone(unreadable("web.md"))
        self.assertIn("is not a page", checkpoint.target_problem(unreadable, "web.md#it"))
        self.assertIsNone(checkpoint.target_problem(checkpoint.pages(lambda path: b"## It\n"), "web.md#it"))

    def test_a_feature_adds_exactly_one_fragment(self):
        two = self.branch("two", {"changes/9001.toml": fragment(9001), "changes/9002.toml": internal(9002)})
        kind, violations = self.check(two)
        self.assertEqual(kind, "feature")
        self.assertEqual(len(violations), 1)
        self.assertIn(
            "one fragment per pull request, found changes/9001.toml, changes/9002.toml", violations[0]
        )
        self.repo.git("checkout", "-q", "main")
        several = fragment(9001) + (
            '\n[[change]]\nlabel = "Beta"\nissue = 9002\ntext = "T."\ncommand = "dailies y"\n'
            'link = ["Read", "web.md#other"]\nfixes = [9003]\n'
        )
        one = self.branch("one", {"changes/9001.toml": several}, message="Work (Refs #9001, #9002)")
        self.assertEqual(self.check(one), ("feature", []))


class ReviewRoundFiveTests(Base):
    """Regression tests for the review of 71105b2."""

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checkpoint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_feature_ci_requires_a_fragment_for_every_issue_its_commits_cite(self):
        message = "Work (Refs #9001 and #9002)"
        head = self.branch("short", {"changes/9001.toml": fragment(9001)}, message=message)
        code, out, err = self.run_main("check-pr", "--base", self.base, "--head", head, "--json")
        self.assertEqual(code, 1)
        violations = json.loads(out)["violations"]
        self.assertEqual(len(violations), 1)
        self.assertIn("cite #9002 but no fragment covers them", violations[0])
        self.assertIn("#9002", err)
        for name, text in {
            "fixes": fragment(9001, extra="fixes = [9002]\n"),
            "internal": 'internal = true\nissues = [9001, 9002]\nreason = "Both."\n',
        }.items():
            self.repo.git("checkout", "-q", "main")
            covered = self.branch(name, {"changes/9001.toml": text}, message=message)
            self.assertEqual(self.check(covered), ("feature", []), name)
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--ff-only", "short")
        before = self.repo.git("status", "--porcelain")
        with self.assertRaisesRegex(checkpoint.Violation, "#9002 but no fragment"):
            checkpoint.apply(self.root, date="2026-12-18", run=stub)
        self.assertEqual(self.repo.git("status", "--porcelain"), before)

    def test_links_follow_the_rendered_handbook(self):
        page = "# Guide\n\n<!-- ## Overview -->\n\nSetext\n------\n"
        cases = {
            "guide.md#overview": "has no section #overview",
            "guide.md": "add #anchor to the link target",
            "guide.md#setext": None,
        }
        for target, problem in cases.items():
            self.repo.git("checkout", "-q", "main")
            files = {
                "docs/guide.md": page,
                "changes/9001.toml": fragment(9001, link=f'["Read", "{target}"]'),
            }
            kind, violations = self.check(self.branch(target.replace("#", "-"), files))
            self.assertEqual(kind, "feature")
            if problem:
                self.assertEqual(len(violations), 1, target)
                self.assertIn("label 'Alpha9001': ", violations[0])
                self.assertIn(problem, violations[0])
            else:
                self.assertEqual(violations, [])
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--ff-only", "guide.md-setext")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        self.assertIn(
            '"Alpha9001": ("Read", "guide.md#setext")', (self.root / "tools/updates.py").read_text()
        )

    def test_an_existing_page_only_link_can_be_reused(self):
        row = '        "Web view": ("Launch the web view", "web.md"),\n'
        updates = UPDATES.replace("    links = {\n", "    links = {\n" + row)
        self.repo.write("tools/updates.py", updates)
        self.base = self.repo.commit("Earlier release (Refs #1)")
        reuse = fragment(9001, label="Web vie", link='["Launch the web view", "web.md"]')
        reuse = reuse.replace("Web vie9001", "Web view")
        head = self.branch("reuse", {"changes/9001.toml": reuse})
        self.assertEqual(self.check(head), ("feature", []))
        self.assertEqual(
            checkpoint.plan(self.root, date="2026-12-18", refs=False)[1]["tools/updates.py"], updates
        )
        self.repo.git("checkout", "-q", "main")
        moved = reuse.replace('"web.md"]', '"web.md#it"]')
        violations = self.check(self.branch("moved", {"changes/9001.toml": moved}))[1]
        self.assertEqual(len(violations), 1)
        self.assertIn("label 'Web view' already has a different link", violations[0])

    def test_anchors_come_from_the_handbook_renderer(self):
        names, options = HANDBOOK
        configured = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))[
            "markdown_extensions"
        ]
        self.assertEqual(names[:3], ["toc", "tables", "fenced_code"])
        self.assertEqual(
            names[3:],
            [
                n
                for n in (next(iter(i)) if isinstance(i, dict) else i for i in configured)
                if n not in names[:3]
            ],
        )
        self.assertEqual(options["toc"], {"permalink": True})
        self.assertEqual(checkpoint.settings(lambda path: None), (["toc", "tables", "fenced_code"], {}))
        edge = (
            "# Page\n\n<!-- ## Overview -->\n\n<!--\n## Hidden\n-->\n\nSetext\n===\n\nSecond\n---\n\n"
            "Para\nNot a heading\n---\n\n    Indented\n    ---\n\nA <!-- b --> c\n\n"
            "## Noted <!-- x -->\n\n<!-- open\n--> Trail\n\n## Next\nUnder\n---\n\n"
            'Code `<a id="example">` here\n\n<a id=\'single\'></a>\n\nSay ``id="two"`` <span id="inline">x</span>\n'
        )
        self.assertEqual(
            checkpoint.anchors(edge, HANDBOOK),
            {"page", "setext", "second", "noted", "next", "under", "single", "inline"},
        )

    def test_a_failed_fragment_deletion_keeps_every_fragment(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.write("changes/9002.toml", fragment(9002))
        self.repo.commit("Fragments (Refs #9001, #9002)")
        real, calls = os.replace, []

        def flaky(src, dst):
            calls.append(Path(src).name)
            if len(calls) == 2:
                raise PermissionError(13, "Permission denied", str(src))
            return real(src, dst)

        with patch.object(checkpoint, "generate", stub), patch.object(checkpoint.os, "replace", flaky):
            code, out, err = self.run_main("apply", "--date", "2026-12-18", "--no-screens")
        self.assertEqual((code, out, calls), (2, "", ["9001.toml", "9002.toml"]))
        self.assertIn("The checkpoint stopped part way: [Errno 13] Permission denied:", err)
        self.assertIn("changes/9002.toml", err)
        self.assertIn("Every pending fragment is still present", err)
        self.assertIn("git checkout -- . ':(exclude)changes/' && git clean -fd docs/images/", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual((self.root / "changes/9001.toml").read_text(), fragment(9001))
        self.assertTrue((self.root / "changes/9002.toml").exists())
        self.assertEqual(list(self.root.glob(".checkpoint-*")), [])
        self.repo.git("checkout", "--", ".", ":(exclude)changes/")
        self.repo.git("clean", "-fdq", "docs/images/")
        self.assertEqual(self.repo.git("status", "--porcelain"), "")
        with patch.object(checkpoint, "generate", stub):
            self.assertEqual(self.run_main("apply", "--date", "2026-12-18", "--no-screens")[0], 0)
        notes = (self.root / "dailies/changelog.py").read_text()
        self.assertIn('version="0.1.0.dev2"', notes)
        self.assertEqual(notes.count("version="), 2)
        self.assertIn('issues={"Alpha9001": 9001, "Alpha9002": 9002}', notes)

    def test_a_fragment_that_cannot_be_put_back_is_named(self):
        gone = self.root / "missing" / "9001.toml"
        message = checkpoint.stopped(OSError("disk full"), [gone])
        self.assertIn(
            "stopped part way: disk full. Not put back: changes/9001.toml."
            " Restore with git checkout -- changes/9001.toml.",
            message,
        )


class ReviewRoundSixTests(Base):
    """Regression tests for the review of aec643c."""

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checkpoint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def land(self, name):
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--no-ff", name, "-m", f"Merge {name} (Refs #9001)")
        return self.repo.sha()

    def test_a_feature_is_checked_against_the_fragments_already_on_the_target(self):
        first = self.branch("first", {"changes/9001.toml": fragment(9001, label="Shared")})
        self.repo.git("checkout", "-q", "main")
        second = self.branch(
            "second",
            {"changes/9002.toml": fragment(9002, label="Shared").replace("Shared9002", "Shared9001")},
            message="Work (Refs #9002)",
        )
        self.assertEqual(self.check(first), ("feature", []))
        self.assertEqual(self.check(second), ("feature", []))
        target = self.land("first")
        kind, violations = self.check(second, target)
        self.assertEqual(kind, "feature")
        self.assertEqual(
            violations, ["label 'Shared9001' is used by 9001.toml, 9002.toml. Use one label per change"]
        )
        self.repo.git("checkout", "-q", "second")
        self.repo.write("changes/9002.toml", fragment(9002, label="Shared"))
        self.assertEqual(
            self.check(self.repo.commit("Distinct label (Refs #9002)"), target), ("feature", [])
        )

    def test_distinct_features_pass_in_either_merge_order_with_one_final_tree(self):
        self.branch("one", {"changes/9001.toml": fragment(9001), "dailies/code.py": "x = 2\n"})
        self.repo.git("checkout", "-q", "main")
        self.branch("two", {"changes/9002.toml": fragment(9002)}, message="Work (Refs #9002)")
        trees = []
        for order in (("one", "two"), ("two", "one")):
            self.repo.git("checkout", "-q", "main")
            self.repo.git("reset", "-q", "--hard", self.base)
            target = self.base
            for name in order:
                self.assertEqual(self.check(self.repo.git("rev-parse", name), target), ("feature", []))
                target = self.land(name)
            trees.append(self.repo.git("rev-parse", "HEAD^{tree}"))
            self.assertEqual(checkpoint.missing_issues(self.root, {9001, 9002}), [])
        self.assertEqual(trees[0], trees[1])

    def test_a_feature_link_must_reach_a_section_on_the_target(self):
        head = self.branch("link", {"changes/9001.toml": fragment(9001, link='["Read", "web.md#new"]')})
        self.assertEqual(self.check(head), ("feature", []))
        self.repo.git("checkout", "-q", "main")
        self.repo.write("docs/web.md", FILES["docs/web.md"].replace("## New\n\n", ""))
        target = self.repo.commit("Retire a section (Refs #9009)")
        violations = self.check(head, target)[1]
        self.assertEqual(len(violations), 1)
        self.assertIn("label 'Alpha9001': link target 'web.md' has no section #new", violations[0])

    def test_a_feature_that_conflicts_with_the_target_is_reported(self):
        head = self.branch("clash", {"changes/9001.toml": fragment(9001), "dailies/code.py": "x = 2\n"})
        self.repo.git("checkout", "-q", "main")
        self.repo.write("dailies/code.py", "x = 3\n")
        target = self.repo.commit("Other work (Refs #9009)")
        kind, violations = self.check(head, target)
        self.assertEqual(kind, "feature")
        self.assertEqual(len(violations), 1)
        self.assertIn("does not merge cleanly into the target", violations[0])

    def test_a_git_failure_is_not_reported_as_a_conflict(self):
        head = self.branch("ok", {"changes/9001.toml": fragment(9001)})
        self.repo.git("checkout", "-q", "main")
        target = self.repo.commit("Other work (Refs #9009)")
        real = subprocess.run
        fatal = subprocess.CompletedProcess([], 129, b"", b"error: unknown option `write-tree'\n")

        def fake(command, *args, **kwargs):
            return fatal if "merge-tree" in command else real(command, *args, **kwargs)

        with patch.object(checkpoint.subprocess, "run", fake):
            code, out, err = self.run_main("check-pr", "--json", "--base", target, "--head", head)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("git merge-tree failed. error: unknown option", err)
        self.assertNotIn("merge cleanly", err)

    def test_a_checkpoint_must_start_from_the_current_target(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.base = self.repo.commit("Fragment (Refs #9001)")
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        head = self.repo.commit("Checkpoint (Refs #9001)")
        self.assertEqual(self.check(head), ("checkpoint", []))
        self.repo.git("checkout", "-q", "main")
        self.repo.write("changes/9002.toml", fragment(9002))
        target = self.repo.commit("Another feature (Refs #9002)")
        code, out, err = self.run_main("check-pr", "--base", target, "--head", head, "--json")
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertEqual((result["kind"], len(result["violations"])), ("checkpoint", 1))
        self.assertIn(f"the target moved to {target} after this checkpoint started", err)
        self.repo.git("checkout", "-q", "cp")
        self.repo.git("reset", "-q", "--hard", target)
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        head = self.repo.commit("Checkpoint again (Refs #9001, #9002)")
        self.assertEqual(self.check(head, target), ("checkpoint", []))
        self.assertIn(
            'issues={"Alpha9001": 9001, "Alpha9002": 9002}',
            (self.root / "dailies/changelog.py").read_text(),
        )

    def adopted(self, how):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Repo(tmp.name)
        for path, text in FILES.items():
            repo.write(path, text)
        repo.commit("Before fragments (Refs #1)")
        repo.git("checkout", "-q", "-b", "adopt")
        repo.write("changes/README.md", "Readme.\n")
        repo.write("changes/575.toml", internal(575))
        repo.commit("Introduce fragments (Refs #575)")
        repo.git("checkout", "-q", "main")
        for number in (583, 587):
            repo.write("dailies/code.py", f"x = {number}\n")
            repo.commit(f"Landed under the previous process (Refs #{number})")
        if how == "merge":
            repo.git("merge", "-q", "--no-ff", "adopt", "-m", "Merge fragments (Refs #575)")
        else:
            repo.git("merge", "-q", "--squash", "adopt")
            repo.commit("Introduce fragments (#575) (Refs #575)")
        return repo

    def test_work_landed_before_adoption_is_not_required_after_a_merge_or_squash(self):
        for how in ("merge", "squash"):
            with self.subTest(how):
                repo = self.adopted(how)
                self.assertEqual(checkpoint.missing_issues(repo.root, {575}), [])
                repo.write("dailies/code.py", "x = 600\n")
                repo.commit("After adoption (Refs #600, #601)")
                self.assertEqual(checkpoint.missing_issues(repo.root, {575}), [600, 601])
                repo.write("changes/600.toml", fragment(600))
                repo.commit("Fragment (Refs #600)")
                with self.assertRaisesRegex(checkpoint.Violation, r"cite #601 but") as caught:
                    checkpoint.apply(repo.root, date="2026-12-19", run=stub, title="T")
                self.assertNotIn("583", str(caught.exception))
                self.assertEqual(repo.git("status", "--porcelain"), "")
                repo.write("changes/600.toml", fragment(600, extra="fixes = [601]\n"))
                repo.commit("Cover the fix (Refs #601)")
                info, _ = checkpoint.apply(repo.root, date="2026-12-19", run=stub, title="T")
                self.assertEqual(info["version"], "0.1.0.dev2")

    def test_a_failed_generator_or_capture_explains_recovery(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")

        def failing(step):
            def run(root):
                raise checkpoint.Violation(f"python -m {step} failed. boom")

            return run

        for target, step, args in (
            ("generate", "tools.reference", ("--no-screens",)),
            ("capture", "tools.screens --refresh", ()),
        ):
            with self.subTest(step):
                patches = {"generate": stub, target: failing(step)}
                with patch.multiple(checkpoint, **patches):
                    code, out, err = self.run_main("apply", "--date", "2026-12-18", *args)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(f"The checkpoint stopped part way: python -m {step} failed. boom.", err)
                self.assertIn("Every pending fragment is still present", err)
                self.assertIn("git checkout -- . ':(exclude)changes/' && git clean -fd docs/images/", err)
                self.assertIn("0.1.0.dev2", (self.root / "pyproject.toml").read_text())
                self.repo.git("checkout", "--", ".", ":(exclude)changes/")
                self.repo.git("clean", "-fdq", "docs/images/")
                self.assertEqual(self.repo.git("status", "--porcelain"), "")
        with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
            self.assertEqual(self.run_main("apply", "--date", "2026-12-18")[0], 0)
        notes = (self.root / "dailies/changelog.py").read_text()
        self.assertEqual((notes.count("version="), notes.count('version="0.1.0.dev2"')), (2, 1))

    def test_html_ids_count_only_real_elements(self):
        page = "# Guide\n\nCode `<a id=\"example\">` here\n\n<a id='single'></a>\n"
        self.assertEqual(checkpoint.anchors(page, HANDBOOK), {"guide", "single"})
        inline = "``<b id='x'>`` <i id=\"\"> <em class='a' id = \"y\">"
        self.assertEqual(checkpoint.anchors(inline, HANDBOOK), {"y"})
        for anchor, problem in (("example", "has no section #example"), ("single", None)):
            with self.subTest(anchor):
                self.repo.git("checkout", "-q", "main")
                files = {
                    "docs/guide.md": page,
                    "changes/9001.toml": fragment(9001, link=f'["Read", "guide.md#{anchor}"]'),
                }
                violations = self.check(self.branch(anchor, files))[1]
                self.assertEqual([problem in v for v in violations], [True] if problem else [])
                if problem:
                    with self.assertRaisesRegex(checkpoint.Violation, problem):
                        checkpoint.plan(self.root, date="2026-12-18", refs=False)
                else:
                    files = checkpoint.plan(self.root, date="2026-12-18", refs=False)[1]
                    self.assertIn('("Read", "guide.md#single")', files["tools/updates.py"])

    def test_a_malformed_first_release_entry_is_a_checkpoint_result(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.base = self.repo.commit("Fragment (Refs #9001)")
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        notes = (self.root / "dailies/changelog.py").read_text()
        self.repo.write("dailies/changelog.py", notes.replace('        title="Title",\n', "", 1))
        head = self.repo.commit("Checkpoint (Refs #9001)")
        code, out, err = self.run_main("check-pr", "--base", self.base, "--head", head, "--json")
        self.assertEqual(code, 1)
        self.assertEqual(
            json.loads(out),
            {
                "result": "fail",
                "kind": "checkpoint",
                "violations": ["dailies/changelog.py: could not read the first release entry"],
            },
        )
        self.assertIn("could not read the first release entry", err)


class ReviewRoundSevenTests(Base):
    """Regression tests for the review of d4d7cef."""

    TITLE = "Release maintenance changes"
    PAGE = (
        "# Guide\n\n````md\n```\n## Fake\n```\n````\n\n"
        'Example:\n\n    <span id="example">x</span>\n\n'
        "## [Start][quick]\n\n[quick]: https://example.com\n"
    )

    def releases(self):
        notes = (self.root / "dailies/changelog.py").read_text(encoding="utf-8")
        calls = checkpoint.assigned(notes, "RELEASES").elts
        return notes, [{k.arg: ast.literal_eval(k.value) for k in call.keywords} for call in calls]

    def maintenance(self, version, expected, status):
        head = self.branch("internal", {"changes/9001.toml": internal(9001)})
        self.assertEqual(self.check(head), ("feature", []))
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--ff-only", "internal")
        self.base = self.repo.sha()
        with self.assertRaisesRegex(checkpoint.Violation, "only internal fragments are pending. Choose"):
            checkpoint.plan(self.root, date="2026-12-19", version=version)
        info = checkpoint.plan(self.root, date="2026-12-19", version=version, title=self.TITLE)[0]
        self.assertEqual((info["version"], info["status"]), (expected, status))
        self.assertEqual(self.repo.git("status", "--porcelain"), "")
        self.repo.git("checkout", "-q", "-b", "cp")
        info, _ = checkpoint.apply(
            self.root, date="2026-12-19", version=version, title=self.TITLE, run=stub
        )
        self.assertEqual(info["version"], expected)
        notes, releases = self.releases()
        self.assertIn(
            f'RELEASES = [\n    dict(\n        version="{expected}",\n        date="2026-12-19",\n'
            f'        status="{status}",\n        title="{self.TITLE}",\n        issues={{}},\n'
            '        changes=[],\n    ),\n    dict(\n        version="0.1.0.dev1",\n',
            notes,
        )
        self.assertEqual([r["version"] for r in releases], [expected, "0.1.0.dev1"])
        runtime = re.search(r'__version__ = "([^"]+)"', (self.root / "dailies/__init__.py").read_text())
        pyproject = tomllib.loads((self.root / "pyproject.toml").read_text(encoding="utf-8"))
        project = {**pyproject["project"], "name": "dailies-tracker"}
        self.assertEqual(release.validate_version(project, runtime.group(1), releases), expected)
        self.assertEqual([p.name for p in (self.root / "changes").iterdir()], ["README.md"])
        self.assertEqual(self.check(self.repo.commit("Checkpoint (Refs #9001)")), ("checkpoint", []))
        before = self.repo.git("status", "--porcelain")
        with self.assertRaisesRegex(checkpoint.Violation, "nothing to release"):
            checkpoint.apply(self.root, date="2026-12-19", title=self.TITLE, version="9.0.0", run=stub)
        self.assertEqual(self.repo.git("status", "--porcelain"), before)

    def test_an_internal_only_backlog_makes_the_next_preview(self):
        self.maintenance(None, "0.1.0.dev2", "Preview")

    def test_an_internal_only_backlog_can_be_promoted_to_stable(self):
        self.maintenance("0.1.0", "0.1.0", "Released")

    def test_an_internal_only_backlog_still_needs_every_cited_issue(self):
        self.repo.write("changes/9001.toml", internal(9001))
        self.repo.commit("Maintenance (Refs #9001)")
        self.repo.write("dailies/code.py", "x = 2\n")
        self.repo.commit("Uncovered (Refs #9002)")
        with self.assertRaisesRegex(checkpoint.Violation, "cite #9002 but no fragment"):
            checkpoint.apply(self.root, date="2026-12-19", title=self.TITLE, run=stub)
        self.assertEqual(self.repo.git("status", "--porcelain"), "")

    def test_a_tool_version_in_pyproject_does_not_end_the_release_window(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        checkpoint.apply(self.root, date="2026-12-19", run=stub)
        released = self.repo.commit("Checkpoint (Refs #9001)")
        self.repo.write("dailies/code.py", "x = 2\n")
        self.repo.commit("Uncovered (Refs #9002)")
        project = (self.root / "pyproject.toml").read_text()
        for setting in ("version = 1", "version = 2"):
            self.repo.write("pyproject.toml", project.replace("x = 1\n", f"x = 1\n{setting}\n"))
            self.repo.commit("Tool setting (Refs #9002)")
        with self.assertRaisesRegex(ValueError, "not released: #9002"):
            release.check_completed(self.root)
        self.assertEqual(checkpoint.package_version(self.root, "HEAD"), "0.1.0.dev2")
        self.assertEqual(checkpoint.version_bump(self.root, "HEAD")[0], released)
        self.repo.write("changes/9003.toml", internal(9003))
        self.repo.commit("Covered (Refs #9003)")
        self.assertEqual(checkpoint.missing_issues(self.root, {9003}), [9002])
        before = self.repo.git("status", "--porcelain")
        with self.assertRaisesRegex(checkpoint.Violation, "cite #9002 but no fragment"):
            checkpoint.apply(self.root, date="2026-12-19", title=self.TITLE, run=stub)
        self.assertEqual(self.repo.git("status", "--porcelain"), before)
        self.repo.write("pyproject.toml", "not toml [")
        self.repo.commit("Broken (Refs #9003)")
        self.assertIsNone(checkpoint.package_version(self.root, "HEAD"))
        self.assertIsNone(checkpoint.package_version(self.root, "HEAD~99"))

    def test_links_into_code_are_rejected_and_reference_headings_accepted(self):
        self.assertEqual(checkpoint.anchors(self.PAGE, HANDBOOK), {"guide", "start"})
        for text, expected in {
            "```\n## A\n````\n## B\n```\n\n## C\n": {"c"},
            "~~~\n## T\n```\n~~~\n## U\n": {"u"},
            "## [Go][]\n\n[go]: x\n\n## [Only]\n\n[ONLY]: y\n": {"go", "only"},
            "## [Start][nope]\n\n```\n[nope]: x\n```\n": {"startnope"},
            '\t<a id="tab"></a>\n\n   <a id="three"></a>\n': {"three"},
            '- item\n\n    <span id="inlist">x</span>\n': {"inlist"},
            "```\n## Open\n": {"open"},
        }.items():
            self.assertEqual(checkpoint.anchors(text, HANDBOOK), expected, text)
        cases = {"#fake": "no section #fake", "#example": "no section #example", "#start": None}
        for anchor, problem in cases.items():
            self.repo.git("checkout", "-q", "main")
            link = f'["Read", "guide.md{anchor}"]'
            files = {"docs/guide.md": self.PAGE, "changes/9001.toml": fragment(9001, link=link)}
            violations = self.check(self.branch(anchor[1:], files))[1]
            if problem:
                self.assertEqual(len(violations), 1, anchor)
                self.assertIn(problem, violations[0])
                with self.assertRaisesRegex(checkpoint.Violation, problem):
                    checkpoint.plan(self.root, date="2026-12-19", refs=False)
            else:
                self.assertEqual(violations, [])
                files = checkpoint.plan(self.root, date="2026-12-19", refs=False)[1]
                self.assertIn('"Alpha9001": ("Read", "guide.md#start")', files["tools/updates.py"])


class ReviewRoundEightTests(Base):
    """Regression tests for the review of 34568a6."""

    PAGE = '# Guide\n\n<pre>\n## Example\n</pre>\n\n## Guide <span id="start">Start</span>\n'

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checkpoint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def read(self, path):
        return (self.root / path).read_text(encoding="utf-8")

    def releases(self):
        calls = checkpoint.assigned(self.read("dailies/changelog.py"), "RELEASES").elts
        return [{k.arg: ast.literal_eval(k.value) for k in call.keywords} for call in calls]

    def test_a_tool_version_before_or_after_project_is_not_the_package_version(self):
        project = FILES["pyproject.toml"]
        tool = '[tool.future]\nversion = "2.0"\n'
        for where, text in (("before", f"{tool}\n{project}"), ("after", project + tool)):
            with self.subTest(where):
                self.repo.git("checkout", "-q", "main")
                head = self.branch(where, {"pyproject.toml": text, "changes/9001.toml": fragment(9001)})
                code, out, err = self.run_main("check-pr", "--base", self.base, "--head", head, "--json")
                self.assertEqual(
                    (code, json.loads(out), err),
                    (0, {"result": "pass", "kind": "feature", "violations": []}, ""),
                )
                self.repo.git("checkout", "-q", "-b", f"cp-{where}")
                info, _ = checkpoint.apply(self.root, date="2026-12-19", run=stub)
                self.assertEqual(info["version"], "0.1.0.dev2")
                bumped = text.replace('version = "0.1.0.dev1"', 'version = "0.1.0.dev2"')
                self.assertEqual(self.read("pyproject.toml"), bumped)
                self.assertEqual(tomllib.loads(bumped)["tool"]["future"]["version"], "2.0")
                released = self.repo.commit("Checkpoint (Refs #9001)")
                self.assertEqual(self.check(released, base=head), ("checkpoint", []))
                self.assertEqual(checkpoint.version_bump(self.root, released)[0], released)

    def test_only_the_project_version_line_is_reserved_and_rewritten(self):
        quoted = '[project]\nname = "x"\ndescription = """\nversion = "0.1.0.dev1"\n"""\nversion = "0.1.0.dev1"\n'
        new, text = checkpoint.bump(quoted)
        self.assertEqual(new, "0.1.0.dev2")
        self.assertEqual(text, quoted[: quoted.rindex("dev1")] + 'dev2"\n')
        self.assertEqual(
            checkpoint.split("pyproject.toml", quoted.encode()),
            (b'version = "0.1.0.dev1"\n', quoted[: quoted.rindex("version")].encode()),
        )
        self.assertEqual(checkpoint.split("pyproject.toml", b"not toml ["), (b"", b"not toml ["))
        for text in (
            '[project]\nversion="0.1.0.dev1"\n',
            '[tool.x]\nversion = "0.1.0.dev1"\n',
            "not toml [",
        ):
            with (
                self.subTest(text),
                self.assertRaisesRegex(checkpoint.Violation, r"set \[project\]\.version"),
            ):
                checkpoint.bump(text)
        self.repo.write("pyproject.toml", FILES["pyproject.toml"].replace("version = ", "version="))
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Unusual version line (Refs #9001)")
        with self.assertRaisesRegex(checkpoint.Violation, r"set \[project\]\.version"):
            checkpoint.apply(self.root, date="2026-12-19", run=stub)
        self.assertEqual(self.repo.git("status", "--porcelain"), "")

    def test_links_follow_the_rendered_handbook(self):
        self.assertEqual(checkpoint.anchors(self.PAGE, HANDBOOK), {"guide", "guide-start", "start"})
        for anchor, problem in (("example", "has no section #example"), ("start", None)):
            with self.subTest(anchor):
                self.repo.git("checkout", "-q", "main")
                files = {
                    "docs/guide.md": self.PAGE,
                    "changes/9001.toml": fragment(9001, link=f'["Read", "guide.md#{anchor}"]'),
                }
                violations = self.check(self.branch(anchor, files))[1]
                self.assertEqual([problem in v for v in violations], [True] if problem else [])
                code, out, err = self.run_main("preview", "--date", "2026-12-19")
                if problem:
                    self.assertEqual((code, out), (1, ""))
                    self.assertIn(problem, err)
                else:
                    self.assertEqual(code, 0)
                    files = checkpoint.plan(self.root, date="2026-12-19", refs=False)[1]
                    self.assertIn('("Read", "guide.md#start")', files["tools/updates.py"])

    def test_a_merged_link_into_raw_html_can_be_repaired(self):
        self.repo.write("docs/guide.md", self.PAGE)
        self.repo.write("changes/9001.toml", fragment(9001, link='["Read", "guide.md#example"]'))
        self.base = self.repo.commit("Merged before the renderer (Refs #9001)")
        with self.assertRaisesRegex(checkpoint.Violation, "has no section #example"):
            checkpoint.plan(self.root, date="2026-12-19")
        fixed = fragment(9001, link='["Read", "guide.md#start"]')
        self.assertEqual(self.check(self.branch("repair", {"changes/9001.toml": fixed})), ("feature", []))

    def test_changes_are_ordered_by_issue_across_fragments(self):
        second = (
            '\n[[change]]\nlabel = "Alpha9001"\nissue = 9001\ntext = "Text 9001."\n'
            'command = "dailies x"\nlink = ["Read it", "web.md#it"]\n'
        )
        self.repo.write("changes/9001.toml", fragment(9003, label="Gamma") + second)
        self.repo.write("changes/9002.toml", fragment(9002))
        self.repo.commit("Fragments (Refs #9001, #9002, #9003)")
        checkpoint.apply(self.root, date="2026-12-19", run=stub)
        expected = ["Alpha9001", "Alpha9002", "Gamma9003"]
        releases = self.releases()
        self.assertEqual([c[0] for c in releases[0]["changes"]], expected)
        self.assertEqual(
            list(releases[0]["issues"].items()), list(zip(expected, (9001, 9002, 9003), strict=True))
        )
        out = io.StringIO()
        with patch.object(changelog, "RELEASES", releases), contextlib.redirect_stdout(out):
            changelog.show(True, latest=True)
        latest = json.loads(out.getvalue())["releases"][0]
        self.assertEqual([c[0] for c in latest["changes"]], expected)
        with patch.object(reference, "RELEASES", releases), contextlib.redirect_stderr(io.StringIO()):
            reference.main([], root=self.root)
        payload = json.loads(self.read("dailies/static/releases.json"))
        self.assertEqual([c[0] for c in payload[0]["changes"]], expected)

    def test_a_fragment_changed_during_the_capture_is_kept(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.write("changes/9002.toml", fragment(9002))
        self.repo.commit("Fragments (Refs #9001, #9002)")
        edited = fragment(9001).replace("Text 9001.", "Edited 9001.")
        cases = {
            "edited": (lambda c: (c / "9001.toml").write_text(edited), ["9001.toml"], None),
            "added": (lambda c: (c / "9003.toml").write_text(internal(9003)), ["9003.toml"], None),
            "removed": (lambda c: (c / "9002.toml").unlink(), ["9002.toml"], "9002.toml"),
        }
        for case, (change, named, lost) in cases.items():
            with self.subTest(case):
                with patch.multiple(
                    checkpoint, generate=stub, capture=lambda root, change=change: change(root / "changes")
                ):
                    code, out, err = self.run_main("apply", "--date", "2026-12-19")
                self.assertEqual((code, out), (1, ""))
                names = ", ".join(f"changes/{n}" for n in named)
                self.assertIn(f"{names} changed while the checkpoint ran", err)
                self.assertIn("No fragment was deleted", err)
                if lost:
                    self.assertIn(
                        f"Not put back: changes/{lost}. Restore with git checkout -- changes/{lost}", err
                    )
                else:
                    self.assertIn("Every pending fragment is still present", err)
                self.repo.git("checkout", "--", ".", ":(exclude)changes/")
                self.repo.git("clean", "-fdq", "docs/images/")
                self.assertIn("0.1.0.dev1", self.read("pyproject.toml"))
                kept = {"edited": edited, "added": internal(9003), "removed": None}[case]
                if kept:
                    self.assertEqual(self.read(f"changes/{named[0]}"), kept)
                    self.assertTrue((self.root / "changes/9002.toml").exists())
                self.repo.git("checkout", "--", "changes/")
                self.repo.git("clean", "-fdq", "changes/")
                self.assertEqual(self.repo.git("status", "--porcelain"), "")
        self.repo.write("changes/9001.toml", edited)
        with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
            self.assertEqual(self.run_main("apply", "--date", "2026-12-19")[0], 0)
        self.assertIn("Edited 9001.", self.read("dailies/changelog.py"))
        self.assertEqual(sorted(p.name for p in (self.root / "changes").iterdir()), ["README.md"])

    def failed_second_move(self, link):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.write("changes/9002.toml", fragment(9002))
        self.repo.commit("Fragments (Refs #9001, #9002)")
        real, calls = os.replace, []

        def flaky(src, dst):
            calls.append(src)
            if len(calls) == 2:
                raise PermissionError(13, "Permission denied", str(src))
            return real(src, dst)

        with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
            with patch.object(checkpoint.os, "replace", flaky), patch.object(checkpoint.os, "link", link):
                return self.run_main("apply", "--date", "2026-12-19", "--no-screens")

    def test_a_save_during_recovery_is_never_overwritten(self):
        edited = fragment(9001).replace("Text 9001.", "Edited 9001.")
        real = os.link

        def racing(src, dst):
            Path(dst).write_text(edited)
            return real(src, dst)

        code, out, err = self.failed_second_move(racing)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Permission denied", err)
        self.assertEqual(self.read("changes/9001.toml"), edited)
        held = sorted(self.root.glob(".checkpoint-*"))
        self.assertEqual(len(held), 1)
        self.assertIn(held[0].name, err)
        self.assertEqual((held[0] / "9001.toml").read_text(), fragment(9001))
        self.assertEqual(self.read("changes/9002.toml"), fragment(9002))

    def test_recovery_without_hard_links_keeps_the_saved_copy_and_never_writes_in_place(self):
        edited = fragment(9001).replace("Text 9001.", "Edited 9001.")

        def unsupported(src, dst):
            raise OSError(errno.ENOTSUP, "Operation not supported")

        def racing(src, dst):
            Path(dst).write_text(edited)
            raise OSError(errno.ENOTSUP, "Operation not supported")

        for case, link, present in (("absent", unsupported, None), ("saved", racing, edited)):
            with self.subTest(case):
                code, out, err = self.failed_second_move(link)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("Permission denied", err)
                held = sorted(self.root.glob(".checkpoint-*"))
                self.assertEqual(len(held), 1)
                self.assertIn(held[0].name, err)
                self.assertEqual((held[0] / "9001.toml").read_text(), fragment(9001))
                self.assertEqual(self.read("changes/9002.toml"), fragment(9002))
                if present is None:
                    self.assertFalse((self.root / "changes/9001.toml").exists())
                    self.assertIn(f"cp {held[0].name}/9001.toml changes/9001.toml", err)
                    shutil.copy(held[0] / "9001.toml", self.root / "changes/9001.toml")
                else:
                    self.assertEqual(self.read("changes/9001.toml"), present)
                shutil.rmtree(held[0])
                self.repo.git("checkout", "--", ".", ":(exclude)changes/")
                self.repo.git("clean", "-fdq", "docs/images/")
        with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
            self.assertEqual(self.run_main("apply", "--date", "2026-12-19", "--no-screens")[0], 0)

    def test_a_save_through_an_open_file_after_the_checkpoint_stays_recoverable(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        writer = open(self.root / "changes/9001.toml", "r+b")
        self.addCleanup(writer.close)
        with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
            code, out, err = self.run_main("apply", "--date", "2026-12-19", "--no-screens")
        self.assertEqual(code, 0)
        (held,) = self.root.glob(".checkpoint-*")
        self.assertIn(f"Kept the consumed fragments in {held.name}/", err)
        self.assertIn(f"rm -r {held.name}", err)
        self.assertFalse((self.root / "changes/9001.toml").exists())
        late = b"title = 'late save'\n"
        writer.seek(0)
        writer.truncate()
        writer.write(late)
        writer.flush()
        self.assertEqual((held / "9001.toml").read_bytes(), late)
        self.assertNotIn(held.name, self.repo.git("status", "--porcelain"))

    def test_every_fragment_is_put_back_even_when_one_cannot_be(self):
        real = os.link

        def selective(src, dst):
            if Path(dst).name == "9001.toml":
                raise OSError(errno.ENOTSUP, "Operation not supported")
            return real(src, dst)

        code, out, err = self.failed_second_move(selective)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(self.read("changes/9002.toml"), fragment(9002))
        (held,) = self.root.glob(".checkpoint-*")
        self.assertEqual(sorted(p.name for p in held.iterdir()), [".gitignore", "9001.toml"])

    def test_stopped_reports_saved_copies_and_never_writes_a_fragment(self):
        path = self.root / "changes/9001.toml"
        path.write_text("edited")
        message = checkpoint.stopped("boom", [path])
        self.assertEqual(path.read_text(), "edited")
        self.assertIn("Every pending fragment is still present", message)
        path.unlink()
        message = checkpoint.stopped("boom", [path])
        self.assertFalse(path.exists())
        self.assertIn("Not put back: changes/9001.toml", message)
        held = self.root / ".checkpoint-x"
        held.mkdir()
        (held / "9001.toml").write_text("saved")
        message = checkpoint.stopped("boom", [path], [held])
        self.assertIn("cp .checkpoint-x/9001.toml changes/9001.toml", message)
        self.assertNotIn("Not put back", message)

    def test_the_merge_group_validates_the_combined_fragments(self):
        text = (ROOT / ".github/workflows/tests.yml").read_text()
        self.assertIn("github.event.merge_group.base_sha", text)
        self.assertIn("check-pr --group --base", text)

    def test_workflow_unittest_selectors_name_existing_tests(self):
        text = (ROOT / ".github/workflows/tests.yml").read_text()
        names = re.findall(r"-m unittest (tests\.[\w.]+)", text)
        self.assertTrue(names)
        for name in names:
            suite = unittest.defaultTestLoader.loadTestsFromName(name)
            tests = list(suite) if isinstance(suite, unittest.TestSuite) else [suite]
            self.assertEqual(len(tests), 1, name)
            self.assertNotIn("_FailedTest", type(tests[0]).__name__, name)

    def test_an_edit_saved_while_fragments_are_consumed_is_never_lost(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.write("changes/9002.toml", fragment(9002))
        self.repo.commit("Fragments (Refs #9001, #9002)")
        edited = fragment(9002).replace("Text 9002.", "Edited 9002.")
        real = os.replace
        cases = {"before the move": 1, "after the move": 2}
        for case, after in cases.items():
            with self.subTest(case):
                calls = []

                def racing(src, dst, case=case, after=after, calls=calls):
                    real(src, dst)
                    calls.append(src)
                    if len(calls) == after and Path(src).parent.name == "changes":
                        tmp = self.root / "editor.tmp"
                        tmp.write_text(edited)
                        real(tmp, self.root / "changes/9002.toml")

                with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
                    with patch.object(checkpoint.os, "replace", racing):
                        code, out, err = self.run_main("apply", "--date", "2026-12-19")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("changes/9002.toml changed while the fragments were being consumed", err)
                self.assertIn("No fragment was deleted", err)
                self.assertEqual(self.read("changes/9002.toml"), edited)
                self.assertEqual(self.read("changes/9001.toml"), fragment(9001))
                held = sorted(p.name for p in self.root.glob(".checkpoint-*"))
                self.assertEqual(bool(held), case == "after the move")
                if held:
                    self.assertIn(held[0], err)
                    self.assertEqual((self.root / held[0] / "9002.toml").read_text(), fragment(9002))
                    shutil.rmtree(self.root / held[0])
                self.repo.git("checkout", "--", ".", ":(exclude)changes/")
                self.repo.git("clean", "-fdq", "docs/images/")
                if case == "before the move":
                    with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
                        self.assertEqual(self.run_main("apply", "--date", "2026-12-19")[0], 0)
                    self.assertIn("Edited 9002.", self.read("dailies/changelog.py"))
                    kept = list(self.root.glob(".checkpoint-*"))
                    self.assertEqual(len(kept), 1)
                    self.assertEqual((kept[0] / "9002.toml").read_text(), edited)
                    shutil.rmtree(kept[0])
                    self.repo.git("checkout", "--", ".")
                    self.repo.git("clean", "-fdq")
                self.repo.git("checkout", "--", ".")
                self.repo.git("clean", "-fdq")
                self.assertEqual(self.repo.git("status", "--porcelain"), "")

    def test_overlapping_applies_in_one_checkout_are_refused(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        refused = []

        def overlap(root):
            with self.assertRaisesRegex(checkpoint.Usage, "Another checkpoint is running in this checkout"):
                checkpoint.apply(root, date="2026-12-19", run=stub)
            refused.append(root)

        info, _ = checkpoint.apply(self.root, date="2026-12-19", run=stub, screens=overlap)
        self.assertEqual((info["version"], refused), ("0.1.0.dev2", [self.root]))
        self.assertEqual([r["version"] for r in self.releases()], ["0.1.0.dev2", "0.1.0.dev1"])
        self.repo.commit("Checkpoint (Refs #9001)")
        self.repo.write("changes/9002.toml", fragment(9002))
        with checkpoint.exclusive(self.root), patch.object(checkpoint, "generate", stub):
            code, out, err = self.run_main("apply", "--date", "2026-12-19", "--no-screens")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Another checkpoint is running in this checkout", err)
        self.assertEqual(self.repo.git("status", "--porcelain"), "?? changes/9002.toml")


class ReviewRoundNineTests(Base):
    """Regression tests for the review of f5b586c."""

    run_main = ReviewRoundEightTests.run_main
    read = ReviewRoundEightTests.read
    failed_second_move = ReviewRoundEightTests.failed_second_move

    def stale_recovery(self):
        stale = self.root / ".checkpoint-aaa"
        stale.mkdir()
        (stale / ".gitignore").write_text("*\n")
        (stale / "9001.toml").write_text("stale bytes")
        return stale

    def test_recovery_commands_name_only_this_runs_folder(self):
        stale = self.stale_recovery()

        def unsupported(src, dst):
            raise OSError(errno.ENOTSUP, "Operation not supported")

        code, out, err = self.failed_second_move(unsupported)
        self.assertEqual((code, out), (2, ""))
        (current,) = [p for p in self.root.glob(".checkpoint-*") if p != stale]
        self.assertIn(f"cp {current.name}/9001.toml changes/9001.toml", err)
        self.assertNotIn(stale.name, err)
        shutil.copy(current / "9001.toml", self.root / "changes/9001.toml")
        self.assertEqual(self.read("changes/9001.toml"), fragment(9001))
        shutil.rmtree(current)
        self.repo.git("checkout", "--", ".", ":(exclude)changes/")
        self.repo.git("clean", "-fdq", "docs/images/")
        with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
            code, out, err = self.run_main("apply", "--date", "2026-12-19", "--no-screens")
        self.assertEqual(code, 0)
        (fresh,) = [p for p in self.root.glob(".checkpoint-*") if p != stale]
        self.assertIn(f"rm -r {fresh.name}", err)
        self.assertNotIn(stale.name, err)
        self.assertEqual((stale / "9001.toml").read_text(), "stale bytes")

    def test_a_failed_move_never_offers_an_older_runs_copy(self):
        stale = self.stale_recovery()
        path = self.root / "changes/9001.toml"
        message = checkpoint.stopped("boom", [path], [])
        self.assertIn("Not put back: changes/9001.toml", message)
        self.assertNotIn(stale.name, message)
        self.assertNotIn("cp ", message)

    def test_a_repair_may_remove_an_invalid_fragment_when_another_covers_its_issue(self):
        self.repo.write("changes/9001.toml", "title = ")
        self.repo.write("changes/9002.toml", fragment(9002, extra="fixes = [9001]\n"))
        self.repo.commit("Merged late (Refs #9001, #9002)")
        self.base = self.repo.sha()
        repair = self.branch("repair", {"changes/9001.toml": None}, message="Repair (Refs #9002)")
        self.assertEqual(self.check(repair), ("feature", []))
        self.repo.git("checkout", "-q", "main")
        replaced = self.branch(
            "replaced", {"changes/9001.toml": fragment(9001)}, message="Repair (Refs #9001)"
        )
        self.assertEqual(self.check(replaced), ("feature", []))

    def test_a_repair_that_loses_coverage_blocks_the_next_checkpoint(self):
        self.repo.write("changes/9001.toml", "title = ")
        self.repo.write("changes/9002.toml", fragment(9002))
        self.repo.commit("Merged late (Refs #9001, #9002)")
        self.base = self.repo.sha()
        repair = self.branch("repair", {"changes/9001.toml": None}, message="Repair (Refs #9002)")
        kind, violations = self.check(repair)
        self.assertEqual(kind, "feature")
        self.assertEqual(len(violations), 1, violations)
        self.assertIn("this repair leaves #9001 without a fragment", violations[0])
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--ff-only", "repair")
        with self.assertRaisesRegex(checkpoint.Violation, "#9001"):
            checkpoint.plan(self.root, date="2026-12-19", history=(self.root, "HEAD"))

    def test_a_repair_does_not_excuse_a_pull_request_that_changes_code(self):
        self.repo.write("changes/9001.toml", "title = ")
        self.repo.write("changes/9002.toml", fragment(9002))
        self.repo.commit("Merged late (Refs #9001, #9002)")
        self.base = self.repo.sha()
        mixed = self.branch(
            "mixed", {"changes/9001.toml": None, "dailies/code.py": "x = 2\n"}, message="Work (Refs #9002)"
        )
        kind, violations = self.check(mixed)
        self.assertEqual(kind, "feature")
        self.assertEqual(len(violations), 1)
        self.assertIn("add a fragment under changes/", violations[0])
        self.repo.git("checkout", "-q", "main")
        repair = self.branch("repair", {"changes/9001.toml": None}, message="Repair (Refs #9002)")
        kind, violations = self.check(repair)
        self.assertEqual(kind, "feature")
        self.assertEqual(len(violations), 1)
        self.assertIn("this repair leaves #9001 without a fragment", violations[0])
        self.repo.git("checkout", "-q", "main")
        covered = self.branch(
            "covered",
            {
                "changes/9001.toml": None,
                "dailies/code.py": "x = 2\n",
                "changes/9003.toml": fragment(9003),
            },
            message="Work (Refs #9003)",
        )
        self.assertIn("this repair leaves #9001", "\n".join(self.check(covered)[1]))
        self.repo.git("checkout", "-q", "main")
        covering = self.branch(
            "covering",
            {
                "changes/9001.toml": None,
                "dailies/code.py": "x = 2\n",
                "changes/9003.toml": fragment(9003, extra="fixes = [9001]\n"),
            },
            message="Work (Refs #9003)",
        )
        self.assertEqual(self.check(covering), ("feature", []))

    def test_a_fragment_added_after_the_last_scan_stops_the_consumption(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        real, calls = os.replace, []

        def adding(src, dst):
            calls.append(src)
            real(src, dst)
            if len(calls) == 1:
                (self.root / "changes/9002.toml").write_text(internal(9002))

        with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
            with patch.object(checkpoint.os, "replace", adding):
                code, out, err = self.run_main("apply", "--date", "2026-12-19", "--no-screens")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("changes/9002.toml changed while the fragments were being consumed", err)
        self.assertIn("No fragment was deleted", err)
        self.assertEqual(self.read("changes/9001.toml"), fragment(9001))
        self.assertEqual(self.read("changes/9002.toml"), internal(9002))
        self.assertEqual(list(self.root.glob(".checkpoint-*")), [])
        self.repo.git("checkout", "--", ".")
        self.repo.git("clean", "-fdq")
        self.repo.write("changes/9002.toml", internal(9002))
        with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
            code, out, err = self.run_main("apply", "--date", "2026-12-19", "--no-screens")
        self.assertEqual(code, 0)
        self.assertIn("Alpha9001", self.read("dailies/changelog.py"))

    def test_preflight_io_errors_are_operational_errors_with_nothing_written(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        denied = PermissionError(13, "Permission denied", "changes/9001.toml")
        cases = {
            "preview read": (("preview",), patch.object(checkpoint, "plan", side_effect=denied)),
            "apply read": (("apply",), patch.object(checkpoint, "plan", side_effect=denied)),
            "apply lock": (
                ("apply",),
                patch.object(checkpoint.os, "open", side_effect=PermissionError(13, "Permission denied")),
            ),
            "apply flock": (
                ("apply",),
                patch("fcntl.flock", side_effect=OSError(errno.EIO, "Input/output error")),
            ),
        }
        for case, (command, hook) in cases.items():
            with self.subTest(case), hook:
                code, out, err = self.run_main(*command, "--date", "2026-12-19")
                self.assertEqual((code, out), (2, ""))
                self.assertNotIn("Traceback", err)
                self.assertIn("No file was written", err)
                self.assertEqual(self.repo.git("status", "--porcelain"), "")


class ReviewRoundTenTests(Base):
    """Regression tests for the review of e265cc4."""

    run_main = ReviewRoundEightTests.run_main
    read = ReviewRoundEightTests.read

    def test_a_mode_only_change_to_a_generated_file_is_rejected(self):
        self.repo.git("checkout", "-q", "-b", "mode", self.base)
        self.repo.write("changes/9001.toml", fragment(9001))
        (self.root / "CHANGELOG.md").chmod(0o755)
        self.repo.commit("Mode (Refs #9001)")
        kind, violations = self.check(self.repo.sha())
        self.assertEqual(kind, "checkpoint")
        self.assertTrue(any(v.startswith("CHANGELOG.md") for v in violations), violations)
        self.repo.git("checkout", "-q", "main")
        ordinary = self.branch(
            "ordinary", {"dailies/code.py": "x = 2\n", "changes/9001.toml": fragment(9001)}
        )
        self.assertEqual(self.check(ordinary), ("feature", []))

    def test_a_fragment_recreated_after_the_last_move_stops_the_consumption(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        real = checkpoint.pending_names

        def recreating(folder):
            (self.root / "changes/9001.toml").write_text(fragment(9001, "Replacement"))
            return real(folder)

        with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
            with patch.object(checkpoint, "pending_names", recreating):
                code, out, err = self.run_main("apply", "--date", "2026-12-19", "--no-screens")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("changes/9001.toml changed while the fragments were being consumed", err)
        self.assertIn("No fragment was deleted", err)
        self.assertEqual(self.read("changes/9001.toml"), fragment(9001, "Replacement"))
        saved = [p.read_text() for p in self.root.glob(".checkpoint-*/9001.toml")]
        self.assertEqual(saved, [fragment(9001)])
        self.repo.git("checkout", "--", ".")
        self.repo.git("clean", "-fdq")
        self.repo.write("changes/9001.toml", fragment(9001, "Replacement"))
        with patch.multiple(checkpoint, generate=stub, capture=lambda root: None):
            code, out, err = self.run_main("apply", "--date", "2026-12-19", "--no-screens")
        self.assertEqual(code, 0)


class ReviewRoundElevenTests(Base):
    """Regression tests for the review of c192304."""

    def test_a_new_empty_png_with_a_fragment_is_rejected_as_a_generated_change(self):
        head = self.branch("empty", {"docs/images/new.png": "", "changes/9001.toml": fragment(9001)})
        kind, violations = self.check(head)
        self.assertTrue(any(v.startswith("docs/images/new.png") for v in violations), violations)

    def test_deleting_a_tracked_empty_png_is_rejected(self):
        self.repo.git("checkout", "-q", "-b", "seed", self.base)
        self.repo.write("docs/images/empty.png", "")
        seeded = self.repo.commit("Seed (Refs #1)")
        self.repo.git("checkout", "-q", "-b", "gone", seeded)
        (self.root / "docs/images/empty.png").unlink()
        self.repo.write("changes/9001.toml", fragment(9001))
        head = self.repo.commit("Delete (Refs #9001)")
        kind, violations = self.check(head, base=seeded)
        self.assertTrue(any(v.startswith("docs/images/empty.png") for v in violations), violations)

    def test_a_mode_change_to_an_ordinary_image_in_a_checkpoint_is_rejected(self):
        self.repo.git("checkout", "-q", "-b", "svg", self.base)
        self.repo.write("CHANGELOG.md", "new\n")
        (self.root / "docs/images/banner.svg").chmod(0o755)
        head = self.repo.commit("Checkpoint (Refs #9001)")
        kind, violations = self.check(head)
        self.assertEqual(kind, "checkpoint")
        self.assertTrue(any(v.startswith("docs/images/banner.svg") for v in violations), violations)

    def test_an_ordinary_png_refresh_and_feature_edit_still_pass(self):
        head = self.branch("ok", {"dailies/code.py": "x = 2\n", "changes/9001.toml": fragment(9001)})
        self.assertEqual(self.check(head), ("feature", []))

    def test_an_undecodable_protected_file_is_a_path_specific_violation(self):
        self.repo.git("checkout", "-q", "-b", "bad", self.base)
        (self.root / "docs/features.md").write_bytes(b"\xff\xfe bad\n")
        self.repo.write("changes/9001.toml", fragment(9001))
        head = self.repo.commit("Bad (Refs #9001)")
        kind, violations = self.check(head)
        self.assertEqual(kind, "feature")
        self.assertEqual(len(violations), 1)
        self.assertIn("docs/features.md", violations[0])
        out = io.StringIO()
        with (
            contextlib.chdir(self.root),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            code = checkpoint.main(["check-pr", "--json", "--base", self.base, "--head", head])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())["result"], "fail")
        self.repo.write(
            "docs/features.md", "# Guide\n\n**Guide build · 0.1.0.dev1 (preview)** Keep more.\n"
        )
        fixed = self.repo.commit("Fix (Refs #9001)")
        self.assertEqual(self.check(fixed), ("feature", []))

    def test_a_truncated_manifest_is_rebuilt_by_a_refresh_but_fails_a_check(self):
        folder = self.root / "images"
        folder.mkdir()
        (folder / "web.png").write_bytes(b"png")
        manifest = self.root / "screens.json"
        manifest.write_text("")
        pages = {"web": "source"}
        from tools import screens

        with self.assertRaisesRegex(SystemExit, "not valid JSON"):
            screens.fingerprints(pages, folder, manifest, refreshed=False, pending=0)
        fingerprint, unpublished = screens.fingerprints(pages, folder, manifest, refreshed=True, pending=0)
        self.assertEqual((sorted(fingerprint), unpublished), (["web"], []))
        manifest.write_text(json.dumps(fingerprint))
        self.assertEqual(
            screens.fingerprints(pages, folder, manifest, refreshed=False, pending=0)[0], fingerprint
        )


def raw_png(*chunks, width=1, height=1, colour=2, data=None):
    """A PNG with valid checksums from the given (kind, body) chunks around a complete 1x1 RGB data stream."""

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0))
    pixels = chunk(b"IDAT", data or zlib.compress(b"\0xyz"))
    return (
        b"\x89PNG\r\n\x1a\n"
        + header
        + b"".join(chunk(k, b) for k, b in chunks)
        + pixels
        + chunk(b"IEND", b"")
    )


class ReviewRoundTwelveTests(Base):
    """Regression tests for the review of 9f62387."""

    def malformed(self):
        def chunk(kind, body):
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

        early = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IEND", b"")
            + chunk(b"IDAT", zlib.compress(b"\0xyz"))
            + chunk(b"IEND", b"")
        )
        return {"IEND before IDAT": early, "short tRNS": raw_png((b"tRNS", b"x"))}

    def test_a_checkpoint_rejects_pngs_a_decoder_cannot_open_even_when_the_manifest_matches(self):
        control = {"control": png("web")}
        self.assertTrue(checkpoint.valid_png(control["control"]))
        for label, data in self.malformed().items():
            with self.subTest(label):
                self.assertFalse(checkpoint.valid_png(data))
                self.repo.git("checkout", "-q", "-B", "work", self.base)
                self.publish(web=data)
                head = self.repo.commit("Publish (Refs #9001)")
                self.repo.git("checkout", "-q", "main")
                violations = checkpoint.screen_violations(self.root, self.base, head, self.screens)
                self.assertTrue(any(v.startswith("docs/images/web.png: ") for v in violations), violations)

    def test_screenshots_need_pillow_to_be_checked(self):
        with patch.dict(sys.modules, {"PIL": None}):
            with self.assertRaisesRegex(checkpoint.Usage, "Pillow is required"):
                checkpoint.valid_png(png("web"))

    def target_registers(self):
        """The target registers a screen in the generator only, while a branch from the old base adds its PNG."""
        self.repo.git("checkout", "-q", "main")
        self.repo.write("tools/registered.txt", "fresh")
        self.repo.write("changes/9002.toml", fragment(9002))
        target = self.repo.commit("Register a screen (Refs #9002)")
        return target

    def test_a_feature_cannot_publish_a_screen_only_the_target_registers(self):
        files = {"docs/images/fresh.png": png("fresh"), "changes/9001.toml": fragment(9001)}
        head = self.branch("early", files)
        target = self.target_registers()
        with patch.object(checkpoint, "expected_screens", side_effect=self.registered):
            kind, violations = checkpoint.check_pr(self.root, target, head, run=stub)
        self.assertEqual(kind, "checkpoint")
        self.assertTrue(any(v.startswith("docs/images/fresh.png") for v in violations), violations)

    def registered(self, folder):
        extra = Path(folder, "tools/registered.txt")
        return dict(self.screens) | ({extra.read_text(): source("x")} if extra.exists() else {})

    def test_a_handbook_png_still_passes_when_the_target_registers_another_screen(self):
        head = self.branch(
            "handbook", {"docs/images/diagram.png": "x", "changes/9001.toml": fragment(9001)}
        )
        target = self.target_registers()
        with patch.object(checkpoint, "expected_screens", side_effect=self.registered):
            self.assertEqual(checkpoint.check_pr(self.root, target, head, run=stub), ("feature", []))

    def test_an_ancestor_without_a_screen_listing_does_not_hide_the_current_generator(self):
        head = self.branch(
            "old", {"docs/images/fresh.png": png("fresh"), "changes/9001.toml": fragment(9001)}
        )
        target = self.target_registers()

        def listed(folder):
            if Path(folder, "tools/registered.txt").exists():
                return self.registered(folder)
            raise checkpoint.Violation("--sources is unknown to this generator")

        with patch.object(checkpoint, "expected_screens", side_effect=listed):
            kind, violations = checkpoint.check_pr(self.root, target, head, run=stub)
            self.assertTrue(any(v.startswith("docs/images/fresh.png") for v in violations), violations)
            handbook = self.branch(
                "old-handbook", {"docs/images/diagram.png": "x", "changes/9001.toml": fragment(9001)}
            )
            self.assertEqual(checkpoint.check_pr(self.root, target, handbook, run=stub), ("feature", []))


class ReviewRoundThirteenTests(Base):
    """Regression tests for the review of 85d73bf."""

    LINKED = "See [the dashboard guide](docs/web.md) for the new navigation."

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checkpoint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_note_fields_are_plain_text(self):
        good = fragment(9001)
        for key, value in (
            ("text", self.LINKED),
            ("text", "![shot](images/web.png) shows it."),
            ("text", "Open [guide][ref] now."),
            ("text", "[ref]: web.md"),
            ("text", "> [guide]: docs/web.md\n> See the [guide] for help."),
            ("text", "- [guide]: docs/web.md\nSee [guide]."),
            ("text", "1. [guide]: docs/web.md\nSee [guide]."),
            ("text", ">  > * [guide]: docs/web.md"),
            ("text", "See the guide.\r[guide]: docs/web.md\rSee [guide]."),
            ("text", "See the guide.\r\n[guide]: docs/web.md\r\nSee [guide]."),
            ("text", "See the guide.\n[guide]: docs/web.md\nSee [guide]."),
            ("text", "Use <a href='x'>this</a>."),
            ("label", "[Alpha](web.md)"),
            ("command", "dailies x <b>"),
        ):
            with self.subTest(key=key, value=value):
                bad = good.replace(
                    {
                        "text": 'text = "Text 9001."',
                        "label": 'label = "Alpha9001"',
                        "command": 'command = "dailies x"',
                    }[key],
                    f"{key} = {json.dumps(value)}",
                )
                problems = checkpoint.parse("9001.toml", bad.encode())[1]
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(f"{key} is plain text", problems[0])
        plain = good.replace("Text 9001.", "Run `dailies x [OPTIONS]` for a < b and a > b, see [1].")
        self.assertEqual(checkpoint.parse("9001.toml", plain.encode())[1], [])

    def test_title_and_link_action_are_plain_text(self):
        good = fragment(9001)
        for what, old, new, expect in (
            ("title", 'title = "Title"', 'title = "[Dashboard guide](docs/web.md)"', "title is plain text"),
            (
                "action",
                '"Read it"',
                '"Open the guide](docs/web.md) or [browse"',
                "link action text is plain text",
            ),
            ("bracket", '"Read it"', '"Press ] to expand"', "link action text is plain text"),
            ("open bracket", '"Read it"', '"Press [ to expand"', "link action text is plain text"),
            ("backslash", '"Read it"', '"Read it\\\\"', "link action text is plain text"),
        ):
            with self.subTest(what=what):
                self.assertIn(old, good)
                problems = checkpoint.parse("9001.toml", good.replace(old, new).encode())[1]
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(expect, problems[0])

    def test_a_title_override_must_be_plain_text(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        for value in ("[Dashboard guide](docs/web.md)", "  ", "<b>x</b>"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(checkpoint.Violation, "--title is plain text"),
            ):
                checkpoint.plan(self.root, date="2026-12-19", title=value)

    def test_a_feature_with_a_markdown_link_in_its_text_is_refused_and_a_merged_copy_repairs(self):
        linked = fragment(9001).replace("Text 9001.", self.LINKED)
        head = self.branch("linked", {"changes/9001.toml": linked})
        kind, violations = self.check(head)
        self.assertEqual(kind, "feature")
        self.assertEqual(len(violations), 1, violations)
        self.assertIn("changes/9001.toml: change 1: text is plain text", violations[0])
        self.repo.git("checkout", "-q", "main")
        self.repo.write("changes/9001.toml", linked)
        self.base = self.repo.commit("Merged before the rule (Refs #9001)")
        self.assertEqual(
            checkpoint.invalid_names({"9001.toml": linked.encode()}, "", lambda *_: None), {"9001.toml"}
        )
        with self.assertRaisesRegex(checkpoint.Violation, "text is plain text"):
            checkpoint.plan(self.root, date="2026-12-19")
        repair = self.branch("repair", {"changes/9001.toml": fragment(9001)})
        self.assertEqual(self.check(repair), ("feature", []))

    def test_a_block_quoted_reference_definition_is_refused_and_a_merged_copy_repairs(self):
        quoted = "> [guide]: docs/web.md\\n> See the [guide] for help."
        self.refuse_then_repair("Text 9001.", quoted, "text is plain text")

    def test_a_new_label_cannot_link_to_a_generated_page(self):
        read = lambda path: b"## Get started\n"  # noqa: E731
        page = checkpoint.pages(read)
        for target in ("commands.md#get-started", "changelog.md#get-started"):
            with self.subTest(target=target):
                self.assertIn("is generated at the checkpoint", checkpoint.target_problem(page, target))
        self.assertIsNone(checkpoint.target_problem(page, "web.md#get-started"))
        bad = fragment(9001).replace('"web.md#it"', '"commands.md#get-started"')
        self.assertNotEqual(bad, fragment(9001))
        head = self.branch("generated-link", {"changes/9001.toml": bad})
        kind, violations = self.check(head)
        self.assertEqual(kind, "feature")
        self.assertTrue(any("is generated at the checkpoint" in v for v in violations), violations)

    def refuse_then_repair(self, old, new, expect):
        bad = fragment(9001).replace(old, new)
        head = self.branch("marked", {"changes/9001.toml": bad})
        kind, violations = self.check(head)
        self.assertEqual(kind, "feature")
        self.assertEqual(len(violations), 1, violations)
        self.assertIn(expect, violations[0])
        self.repo.git("checkout", "-q", "main")
        self.repo.write("changes/9001.toml", bad)
        self.base = self.repo.commit("Merged before the rule (Refs #9001)")
        self.assertEqual(
            checkpoint.invalid_names({"9001.toml": bad.encode()}, "", lambda *_: None), {"9001.toml"}
        )
        repair = self.branch("repair", {"changes/9001.toml": fragment(9001)})
        self.assertEqual(self.check(repair), ("feature", []))

    def test_a_feature_with_markup_in_its_title_is_refused_and_a_merged_copy_repairs(self):
        self.refuse_then_repair(
            'title = "Title"', 'title = "[Dashboard guide](docs/web.md)"', "title is plain text"
        )

    def test_a_feature_with_markup_in_its_link_action_is_refused_and_a_merged_copy_repairs(self):
        self.refuse_then_repair(
            '"Read it"', '"Open the guide](docs/web.md) or [browse"', "link action text is plain text"
        )

    def test_a_bracket_in_a_link_action_is_refused_and_a_merged_copy_repairs(self):
        self.refuse_then_repair('"Read it"', '"Press ] to expand"', "link action text is plain text")

    def test_a_trailing_backslash_in_a_link_action_is_refused_and_a_merged_copy_repairs(self):
        self.refuse_then_repair('"Read it"', '"Read it\\\\"', "link action text is plain text")

    def test_text_that_changes_the_note_structure_is_refused(self):
        good = fragment(9001)
        for what, old, new, expect in (
            (
                "fence in text",
                'text = "Text 9001."',
                'text = "Copy the example:\\n\\n```sh\\ndailies web --demo"',
                "text is one line",
            ),
            ("fence start", 'text = "Text 9001."', 'text = "```sh"', "text cannot start with a code fence"),
            ("tilde fence", 'text = "Text 9001."', 'text = "~~~"', "text cannot start with a code fence"),
            ("backtick command", 'command = "dailies x"', 'command = "`"', "command is plain text without"),
            ("line separator", 'label = "Alpha9001"', 'label = "A\\u2028B"', "label is one line"),
            ("title break", 'title = "Title"', 'title = "A\\nB"', "title is one line"),
            (
                "link break",
                '"Read it"',
                '"Read the guide\\n\\nfor details"',
                "link action text is one line",
            ),
        ):
            with self.subTest(what=what):
                self.assertIn(old, good)
                problems = checkpoint.parse("9001.toml", good.replace(old, new).encode())[1]
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(expect, problems[0])

    def test_a_title_override_cannot_break_the_note_structure(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        with self.assertRaisesRegex(checkpoint.Violation, "--title is one line"):
            checkpoint.plan(self.root, date="2026-12-19", title="A\nB")

    def test_a_feature_with_a_fenced_example_is_refused_and_a_merged_copy_repairs(self):
        self.refuse_then_repair(
            'text = "Text 9001."',
            'text = "Copy the example:\\n\\n```sh\\ndailies web --demo"',
            "text is one line",
        )

    def test_a_line_break_in_a_link_action_is_refused_and_a_merged_copy_repairs(self):
        self.refuse_then_repair('"Read it"', '"Read the guide\\n\\nfor details"', "is one line")

    def test_the_documented_guard_names_the_target_tip(self):
        for name in ("AGENTS.md", "CONTRIBUTING.md"):
            text = (Path(checkpoint.__file__).parent.parent / name).read_text(encoding="utf-8")
            with self.subTest(name=name):
                self.assertIn('--base "$(git rev-parse origin/main)"', text)
                self.assertNotIn("merge-base origin/main", text)

    def test_the_merge_base_hides_what_the_target_tip_reveals(self):
        head = self.branch(
            "early", {"docs/images/fresh.png": png("fresh"), "changes/9001.toml": fragment(9001)}
        )
        target = self.target_registers()

        def registered(folder):
            extra = Path(folder, "tools/registered.txt")
            return dict(self.screens) | ({extra.read_text(): source("x")} if extra.exists() else {})

        with patch.object(checkpoint, "expected_screens", side_effect=registered):
            kind, violations = checkpoint.check_pr(self.root, target, head, run=stub)
        self.assertEqual(kind, "checkpoint")
        self.assertTrue(any(v.startswith("docs/images/fresh.png") for v in violations), violations)

    def target_registers(self):
        self.repo.git("checkout", "-q", "main")
        self.repo.write("tools/registered.txt", "fresh")
        self.repo.write("changes/9002.toml", fragment(9002))
        return self.repo.commit("Register a screen (Refs #9002)")

    def test_a_git_failure_is_fatal_for_a_feature_and_a_checkpoint_alike(self):
        feature = self.branch("ok", {"changes/9001.toml": fragment(9001)})
        self.repo.git("checkout", "-q", "main")
        self.repo.write("changes/9002.toml", fragment(9002))
        self.base = self.repo.commit("Fragment (Refs #9002)")
        self.repo.git("checkout", "-q", "-b", "cp")
        checkpoint.apply(self.root, date="2026-12-18", run=stub)
        release_head = self.repo.commit("Checkpoint (Refs #9002)")
        self.repo.git("checkout", "-q", "main")
        real = subprocess.run
        fatal = subprocess.CompletedProcess([], 129, b"", b"error: unknown option `write-tree'\n")

        def fake(command, *args, **kwargs):
            return fatal if "merge-tree" in command else real(command, *args, **kwargs)

        for label, head in (("feature", feature), ("checkpoint", release_head)):
            with self.subTest(label), patch.object(checkpoint.subprocess, "run", fake):
                code, out, err = self.run_main("check-pr", "--json", "--base", self.base, "--head", head)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("git merge-tree failed. error: unknown option", err)


class ScreenFingerprintTests(unittest.TestCase):
    def setUp(self):
        from tools import screens

        self.screens = screens
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "web.png").write_bytes(b"png")
        self.manifest = self.folder / "screens.json"
        self.pages = {"web": "page", "added": "new page"}
        hashed = {
            "web": {
                "source": hashlib.sha256(b"page").hexdigest(),
                "image": hashlib.sha256(b"png").hexdigest(),
            }
        }
        self.manifest.write_text(json.dumps(hashed))
        self.hashed = hashed

    def run_fingerprints(self, *, pending, refreshed=False):
        return self.screens.fingerprints(
            self.pages, self.folder, self.manifest, refreshed=refreshed, pending=pending
        )

    def test_a_new_screen_waits_for_the_checkpoint_when_a_fragment_is_pending(self):
        fingerprint, unpublished = self.run_fingerprints(pending=1)
        self.assertEqual(fingerprint, self.hashed)
        self.assertEqual(unpublished, ["added"])

    def test_a_new_screen_without_a_fragment_is_fatal(self):
        with self.assertRaisesRegex(SystemExit, "Missing screenshot added.png"):
            self.run_fingerprints(pending=0)

    def test_a_missing_published_screenshot_is_fatal_even_with_a_fragment(self):
        (self.folder / "web.png").unlink()
        with self.assertRaisesRegex(SystemExit, "Missing screenshot web.png"):
            self.run_fingerprints(pending=1)

    def test_a_screen_still_missing_after_a_refresh_is_fatal(self):
        with self.assertRaisesRegex(SystemExit, "Missing screenshot added.png"):
            self.run_fingerprints(pending=1, refreshed=True)

    def test_a_refresh_with_every_png_present_covers_the_new_screen(self):
        (self.folder / "added.png").write_bytes(b"new")
        fingerprint, unpublished = self.run_fingerprints(pending=1, refreshed=True)
        self.assertEqual(sorted(fingerprint), ["added", "web"])
        self.assertEqual(unpublished, [])


class CommandTests(Base):
    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checkpoint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_a_non_utf8_file_name_is_a_controlled_error_not_a_traceback(self):
        self.repo.git("checkout", "-q", "-b", "odd", self.base)
        self.repo.write("changes/9001.toml", internal(9001))
        self.repo.git("add", "changes/9001.toml")
        blob = self.repo.git("hash-object", "-w", "--stdin", data=b"x")
        # Raw name bytes go in through the index: a filesystem may refuse such a name, and argv may not carry it
        self.repo.git(
            "update-index", "-z", "--index-info", data=f"100644 {blob}\tdocs/caf".encode() + b"\xe9.png\0"
        )
        self.repo.git("commit", "-q", "--no-verify", "-m", "Asset (Refs #9001 and #606)")
        head = self.repo.sha()
        code, out, err = self.run_main("check-pr", "--base", self.base, "--head", head, "--json")
        expected = "docs/caf\\xe9.png: the file name is not valid UTF-8. Rename it so the pull request can be checked"
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), {"result": "fail", "kind": "feature", "violations": [expected]})
        self.assertEqual(err, expected + "\n")
        self.assertNotIn("Traceback", err)

    def test_git_path_bytes_survive_and_escape_the_same_way_on_every_platform(self):
        raw = b"docs/caf\xe9 \\ \xc3\xa9\xff.png"
        path = checkpoint.git_path(raw)
        self.assertTrue(checkpoint.invalid_bytes(path))
        self.assertEqual(path.encode("utf-8", "surrogateescape"), raw)
        self.assertEqual(checkpoint.escaped_path(path), "docs/caf\\xe9 \\\\ \u00e9\\xff.png")
        self.assertFalse(checkpoint.invalid_bytes(checkpoint.git_path("docs/caf\u00e9.md".encode())))

    def test_a_unicode_file_name_is_still_checked_normally(self):
        head = self.branch(
            "uni", {"changes/9001.toml": internal(9001), "docs/caf\u00e9.md": "# Caf\u00e9\n"}
        )
        code, out, err = self.run_main("check-pr", "--base", self.base, "--head", head, "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {"result": "pass", "kind": "feature", "violations": []})

    def test_check_pr_exit_codes_and_json(self):
        good = self.branch("good", {"changes/9001.toml": fragment(9001)})
        code, out, err = self.run_main("check-pr", "--base", self.base, "--head", good)
        self.assertEqual((code, out, err), (0, "", ""))
        code, out, _ = self.run_main("check-pr", "--base", self.base, "--head", good, "--json")
        self.assertEqual(json.loads(out), {"result": "pass", "kind": "feature", "violations": []})
        self.repo.git("checkout", "-q", "main")
        bad = self.branch("bad", {"CHANGELOG.md": "x\n"})
        code, out, err = self.run_main("check-pr", "--base", self.base, "--head", bad, "--json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["result"], "fail")
        self.assertIn("CHANGELOG.md", err)
        code, _, err = self.run_main("check-pr", "--base", "x", "--head", bad)
        self.assertEqual(code, 2)
        self.assertIn("full git SHAs", err)

    def test_preview_and_apply(self):
        self.repo.write("changes/9001.toml", fragment(9001))
        self.repo.commit("Fragment (Refs #9001)")
        self.assertEqual(self.run_main("preview", "--date", "bad")[0], 2)
        code, out, err = self.run_main("preview", "--date", "2026-12-18")
        self.assertEqual(code, 0)
        self.assertIn("0.1.0.dev2 (Preview) Title", out)
        self.assertIn("Fragments: 9001.toml", out)
        self.assertIn("Release date 2026-12-18", err)
        self.assertEqual(self.repo.git("status", "--porcelain"), "")
        self.assertEqual(self.run_main("apply", "--version", "0.0.1")[0], 1)
        today = self.run_main("preview")[2]
        self.assertRegex(today, r"Release date \d{4}-\d{2}-\d{2}")
        captured = []
        with (
            patch.object(checkpoint, "generate", stub),
            patch.object(checkpoint, "capture", captured.append),
        ):
            code, out, _ = self.run_main("apply", "--date", "2026-12-18")
            self.assertEqual(code, 0)
            self.assertIn("Wrote 0.1.0.dev2 (Preview)", out)
            self.assertIn("review the refreshed images", out)
            self.assertEqual(captured, [Path(".")])
            self.repo.git("checkout", "--", ".")
            code, out, _ = self.run_main("apply", "--date", "2026-12-18", "--no-screens")
        self.assertEqual(code, 0)
        self.assertIn("Next: python -m tools.screens --refresh", out)
        self.assertEqual(len(captured), 1)


class ModuleTests(unittest.TestCase):
    def test_the_module_runs_as_a_command(self):
        root = Path(__file__).resolve().parents[1]
        done = subprocess.run(
            [sys.executable, "-B", "-m", "tools.checkpoint", "check-pr", "--base", "x", "--head", "y"],
            cwd=root,
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("full git SHAs", done.stderr)


class RealRepositoryTests(unittest.TestCase):
    def test_apply_produces_a_verifiable_release(self):
        root = Path(__file__).resolve().parents[1]
        listing = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root,
            capture_output=True,
            check=True,
        ).stdout.decode()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in filter(None, listing.split("\0")):
                if (root / name).is_file():
                    (folder / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(root / name, folder / name)
            (folder / "changes").mkdir(exist_ok=True)
            for old in (folder / "changes").glob("*.toml"):
                old.unlink()
            (folder / "changes" / "9001.toml").write_text(
                fragment(
                    9001, title="Sample", link='["Read task status", "web.md#read-task-status"]'
                ).replace("Alpha9001", "Status icons")
            )
            # A stable release has no next preview number, so name one.
            current = tomllib.loads((folder / "pyproject.toml").read_text())["project"]["version"]
            major, minor, micro = current.split(".")[:3]
            version = None if ".dev" in current else f"{major}.{minor}.{int(micro) + 1}.dev0"
            # The generators run against a copy that is deleted afterwards. Do not measure it.
            unmeasured = {k: v for k, v in os.environ.items() if not k.startswith("COVERAGE_")}
            with patch.dict(os.environ, unmeasured, clear=True):
                info, written = checkpoint.apply(folder, date="2026-12-19", version=version, refs=False)
            self.assertEqual(info["status"], "Preview")
            code = (
                "import json; from dailies.changelog import RELEASES; from dailies import __version__;"
                "print(json.dumps([__version__, RELEASES[0]['version'], RELEASES[0]['issues']]))"
            )
            done = subprocess.run(
                [sys.executable, "-B", "-c", code],
                cwd=folder,
                env={**unmeasured, "PYTHONPATH": str(folder)},
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(
                json.loads(done.stdout), [info["version"], info["version"], {"Status icons": 9001}]
            )
            self.assertIn(info["version"], (folder / "docs/commands.md").read_text())


class ReferencePendingTests(unittest.TestCase):
    def test_stale_generated_files_fail_unless_a_fragment_is_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "docs").mkdir()
            (folder / "dailies/static").mkdir(parents=True)
            (folder / "SKILL.md").write_bytes(b"skill")
            (folder / "opencode.ts").write_text("export {}\n")
            (folder / "docs/features.md").write_text("**Guide build · old**\n")
            reference.main([], root=folder)
            reference.main(["--check"], root=folder)
            (folder / "SKILL.md").write_bytes(b"changed skill")
            with self.assertRaisesRegex(SystemExit, "dailies/SKILL.md"):
                reference.main(["--check"], root=folder)
            (folder / "changes").mkdir()
            (folder / "changes/5.toml").write_text(internal(5))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                reference.main(["--check"], root=folder)
            self.assertIn("1 pending fragment; generated files are checked", err.getvalue())
            self.assertIn("Stale until the next checkpoint: dailies/SKILL.md", err.getvalue())
            (folder / "changes/5.toml").unlink()
            (folder / "SKILL.md").write_bytes(b"skill")
            (folder / "opencode.ts").write_text("export const changed = 1\n")
            with self.assertRaisesRegex(SystemExit, "Update dailies/opencode.ts with"):
                reference.main(["--check"], root=folder)

    def test_generation_errors_still_fail_with_a_pending_fragment(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "docs").mkdir()
            (folder / "dailies/static").mkdir(parents=True)
            (folder / "SKILL.md").write_bytes(b"skill")
            (folder / "opencode.ts").write_text("export {}\n")
            (folder / "docs/features.md").write_text("**Guide build · old**\n")
            reference.main([], root=folder)
            (folder / "changes").mkdir()
            (folder / "changes/5.toml").write_text(internal(5))
            (folder / "docs/features.md").write_text("no marker\n")
            with self.assertRaisesRegex(ValueError, "guide build marker"):
                reference.main(["--check"], root=folder)
            (folder / "docs/features.md").write_text("**Guide build · old**\n")
            first = next(iter(reference.GROUPS))
            with patch.dict(reference.GROUPS, {first: ""}):
                with self.assertRaisesRegex(ValueError, "Update the groups"):
                    reference.main(["--check"], root=folder)


if __name__ == "__main__":
    unittest.main()
