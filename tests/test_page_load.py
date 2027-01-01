"""A page has to arrive whole, and read without gaps. Expected results are written by hand."""

import socket
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from dailies import web

STATIC = Path(web.__file__).with_name("static")
# Tabular digits line times up. Punctuation that is as wide as a digit reads as "2 : 06" and "done ."
PUNCTUATION = {".", ",", ":", ";", "#", "%", "!", "?"}


class Connections(unittest.TestCase):
    def test_a_browser_can_ask_for_every_file_of_a_page_at_once(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            web.server(Path(folder) / "work.db", 0, False) as http,
        ):
            # Nothing is accepting yet, as when every thread is busy. The connections have to wait their turn.
            for _ in range(40):
                self.enterContext(socket.create_connection(("127.0.0.1", http.server_port), timeout=2))


@unittest.skipUnless(find_spec("fontTools") and find_spec("brotli"), "Requires fontTools to read a font")
class Fonts(unittest.TestCase):
    def test_tabular_numbers_leave_punctuation_its_own_width(self):
        from fontTools.ttLib import TTFont

        for path in sorted(STATIC.glob("*.woff2")):
            with self.subTest(path.name), TTFont(path) as font:
                if "GSUB" not in font:
                    continue
                named = {glyph: chr(code) for code, glyph in font.getBestCmap().items()}
                table = font["GSUB"].table
                swapped = set()
                for record in table.FeatureList.FeatureRecord:
                    if record.FeatureTag != "tnum":
                        continue
                    for index in record.Feature.LookupListIndex:
                        for part in table.LookupList.Lookup[index].SubTable:
                            mapping = getattr(getattr(part, "ExtSubTable", part), "mapping", {})
                            swapped.update(named.get(glyph) for glyph in mapping)
                self.assertEqual(swapped & PUNCTUATION, set())
