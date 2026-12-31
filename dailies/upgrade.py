"""The words for data that an earlier release saved, shared by the pages, the CLI and MCP."""

from . import __version__
from .tracker import Error

# The data records its format, not the release that wrote it.
FORMATS = {4: "0.2", 5: "0.3"}


def guide(schema: int) -> dict:
    release = FORMATS.get(schema)
    format_name = f"the format Dailies {release} used" if release else "an older format"
    return dict(
        title="Upgrade your data to see it",
        problem=f"Your data is in {format_name}, so Dailies {__version__} won’t show it until you upgrade it.",
        safe="Nothing is lost, and nothing has changed.",
        before=(
            f"Close anything that still uses an older Dailies. Run both commands with Dailies {__version__}, "
            "which you can check with dailies --version. If you set DAILIES_DB, set it the same way first."
        ),
        steps=[
            dict(text="Back up your data.", command="dailies backup ~/dailies-before-upgrade.db"),
            dict(text="Upgrade your data.", command="dailies watch --once"),
        ],
        notes=[
            "If a command fails, your data is kept. Fix what it reports and run it again. "
            "Don’t upgrade without a backup.",
            "If the backup file already exists, keep it and pick a new name.",
            "After the upgrade, older Dailies versions can’t open this data.",
        ],
        after="After step 2, an open Dailies page shows your work by itself. You don’t need to refresh.",
    )


def words(schema: int) -> str:
    text = guide(schema)
    steps = [
        f"{number}. {step['text']}\n   {step['command']}" for number, step in enumerate(text["steps"], 1)
    ]
    return "\n".join([text["problem"], text["safe"], text["before"], *steps, *text["notes"], text["after"]])


class Outdated(Error):
    """A read refused data that only an upgrade can show. The data stays as it is."""

    def __init__(self, schema: int):
        super().__init__(words(schema))
        self.guide = guide(schema)
