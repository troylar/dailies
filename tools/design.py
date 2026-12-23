#!/usr/bin/env python3
"""Fail when a screen uses a color or font that DESIGN.md doesn't list.

    python3 tools/design.py            check every screen
    python3 tools/design.py --lower    after a cleanup, lower the counts of old colors and fonts still in use

DESIGN.md holds the allowed colors (its css block) and fonts (its fonts block). tools/design.json says which files are
screens and how many times each older color or font may still appear. Those counts only go down.
The same file is in the Sightline, Flightdeck and Dailies repositories: change all three together.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMED = """aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood
cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray
darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue
firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew
hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid
mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise
palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown
salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan
teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen"""
NAMED_COLOR = re.compile(r"(?<![\w$.#-])(" + "|".join(NAMED.split()) + r")(?![\w(.-])", re.I)
HEX = re.compile(r"(?<![&\w])(?:#|%23)([0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\w-])", re.I)
FUNCTION = re.compile(r"(?<![\w-])(rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(([^()]*)\)", re.I)
# A property that takes a color, then its value: CSS, an SVG or style attribute, or a JavaScript style object.
COLORED = re.compile(
    r"(?<![\w-])((?:[a-z]+-)*color|background(?:-image)?|border(?:-[a-z-]+)?|outline|fill|stroke|(?:box|text)-shadow"
    r"|[a-z]+Color|boxShadow|textShadow|--[\w-]+)[\"']?(?:\s*[:=]\s*(?=[\"'])|\s*:)\s*(\"[^\"\n]*\"|'[^'\n]*'|[^;{}\"'`\n]*)"
)
FONT = re.compile(r"(?<![\w-])(font-family|fontFamily|font)[\"']?\s*[:=]\s*")
FONT_TOKEN = re.compile(
    r"(?<![\w-])--[\w-]+\s*:\s*([^;{}]*,\s*(?:sans-serif|serif|monospace|cursive|fantasy))\s*(?=[;}])"
)
FONT_SIZE = re.compile(
    r"(?:[\d.]+(?:px|pt|rem|em|vw|%)|\))(?:\s*/\s*(?:[\d.]+\w*|var\([^)]*\)))?\s+(?=[\"'\w-])"
)
# The value of a font property inside a longer string. It ends where the string or tag around it does.
FONT_VALUE = re.compile(r"(?:\\?([\"'])[\w -]+\\?\1|[^;{}<>`\"'\n\\])*")
# Code that names an element of the page, or a link to one, rather than a color.
ELEMENT = re.compile(r"(?:querySelector(?:All)?|closest|matches|\$+)\(\s*[\"'`]$|href\s*=\s*[\"']$")
KEYWORDS = {"inherit", "initial", "unset", "revert", "revert-layer"}


def blocks(design: str, name: str) -> str:
    found = re.search(rf"^```{name}\n(.*?)^```", design, re.S | re.M)
    if not found:
        raise SystemExit(f"DESIGN.md needs a ```{name} block")
    return found[1]


def allowed(design: str) -> tuple[set[str], set[str]]:
    colors = {"#" + wide(m[1]) for m in HEX.finditer(blocks(design, "css"))}
    fonts = {line.strip().lower() for line in blocks(design, "fonts").splitlines() if line.strip()}
    return colors, fonts


def wide(digits: str) -> str:
    """Six digits for any hex color. See-through versions of a color count as that color."""
    digits = digits.lower()
    return "".join(c * 2 for c in digits[:3]) if len(digits) < 6 else digits[:6]


def blank(text: str) -> str:
    """Spaces in place of text, so offsets and line numbers stay right."""
    return re.sub(r"[^\n]", " ", text)


def parts(path: str, text: str):
    """(is CSS, text) for each language in a file, with everything else blanked."""
    if path.endswith(".css"):
        styles = [(0, len(text))]
    else:
        styles = [m.span(1) for m in re.finditer(r"<style[^>]*>(.*?)</style>", text, re.S | re.I)]
    css, rest, at = "", "", 0
    for start, end in styles:
        css += blank(text[at:start]) + text[start:end]
        rest += text[at:start] + blank(text[start:end])
        at = end
    css += blank(text[at:])
    rest += text[at:]
    yield True, re.sub(r"/\*.*?\*/", lambda m: blank(m[0]), css, flags=re.S)
    yield False, rest


def colors(css: bool, text: str):
    """(offset, color) for each typed color. The same place can be seen twice."""
    for m in HEX.finditer(text):
        before = text[max(0, m.start() - 5) : m.start()]
        if re.search(r"url\([\"']?$", before):
            continue  # a link to a shape in the page
        if css:
            stop = re.search(r"[;{}]", text[m.end() :])
            if stop and stop[0] == "{":
                continue  # an id in a selector
        elif m[0][0] == "#":
            # An id or an issue number can look the same. Outside a color property, checked below, a color is a whole
            # string of six or eight digits.
            quoted = before[-1:] in tuple("\"'`") and text[m.end() : m.end() + 1] == before[-1:]
            if len(m[1]) < 6 or not quoted or ELEMENT.search(text[max(0, m.start() - 40) : m.start()]):
                continue
        elif len(m[1]) < 6:
            continue
        yield m.start(), "#" + wide(m[1])
    for m in FUNCTION.finditer(text):
        name, inside = m[1].lower(), m[2]
        if "var(" in inside or "$" in inside or not re.search(r"\d", inside):
            continue
        if name.startswith("rgb"):
            numbers = re.findall(r"[\d.]+%?", inside)[:3]
            if len(numbers) < 3:
                continue
            levels = [float(n[:-1]) * 2.55 if n.endswith("%") else float(n) for n in numbers]
            yield m.start(), "#" + "".join(f"{min(255, round(n)):02x}" for n in levels)
        elif name != "color" or re.match(r"\s*(srgb|display-p3|a98|prophoto|rec2020|xyz)", inside):
            yield m.start(), f"{name}({' '.join(inside.split())})".lower()
    for m in COLORED.finditer(text):
        for c in NAMED_COLOR.finditer(m[2]):
            yield m.start(2) + c.start(), c[1].lower()
        if not css:
            for c in HEX.finditer(m[2]):
                if not re.search(r"url\([\"']?$", m[2][: c.start()]):
                    yield m.start(2) + c.start(), "#" + wide(c[1])


def families(value: str):
    for name in re.findall(
        r"\"[^\"]*\"|'[^']*'|(?:var|env)\([^)]*\)|[^,\"']+", value.replace("!important", "")
    ):
        name = name.strip().strip("\\\"'").strip()
        if name and "(" not in name and "$" not in name and name.lower() not in KEYWORDS:
            yield name.lower()


def fonts(css: bool, text: str):
    for m in FONT.finditer(text):
        rest = text[m.end() :]
        if css:
            value = re.match(r"[^;{}]*", rest)[0]
        elif rest[:1] in tuple("\"'`") and (m[1] != "font-family" or re.search(r"[=\"']", m[0])):
            value = rest[1:].split(rest[0], 1)[0].split("\n", 1)[0]
        elif m[1] == "fontFamily":
            continue  # a name in the code, not a font
        else:
            value = FONT_VALUE.match(rest)[0]
        if m[1] == "font":
            size = FONT_SIZE.search(value)
            if not size:
                continue
            value = value[size.end() :]
        for name in families(value):
            yield m.start(), name
    if css:
        for m in FONT_TOKEN.finditer(text):
            for name in families(m[1]):
                yield m.start(), name


def outside(path: str, text: str, design: str) -> dict[str, list[int]]:
    """Each color or font in this file that isn't in the design, with its line numbers."""
    fine_colors, fine_fonts = allowed(design)
    spots = set()
    for css, part in parts(path, text):
        spots |= {(at, c) for at, c in colors(css, part) if c not in fine_colors}
        spots |= {(at, "font " + f) for at, f in fonts(css, part) if f not in fine_fonts}
    found: dict[str, list[int]] = {}
    for at, value in sorted(spots):
        found.setdefault(value, []).append(text.count("\n", 0, at) + 1)
    return found


def scan(root: Path) -> dict[str, dict[str, list[int]]]:
    settings = json.loads((root / "tools" / "design.json").read_text(encoding="utf-8"))
    design = (root / "DESIGN.md").read_text(encoding="utf-8")
    files = {p for glob in settings["screens"] for p in root.glob(glob) if p.is_file()}
    if not files:
        raise SystemExit("tools/design.json names no files that exist, so nothing was checked")
    found = {}
    for file in sorted(files):
        name = file.relative_to(root).as_posix()
        values = outside(name, file.read_text(encoding="utf-8"), design)
        if values:
            found[name] = values
    return found


def main(argv: list[str], root: Path = ROOT) -> int:
    if argv not in ([], ["--lower"]):
        print(__doc__)
        return 2
    settings_file = root / "tools" / "design.json"
    settings = json.loads(settings_file.read_text(encoding="utf-8"))
    known = settings["known"]
    found = scan(root)
    problems = []
    for file, values in found.items():
        for value, lines in values.items():
            limit = known.get(file, {}).get(value, 0)
            if len(lines) > limit:
                where = ", ".join(map(str, lines[:12])) + (", …" if len(lines) > 12 else "")
                was = f"{limit} allowed from before, {len(lines)} found" if limit else "not in DESIGN.md"
                problems.append(f"{file}: {value} ({was}), line {where}")
    if problems:
        print("\n".join(problems))
        print(
            f"\n{len(problems)} colors or fonts are outside the design. Use a name from DESIGN.md, such as var(--ink)."
        )
        return 1
    counts = {f: {v: len(lines) for v, lines in sorted(values.items())} for f, values in found.items()}
    old, now = (sum(sum(v.values()) for v in c.values()) for c in (known, counts))
    if argv:
        settings["known"] = counts
        settings_file.write_text(
            json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    print(f"Every new color and font is in the design. Still to replace from before: {now}.")
    if now < old and not argv:
        print(
            f"That is {old - now} fewer than recorded. Run `python3 tools/design.py --lower` to keep it that way."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
