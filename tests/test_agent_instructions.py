import unittest
from pathlib import Path


class AgentInstructions(unittest.TestCase):
    def test_claude_imports_only_the_shared_build_standard(self):
        root = Path(__file__).resolve().parents[1]
        entry = (root / "CLAUDE.md").read_text(encoding="utf-8").strip()
        self.assertEqual(entry, "@AGENTS.md")
        self.assertTrue((root / entry[1:]).read_text(encoding="utf-8").strip())
