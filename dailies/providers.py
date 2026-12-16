"""Assistant metadata shared by the CLI and the native hook entry point."""

from dataclasses import dataclass
from pathlib import Path

PHASES = ("before", "after", "failure")


@dataclass(frozen=True)
class Assistant:
    name: str
    command: tuple
    directory: str

    @property
    def skill(self):
        return Path(self.directory, "skills", "dailies", "SKILL.md")


# A single skill serves assistants that share the .agents discovery path.
PROVIDERS = {
    "claude": Assistant("Claude Code", ("claude",), ".claude"),
    "opencode": Assistant("OpenCode", ("opencode",), ".agents"),
    "codex": Assistant("Codex", ("codex",), ".agents"),
    "kiro": Assistant("Kiro", ("kiro-cli", "chat"), ".kiro"),
    "copilot": Assistant("GitHub Copilot", ("copilot",), ".agents"),
}


def provider_id(value):
    value = value.lower()
    return "copilot" if value == "ghcp" else value
