"""tools/design.py finds colors and fonts that DESIGN.md doesn't list, and leaves everything else alone."""

import contextlib
import importlib.util
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("design_check", ROOT / "tools" / "design.py")
design = importlib.util.module_from_spec(spec)
spec.loader.exec_module(design)
RULES = (ROOT / "DESIGN.md").read_text(encoding="utf-8")


def found(name, text):
    return design.outside(name, text, RULES)


def run(root, *argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = design.main(list(argv), root)
    return code, out.getvalue()


class DesignCheck(unittest.TestCase):
    def test_this_repository_passes(self):
        code, said = run(ROOT)
        self.assertEqual(code, 0, said)

    def test_the_instructions_send_assistants_to_the_rules(self):
        self.assertIn("(DESIGN.md)", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))
        claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue("@AGENTS.md" in claude or "(DESIGN.md)" in claude)

    def test_the_example_page_follows_the_rules(self):
        page = (ROOT / "tools" / "design-example.html").read_text(encoding="utf-8")
        self.assertEqual(found("design-example.html", page), {})
        self.assertIn("(tools/design-example.html)", RULES)
        for word in ("needs you", "working", "waiting", "stuck", "done", "not started"):
            shape = re.search(rf"^{word} +(<.+)$", RULES, re.M).group(1)
            self.assertIn(
                f'<symbol id="{word.replace(" ", "-")}" viewBox="0 0 20 20">{shape}</symbol>', page
            )
        colors = re.compile(r"(--[a-z0-9-]+): (#[0-9a-f]{6}|light-dark\([^)]+\));")
        rules, used = dict(colors.findall(RULES)), dict(colors.findall(page))
        self.assertEqual(used, {name: rules.get(name, "#f3ede1") for name in used})

    def test_it_finds_a_typed_color_in_every_form(self):
        for value, name in {
            "#abc": "#aabbcc",
            "#ABCDEF": "#abcdef",
            "#abcdef80": "#abcdef",
            "rgb(1, 2, 3)": "#010203",
            "rgba(1,2,3,.4)": "#010203",
            "rgb(1 2 3 / 40%)": "#010203",
            "hsl(210 50% 50%)": "hsl(210 50% 50%)",
            "oklch(60% 0.1 200)": "oklch(60% 0.1 200)",
            "1px solid red": "red",
            "light-dark(#f3ede1, white)": "white",
            "var(--ink, #123456)": "#123456",
        }.items():
            with self.subTest(value):
                self.assertEqual(found("a.css", "a {\n  border: %s;\n}" % value), {name: [2]})

    def test_it_reads_pages_scripts_and_python(self):
        self.assertEqual(
            found("a.html", '<style>a{color:#123}</style>\n<p style="color:#456">'),
            {"#112233": [1], "#445566": [2]},
        )
        self.assertEqual(
            found("a.html", '<svg fill="white"><stop stop-color="#7cd1b8"/>'),
            {"white": [1], "#7cd1b8": [1]},
        )
        self.assertEqual(
            found("a.js", 'e.style = {backgroundColor: "#fff"};\nconst c = ["#2563eb"];'),
            {"#ffffff": [1], "#2563eb": [2]},
        )
        self.assertEqual(found("a.py", 'S = """\nh1{color:gray}"""'), {"gray": [2]})
        self.assertEqual(
            found("a.js", "const i = \"url('data:image/svg+xml,fill=%23ff0000')\""), {"#ff0000": [1]}
        )

    def test_it_finds_a_font_in_every_form(self):
        self.assertEqual(found("a.css", "a { font: 600 14px/1.4 Inter, sans-serif; }"), {"font inter": [1]})
        self.assertEqual(
            found("a.css", 'a { font-family: "Comic Sans MS", Georgia; }'), {"font comic sans ms": [1]}
        )
        self.assertEqual(found("a.css", ":root { --body: Roboto, sans-serif; }"), {"font roboto": [1]})
        self.assertEqual(
            found("a.css", "a { font: 800 clamp(34px, 4vw, 56px)/1.05 Lobster; }"), {"font lobster": [1]}
        )
        self.assertEqual(
            found("a.js", 'x.style.fontFamily = "Inter";\nc.font = "12px Arial";'),
            {"font inter": [1], "font arial": [2]},
        )

    def test_a_font_in_an_attribute_ends_with_the_attribute(self):
        for text, fonts in {
            "<p style=\"font-family: 'Rethink Sans'\">Hi</p>": {},
            "<p style='font-family: \"Rethink Sans\", serif' class='a'>Hi</p>": {},
            '<p style="font: 600 14px Georgia">Hi, all</p>': {},
            'e.innerHTML = "<p style=\\"font-family:Georgia\\">Hi</p>";': {},
            "<p style=\"font-family: 'Lobster', serif\">Hi</p>": {"font lobster": [1]},
            '<text font-family="Inter, serif">Hi</text>': {"font inter": [1]},
            'const s = {"font-family": "Inter, serif"};': {"font inter": [1]},
            """x = 'font-family:"Inter",serif';""": {"font inter": [1]},
        }.items():
            with self.subTest(text):
                self.assertEqual(found("a.js", text), fonts)

    def test_the_design_itself_is_fine(self):
        for text in (
            "a { color: var(--ink); background: rgba(26, 46, 26, .5); border: 1px solid #F3EDE1; }",
            'a { font: 700 16px/1.4 "Rethink Sans", system-ui, sans-serif; font-family: inherit; }',
            "a { font: 800 27px/1.2 var(--headline); color: color-mix(in srgb, var(--ink) 9%, transparent); }",
            "a { white-space: nowrap; color: currentColor; background: var(--green); }",
            "#add .face, a:hover #fade { color: inherit; } /* was #123456 */",
            "a { fill: url(#abc); background: rgb(from var(--ink) r g b / 50%); }",
        ):
            with self.subTest(text):
                self.assertEqual(found("a.css", text), {})
        for text in (
            'document.querySelector("#add"); const note = "Closes #123 and owner/repo#456";',
            "const color = pick(red), tan = Math.tan(1); el.append('It\\'s red &#8217;');",
            "const fontFamily = chosen; const font = load(12);",
            '<a href="#fade">Gold and olive</a> <a href="#facade">Up</a>',
            'document.querySelector("#abcdef"); // Closes #123456',
        ):
            with self.subTest(text):
                self.assertEqual(found("a.js", text), {})

    def test_old_colors_may_stay_but_never_grow(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "tools").mkdir()
            (root / "DESIGN.md").write_text(RULES, encoding="utf-8")
            settings, page = root / "tools" / "design.json", root / "a.css"
            settings.write_text(json.dumps({"screens": ["*.css"], "known": {"a.css": {"#111111": 2}}}))
            page.write_text("a{color:#111}\nb{color:#111}\n")
            self.assertEqual(run(root)[0], 0)
            page.write_text("a{color:#111}\nb{color:#111}\nc{color:#111}\n")
            code, said = run(root)
            self.assertEqual(code, 1)
            self.assertIn("a.css: #111111 (2 allowed from before, 3 found), line 1, 2, 3", said)
            before = settings.read_text()
            self.assertEqual(run(root, "--lower")[0], 1)
            self.assertEqual(settings.read_text(), before)
            page.write_text("a{color:#111}\n")
            code, said = run(root)
            self.assertEqual(code, 0)
            self.assertIn("--lower", said)
            self.assertEqual(run(root, "--lower")[0], 0)
            self.assertEqual(json.loads(settings.read_text())["known"], {"a.css": {"#111111": 1}})
            (root / "new.css").write_text("a{color:blue}")
            self.assertIn("new.css: blue (not in DESIGN.md), line 1", run(root)[1])
            self.assertEqual(run(root, "--raise")[0], 2)
            settings.write_text(json.dumps({"screens": ["gone/*.css"], "known": {}}))
            with self.assertRaises(SystemExit):
                run(root)


if __name__ == "__main__":
    # The "N/N passed" line is what the test runners in the sister repositories read.
    result = unittest.main(exit=False).result
    bad = len(result.failures) + len(result.errors)
    print(f"{result.testsRun - bad}/{result.testsRun} passed")
    sys.exit(bool(bad))
