"""The server's settings. One table defines each one, its default, its range and its explanation.

A settings file, the starter file and the reference all come from that table. An unknown or
unsafe setting stops the server before it starts.
"""

import ipaddress
import json
import os
import re
import stat
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from ..tracker import Error, require
from .access import DAY, KEY_DAYS, KEY_DAYS_MOST, LOG_DAYS_LEAST, LOG_DAYS_MOST, Rules, checked_email
from .sign_in import Lengths

FILE = "DAILIES_SERVER_SETTINGS"
PREFIX = "DAILIES_SERVER_SET_"
PROVIDERS = ("google", "github")
HOST = re.compile(
    r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*"
)
BUCKET = re.compile(r"s3://[a-z0-9][a-z0-9.-]{1,61}[a-z0-9](?:/[A-Za-z0-9._/-]*)?")
SECRET_LIMIT = 4096
Value = str | int | bool


@dataclass(frozen=True)
class Setting:
    name: str
    default: Value | None  # None means that it has no default.
    help: str
    kind: type = str
    least: int = 0
    most: int = 0
    choices: tuple[str, ...] = ()
    required: bool = False
    example: str = ""

    @property
    def variable(self) -> str:
        """The environment variable that replaces this setting, for containers."""
        return PREFIX + self.name.replace(".", "_").upper()

    def check(self, value: object) -> Value:
        words = {str: "text", int: "a whole number", bool: "true or false"}
        require(type(value) is self.kind, f"{self.name} must be {words[self.kind]}.")
        if self.kind is int:
            require(self.least <= value <= self.most, f"Use {self.least} to {self.most} in {self.name}.")
        if self.choices:
            require(value in self.choices, f"Use {', '.join(self.choices)} in {self.name}.")
        return value

    def parse(self, text: str) -> Value:
        """Read a value from an environment variable."""
        if self.kind is bool:
            require(text in ("true", "false"), f"Use true or false in {self.variable}.")
            return text == "true"
        if self.kind is int:
            require(
                text.isascii() and text.isdecimal() and len(text) < 10, f"Use a number in {self.variable}."
            )
            return int(text)
        return text


def number(
    name: str, default: int | None, least: int, most: int, help: str, *, example: str = ""
) -> Setting:
    return Setting(name, default, help, int, least, most, example=example)


def switch(name: str, default: bool, help: str) -> Setting:
    return Setting(name, default, help, bool)


def provider_settings(name: str, title: str) -> tuple[Setting, ...]:
    place = f"sign_in.{name}"
    return (
        switch(f"{place}.enabled", False, f"Let people sign in with {title}."),
        Setting(f"{place}.client_id", None, f"The client ID that {title} gave you."),
        Setting(
            f"{place}.client_secret_file",
            None,
            "A private file that holds the client secret. Never put the secret itself here.",
            example=f"secrets/{name}",
        ),
    )


SETTINGS = (
    Setting(
        "address.owner", None, "The first owner's email address.", required=True, example="you@example.com"
    ),
    Setting(
        "address.url",
        None,
        "The address people open. It needs a name, because passkeys do not work with an IP address.",
        required=True,
        example="https://dailies.example.com",
    ),
    Setting("address.listen", "127.0.0.1", "The IP address to listen on. 127.0.0.1 is this computer only."),
    number("address.port", 8443, 1, 65535, "The port to listen on."),
    Setting(
        "address.certificate",
        None,
        "Your certificate and its chain. Without one, the server makes its own and browsers warn about it.",
        example="certificate.pem",
    ),
    Setting("address.private_key", None, "The certificate's private key.", example="private-key.pem"),
    *provider_settings("google", "Google"),
    *provider_settings("github", "GitHub"),
    Setting(
        "security.level",
        "standard",
        "standard refuses connections without a post-quantum key exchange. strict accepts only the "
        "stronger one, which few browsers support. compatible also accepts older browsers, whose traffic "
        "could be recorded now and read by a future quantum computer.",
        choices=("compatible", "standard", "strict"),
    ),
    switch(
        "security.quantum_certificate",
        False,
        "Also make a certificate with a post-quantum signature, in quantum.crt beside the data. Connected "
        "computers that trust that file check it instead. Today's browsers keep using the ordinary one.",
    ),
    number(
        "security.quantum_certificate_days",
        397,
        30,
        3650,
        "How long the next one lasts. The server makes it at its first start after the old one ends, and each "
        "connected computer then needs the new file.",
    ),
    number("security.confirm_minutes", 5, 1, 60, "How long one passkey check covers an owner's changes."),
    number("sessions.idle_hours", 12, 1, 168, "Sign out a browser that was not used for this long."),
    number(
        "sessions.member_days", 7, 1, 90, "Ask members, managers and clients to sign in again after this."
    ),
    number("sessions.owner_hours", 12, 1, 168, "Ask owners to sign in again after this."),
    number("invites.days", 3, 1, 30, "How long an invite link works."),
    number("passkeys.most", 10, 1, 50, "How many passkeys one person can have."),
    Setting(
        "passkeys.post_quantum",
        "prefer",
        "prefer makes a post-quantum passkey where the device can, and an ordinary one elsewhere. require "
        "also refuses ordinary passkeys that people already have. Most devices cannot make the new kind yet.",
        choices=("prefer", "require"),
    ),
    number(
        "keys.days",
        KEY_DAYS,
        1,
        KEY_DAYS_MOST,
        "How long a new assistant key lasts, unless its maker chooses.",
    ),
    number(
        "keys.most_days", KEY_DAYS_MOST, 1, KEY_DAYS_MOST, "The longest that anyone can choose for a key."
    ),
    number(
        "log.days",
        None,
        LOG_DAYS_LEAST,
        LOG_DAYS_MOST,
        "How long to keep the activity log. Without it, dailies-server log keep decides, and starts at 365.",
        example="365",
    ),
    Setting(
        "storage.folder", "data", "Where the server keeps its data. A relative path starts at this file."
    ),
    number("limits.sign_ins", 60, 5, 1000, "Sign-in steps allowed from one address each minute."),
    number(
        "limits.refusals",
        30,
        5,
        1000,
        "Refused requests allowed for one person, or one address before sign-in, each minute.",
    ),
    number("limits.request_kb", 64, 16, 1024, "The largest request to accept, in KB."),
    number("limits.request_seconds", 15, 5, 300, "Seconds to send a whole request before it is cut off."),
    number("limits.connections", 1000, 10, 10000, "Connections to handle at once. More are asked to wait."),
    number(
        "limits.connections_each",
        100,
        5,
        10000,
        "Connections that one address can hold. Raise it if many people share one.",
    ),
    number(
        "limits.assistant_calls", 240, 10, 10000, "Requests allowed for each assistant key every minute."
    ),
    number(
        "limits.signs_of_life",
        120,
        10,
        10000,
        "Signs of life from running commands allowed for each key every minute, counted apart.",
    ),
    number(
        "limits.receipt_days",
        90,
        7,
        3650,
        "Days to recognize a change that a computer sends again. Longer than anyone stays offline.",
    ),
    number(
        "limits.projects_in_memory",
        20,
        1,
        10000,
        "Projects to keep in memory, so that their pages open faster. Fewer use less memory.",
    ),
    Setting(
        "backups.to",
        None,
        "Where to save encrypted backups: a folder on another disk, or s3://BUCKET/FOLDER for storage that "
        "speaks S3. Without it, there are no backups.",
        example="s3://my-backups/dailies",
    ),
    Setting(
        "backups.key_file",
        None,
        "The private file with the backup key. Make it with dailies-server backup key FILE and keep a copy "
        "somewhere else. Nobody can open a backup without it.",
        example="secrets/backup-key",
    ),
    number("backups.every_hours", 24, 1, 720, "How often to make a backup."),
    number("backups.keep", 30, 0, 10000, "How many backups to keep. 0 keeps all of them."),
    switch(
        "backups.check",
        True,
        "Fetch each new backup again and prove that it can be opened. Without this, old backups can be "
        "dropped before anything shows that a new one works.",
    ),
    Setting(
        "backups.s3_address",
        None,
        "The address of your S3 storage. Leave it out for Amazon.",
        example="https://s3.example.com",
    ),
    Setting("backups.s3_region", None, "The region of your S3 storage.", example="us-east-1"),
    Setting(
        "backups.s3_key_id",
        None,
        "The ID of the access key for your S3 storage. Without it, the server uses the usual AWS sources.",
    ),
    Setting(
        "backups.s3_secret_file",
        None,
        "A private file that holds the access key's secret.",
        example="secrets/s3",
    ),
    switch("features.assistants", True, "Let people make keys for assistants, and let those keys work."),
    switch("features.clients", True, "Let clients open their view."),
)
BY_NAME = {setting.name: setting for setting in SETTINGS}


@dataclass(frozen=True)
class Provider:
    client_id: str
    client_secret: str = field(repr=False)


@dataclass(frozen=True)
class Settings:
    values: Mapping[str, Value | None]
    owner: str
    url: str  # The address people type, without a path.
    host: str
    here: Path  # The settings file's folder. Relative paths start there.
    folder: Path
    certificate: Path | None
    private_key: Path | None
    providers: Mapping[str, Provider]

    def __getitem__(self, name: str) -> Value | None:
        return self.values[name]

    @property
    def quantum_certificate(self) -> Path | None:
        return self.folder / "quantum.crt" if self["security.quantum_certificate"] else None

    @property
    def backup_key(self) -> Path:
        return self.here / Path(self["backups.key_file"]).expanduser()

    @property
    def rules(self) -> Rules:
        return Rules(
            confirm=self["security.confirm_minutes"] * 60,
            key_days=self["keys.days"],
            key_days_most=self["keys.most_days"],
            log_days=self["log.days"],
            clients=self["features.clients"],
        )

    @property
    def lengths(self) -> Lengths:
        return Lengths(
            idle=self["sessions.idle_hours"] * 3600,
            member=self["sessions.member_days"] * DAY,
            owner=self["sessions.owner_hours"] * 3600,
            invite=self["invites.days"] * DAY,
            passkeys=self["passkeys.most"],
        )


def flat(document: dict, before: str = "") -> dict[str, object]:
    """Turn sections into names such as sign_in.google.client_id."""
    found: dict[str, object] = {}
    for name, value in document.items():
        if isinstance(value, dict):
            found |= flat(value, f"{before}{name}.")
        else:
            found[before + name] = value
    return found


def read_secret(path: Path, name: str) -> str:
    """Read a secret from its own file."""
    try:
        info = path.stat()
        require(stat.S_ISREG(info.st_mode), f"{name} must name a file.")
        # Container secrets are often readable by the group. Nobody else may read them.
        require(not info.st_mode & 0o007, f"Other accounts can read {path}. Run chmod 600 on it.")
        with open(path, encoding="utf-8") as file:
            text = file.read(SECRET_LIMIT + 1).strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise Error(f"Cannot read the file in {name}: {path}.") from exc
    good = 0 < len(text) <= SECRET_LIMIT and text.isprintable()
    require(good, f"The file in {name} must hold one secret and nothing else.")
    return text


def checked_url(url: str) -> tuple[str, str]:
    url = url.rstrip("/")
    try:
        parts = urlsplit(url)
        port, host = parts.port, parts.hostname or ""
    except ValueError as exc:
        raise Error("Use an address such as https://dailies.example.com in address.url.") from exc
    require(HOST.fullmatch(host), "Use a plain host name in address.url.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise Error("Use a name in address.url, not an IP address. Passkeys need a name.")
    # Browsers leave out the usual port, so the address must match what they send.
    plain = f"https://{host}" + (f":{port}" if port not in (None, 443) else "")
    require(
        url in (plain, plain + ":443"), "address.url must be https:// and a lowercase name, without a path."
    )
    return plain, host


def chosen_providers(values: Mapping[str, Value | None], folder: Path) -> dict[str, Provider]:
    chosen = {}
    for name in PROVIDERS:
        place = f"sign_in.{name}"
        if not values[f"{place}.enabled"]:
            continue
        client, secret = values[f"{place}.client_id"], values[f"{place}.client_secret_file"]
        require(client and secret, f"Set {place}.client_id and {place}.client_secret_file.")
        chosen[name] = Provider(client, read_secret(folder / secret, f"{place}.client_secret_file"))
    require(
        chosen, "Turn on Google or GitHub sign-in with sign_in.google.enabled or sign_in.github.enabled."
    )
    return chosen


def check_backups(values: Mapping[str, Value | None], here: Path, folder: Path) -> None:
    """Refuse a backup that would be lost together with what it protects."""
    to, key = values["backups.to"], values["backups.key_file"]
    require(bool(to) == bool(key), "Set both backups.to and backups.key_file.")
    s3 = values["backups.s3_key_id"], values["backups.s3_secret_file"]
    require(bool(s3[0]) == bool(s3[1]), "Set both backups.s3_key_id and backups.s3_secret_file.")
    address = values["backups.s3_address"]
    require(not address or address.startswith("https://"), "backups.s3_address must start with https://.")
    if not to:
        return
    data, key_file = folder.resolve(), (here / Path(key).expanduser()).resolve()
    inside = "Losing the server would then lose both."
    require(not key_file.is_relative_to(data), f"Keep backups.key_file outside storage.folder. {inside}")
    if to.startswith("s3://"):
        require(BUCKET.fullmatch(to), "Use s3://BUCKET or s3://BUCKET/FOLDER in backups.to.")
        return
    place = (here / Path(to).expanduser()).resolve()
    apart = not place.is_relative_to(data) and not data.is_relative_to(place)
    require(apart, f"Keep backups.to and storage.folder apart. {inside}")
    message = "Keep backups.key_file outside backups.to. Anyone who can read the backups could open them."
    require(not key_file.is_relative_to(place), message)


def load(path: Path, environment: Mapping[str, str] = os.environ) -> Settings:
    """Read and check the settings file. Environment variables replace what it says."""
    try:
        with open(path, "rb") as file:
            given = flat(tomllib.load(file))
    except OSError as exc:
        raise Error(f"Cannot read the settings file {path}.") from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, RecursionError) as exc:
        raise Error(f"The settings file is not valid TOML: {exc}.") from exc
    unknown = sorted(given.keys() - BY_NAME.keys())
    require(not unknown, f"Unknown setting: {', '.join(unknown)}.")
    variables = {setting.variable: setting for setting in SETTINGS}
    replaced = {name: text for name, text in environment.items() if name.startswith(PREFIX)}
    unknown = sorted(replaced.keys() - variables.keys())
    require(not unknown, f"Unknown setting: {', '.join(unknown)}.")
    given |= {variables[name].name: variables[name].parse(text) for name, text in replaced.items()}
    values: dict[str, Value | None] = {}
    for setting in SETTINGS:
        require(setting.name in given or not setting.required, f"Set {setting.name} in the settings file.")
        values[setting.name] = (
            setting.check(given[setting.name]) if setting.name in given else setting.default
        )
    try:
        ipaddress.ip_address(values["address.listen"])
    except ValueError as exc:
        raise Error("Use an IP address in address.listen, such as 127.0.0.1.") from exc
    require(
        values["keys.days"] <= values["keys.most_days"], "keys.days cannot be more than keys.most_days."
    )
    here = path.resolve().parent
    certificate, private_key = values["address.certificate"], values["address.private_key"]
    require(bool(certificate) == bool(private_key), "Set both address.certificate and address.private_key.")
    url, host = checked_url(values["address.url"])
    folder = here / Path(values["storage.folder"]).expanduser()
    check_backups(values, here, folder)
    return Settings(
        values=values,
        owner=checked_email(values["address.owner"]),
        url=url,
        host=host,
        here=here,
        folder=folder,
        certificate=here / certificate if certificate else None,
        private_key=here / private_key if private_key else None,
        providers=chosen_providers(values, here),
    )


def starter() -> str:
    """Return a settings file that explains every setting. Only the ones to fill in are active."""
    lines = ["# Settings for a Dailies server. A line that starts with # shows the default or an example."]
    section = ""
    for setting in SETTINGS:
        place, _, name = setting.name.rpartition(".")
        if place != section:
            section = place
            lines += ["", f"[{place}]"]
        value = json.dumps(setting.example if setting.default is None else setting.default)
        if setting.kind is int:
            value = str(setting.default or setting.example)
            lines.append(f"# {setting.help} {setting.least} to {setting.most}.")
        else:
            lines.append(f"# {setting.help}")
        lines.append(f"{'' if setting.required else '# '}{name} = {value}")
    return "\n".join(lines) + "\n"


def reference() -> str:
    """Return the handbook page that lists every setting."""
    lines = [
        "# Server settings",
        "",
        "Every setting of a [shared server](server.md). `dailies-server settings new FILE` writes a file with all"
        " of them, and `dailies-server settings check` shows what yours decides. Restart the server after a change.",
        "",
        f"An environment variable can replace any setting. Its name is `{PREFIX}` and the setting in capitals,"
        f" with `_` for each dot, such as `{BY_NAME['log.days'].variable}`.",
        "",
        "## What you cannot turn off",
        "",
        "People need an invite, owners need a passkey, and keys never approve milestone plans or manage access."
        " Keys and sessions are stored only as hashes, connections need TLS 1.3, and the activity log stays on.",
    ]
    section = ""
    for setting in SETTINGS:
        place = setting.name.rpartition(".")[0]
        if place != section:
            section = place
            lines += ["", f"## {place}", "", "| Setting | Default | What it does |", "| --- | --- | --- |"]
        default = "Required" if setting.required else "None"
        if setting.default is not None:
            default = f"`{json.dumps(setting.default)}`"
        limits = f" {setting.least} to {setting.most}." if setting.kind is int else ""
        lines.append(f"| `{setting.name}` | {default} | {setting.help}{limits} |")
    return "\n".join(lines) + "\n"
