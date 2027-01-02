"""Encrypted copies of everything the server keeps, saved somewhere else.

A backup is one file: a line that names the format, a mark that names the key, a random nonce, a
compressed archive encrypted with AES-256-GCM, and its tag. The cipher is the reviewed one in the
cryptography package. Nothing in a backup is used before the whole file has passed its tag.
"""

import base64
import hashlib
import hmac
import io
import json
import multiprocessing
import os
import re
import secrets
import shutil
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO, Protocol

from .. import __version__
from ..tracker import Error, require
from . import sqlite_backups, sqlite_chain
from .access import Access
from .settings import Settings, read_secret
from .sqlite_store import SqliteStore

FORMAT = b"dailies-server-backup-1\n"
KEY_START = "dailies-backup-key-"
MARK, NONCE, TAG = 16, 12, 16
MOST = 60 * 2**30  # AES-GCM protects up to 64 GiB with one nonce.
PIECE = 1 << 20
FILE = re.compile(r"dailies-(\d{8}T\d{6}Z)-([0-9a-f]{8})-([0-9a-f]{32})(\.incomplete)?\.backup")
STAMP = "%Y%m%dT%H%M%SZ"
WORKING = ".backup-"
RETRY = 3600
DAY = 86400


# The key


def new_key(path: Path) -> None:
    """Save a new random key in a private file. It never replaces one."""
    text = KEY_START + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")
    try:
        with open(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
            file.write(text + "\n")
    except FileExistsError as exc:
        raise Error(f"{path} already exists. Losing a backup key means losing its backups.") from exc


def read_key(path: Path) -> bytes:
    text = read_secret(path, "backups.key_file")
    try:
        key = base64.b64decode(text.removeprefix(KEY_START) + "=", altchars=b"-_", validate=True)
    except ValueError:
        key = b""
    require(text.startswith(KEY_START) and len(key) == 32, f"{path} does not hold a Dailies backup key.")
    return key


def mark(key: bytes) -> bytes:
    """Return what tells keys apart, so that a wrong key is not mistaken for damage."""
    return hashlib.sha384(b"dailies backup key mark\n" + key).digest()[:MARK]


def signature(key: bytes, stamp: str, salt: str, incomplete: bool = False) -> str:
    """Sign a backup's name, so that nobody else's file can pass for a newer one and push real ones out."""
    from cryptography.hazmat.primitives.hashes import SHA384
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    own = HKDF(algorithm=SHA384(), length=48, salt=None, info=b"dailies backup names").derive(key)
    signed = f"{stamp}-{salt}" + ("-incomplete" if incomplete else "")
    return hmac.digest(own, signed.encode(), "sha384").hex()[:32]


def file_name(key: bytes, made: int, incomplete: bool = False) -> str:
    """Name a backup. An incomplete one says so, and versions without this never see it."""
    stamp, salt = datetime.fromtimestamp(made, timezone.utc).strftime(STAMP), secrets.token_hex(4)
    end = ".incomplete" if incomplete else ""
    return f"dailies-{stamp}-{salt}-{signature(key, stamp, salt, incomplete)}{end}.backup"


# Named here because Backups has a method called list, which hides the built-in inside the class.
LeftOut = list[dict]
History = list[tuple[dict, str | None]]


class StorageError(Error):
    """The storage did not answer or refused. This says nothing about the backups in it."""


# One encrypted file


class Sealed:
    """Encrypt what is written to it."""

    def __init__(self, file: BinaryIO, key: bytes):
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        nonce = os.urandom(NONCE)
        head = FORMAT + mark(key) + nonce
        self.file, self.size = file, 0
        self.cipher = Cipher(algorithms.AES256(key), modes.GCM(nonce)).encryptor()
        self.cipher.authenticate_additional_data(head)
        file.write(head)

    def write(self, data: bytes) -> int:
        self.size += len(data)
        require(self.size <= MOST, "This server's data is too large for one backup file.")
        self.file.write(self.cipher.update(data))
        return len(data)

    def finish(self) -> None:
        self.file.write(self.cipher.finalize() + self.cipher.tag)


def unseal(source: BinaryIO, target: BinaryIO, key: bytes) -> None:
    """Decrypt a whole file. The caller must not use the target if this raises."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    left = source.seek(0, os.SEEK_END) - len(FORMAT) - MARK - NONCE - TAG
    source.seek(0)
    head = source.read(len(FORMAT) + MARK + NONCE)
    require(left >= 0 and head.startswith(FORMAT), "This file is not a Dailies server backup.")
    require(left <= MOST, "This backup is damaged.")
    known = head[len(FORMAT) : -NONCE]
    require(secrets.compare_digest(known, mark(key)), "This backup was made with another key.")
    cipher = Cipher(algorithms.AES256(key), modes.GCM(head[-NONCE:])).decryptor()
    cipher.authenticate_additional_data(head)
    while left:
        piece = source.read(min(PIECE, left))
        require(piece, "This backup is damaged.")
        target.write(cipher.update(piece))
        left -= len(piece)
    try:
        target.write(cipher.finalize_with_tag(source.read(TAG)))
    except (InvalidTag, ValueError) as exc:
        raise Error("This backup is damaged or was changed.") from exc


# Places


class Place(Protocol):
    def names(self) -> list[str]: ...
    def put(self, source: Path, name: str) -> None: ...
    def get(self, name: str, target: Path) -> None: ...
    def drop(self, name: str) -> None: ...


@dataclass(frozen=True)
class Folder:
    path: Path

    def _ready(self) -> None:
        # Never make it. A missing folder usually means that a drive is not connected.
        require(self.path.is_dir(), f"The backup folder {self.path} is not there. Is its drive connected?")

    def names(self) -> list[str]:
        self._ready()
        return [each.name for each in self.path.iterdir() if each.is_file()]

    def put(self, source: Path, name: str) -> None:
        self._ready()
        part = self.path / f".{name}.part"
        try:
            with (
                open(source, "rb") as given,
                open(os.open(part, os.O_CREAT | os.O_WRONLY, 0o600), "wb") as kept,
            ):
                shutil.copyfileobj(given, kept, PIECE)
                kept.flush()
                os.fsync(kept.fileno())
            part.replace(self.path / name)
        finally:
            part.unlink(missing_ok=True)

    def get(self, name: str, target: Path) -> None:
        self._ready()
        require((self.path / name).is_file(), f"There is no backup named {name}.")
        shutil.copyfile(self.path / name, target)

    def drop(self, name: str) -> None:
        (self.path / name).unlink(missing_ok=True)


@contextmanager
def plain_errors() -> Iterator[None]:
    """Say what went wrong without the request, which can hold part of a credential."""
    from boto3.exceptions import Boto3Error
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        yield
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", "unknown"))[:60]
        raise StorageError(f"The backup storage refused this: {code}.") from None
    except (BotoCoreError, Boto3Error) as exc:
        raise StorageError(f"The backup storage cannot be used: {type(exc).__name__}.") from None


class Bucket:
    """Any storage that speaks S3."""

    def __init__(self, bucket: str, folder: str, client):
        self.bucket, self.folder, self.client = bucket, folder, client

    def names(self) -> list[str]:
        with plain_errors():
            pages = self.client.get_paginator("list_objects_v2").paginate(
                Bucket=self.bucket, Prefix=self.folder
            )
            return [
                row["Key"].removeprefix(self.folder) for page in pages for row in page.get("Contents", ())
            ]

    def put(self, source: Path, name: str) -> None:
        with plain_errors():
            self.client.upload_file(str(source), self.bucket, self.folder + name)

    def get(self, name: str, target: Path) -> None:
        with plain_errors():
            self.client.download_file(self.bucket, self.folder + name, str(target))

    def drop(self, name: str) -> None:
        with plain_errors():
            self.client.delete_object(Bucket=self.bucket, Key=self.folder + name)


def bucket(settings: Settings) -> Bucket:
    try:
        import boto3
        from botocore.config import Config
    except ModuleNotFoundError as exc:
        raise Error("S3 storage needs one more part. Run pip install 'dailies-tracker[s3]'.") from exc
    name, _, folder = settings["backups.to"].removeprefix("s3://").partition("/")
    folder = folder.strip("/")
    secret = {}
    if settings["backups.s3_key_id"]:
        path = settings.here / settings["backups.s3_secret_file"]
        secret = dict(
            aws_access_key_id=settings["backups.s3_key_id"],
            aws_secret_access_key=read_secret(path, "backups.s3_secret_file"),
        )
    config = Config(
        connect_timeout=20,
        read_timeout=60,
        retries=dict(mode="standard", total_max_attempts=4),
        # Other S3 services refuse the newer checksums. The encryption's own tag finds any change.
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    )
    with plain_errors():
        client = boto3.client(
            "s3",
            endpoint_url=settings["backups.s3_address"],
            region_name=settings["backups.s3_region"],
            use_ssl=True,
            verify=True,
            config=config,
            **secret,
        )
    return Bucket(name, f"{folder}/" if folder else "", client)


# Making, checking and restoring


@dataclass(frozen=True)
class Backup:
    name: str
    made: int
    incomplete: bool = False
    left_out: tuple[str, ...] = ()  # Projects that could not be copied, known when it is made.
    changed: tuple[str, ...] = ()  # Copied, but their history does not check.


@dataclass(frozen=True)
class Contents:
    made: int
    version: str
    names: list[str]
    left_out: list[dict] = field(default_factory=list)
    changed: list[dict] = field(default_factory=list)


class Backups:
    def __init__(
        self, settings: Settings, *, clock: Callable[[], float] | None = None, place: Place | None = None
    ):
        require(settings["backups.to"], "Set backups.to and backups.key_file in the settings file first.")
        self.settings, self.clock = settings, clock or time.time
        self.key = read_key(settings.backup_key)
        to = settings["backups.to"]
        self.place = place or (
            bucket(settings) if to.startswith("s3://") else Folder(settings.here / Path(to).expanduser())
        )

    def list(self) -> list[Backup]:
        """Return the backups made with this key, oldest first. Other files are never touched."""
        found = [backup for name in self.place.names() if (backup := self._known(name))]
        return sorted(found, key=lambda each: (each.made, each.name))

    def _known(self, name: str) -> Backup | None:
        match = FILE.fullmatch(name)
        incomplete = bool(match and match[4])
        if not match or not hmac.compare_digest(
            match[3], signature(self.key, match[1], match[2], incomplete)
        ):
            return None
        made = datetime.strptime(match[1], STAMP).replace(tzinfo=timezone.utc)
        return Backup(name, int(made.timestamp()), incomplete)

    def _seal(self, work: Path, made: int) -> tuple[Path, LeftOut, History]:
        names, left_out = sqlite_backups.copy(self.settings.folder, work / "data")
        history = sqlite_chain.check_all(work / "data")
        changed = [row for row, mark in history if not mark]
        facts = dict(made=made, version=__version__, files=names)
        facts |= dict(left_out=left_out) if left_out else {}
        about = json.dumps(facts | (dict(changed=changed) if changed else {})).encode()
        path = work / "sealed"
        with open(path, "xb") as file:
            sealed = Sealed(file, self.key)
            with tarfile.open(fileobj=sealed, mode="w|gz", format=tarfile.PAX_FORMAT) as archive:
                row = tarfile.TarInfo("about.json")
                row.size = len(about)
                archive.addfile(row, io.BytesIO(about))
                for name in names:
                    with open(work / "data" / name, "rb") as source:
                        row = tarfile.TarInfo(name)
                        row.size = (work / "data" / name).stat().st_size
                        archive.addfile(row, source)
            sealed.finish()
        shutil.rmtree(work / "data")
        return path, left_out, history

    def open(self, sealed: Path, target: Path) -> Contents:
        """Decrypt a backup into an empty folder and check every database in it."""
        with tempfile.TemporaryFile(dir=target) as plain:
            with open(sealed, "rb") as source:
                unseal(source, plain, self.key)
            plain.seek(0)
            try:
                with tarfile.open(fileobj=plain, mode="r|gz") as archive:
                    about, names = {}, []
                    for row in archive:
                        if row.name == "about.json":
                            about = json.loads(archive.extractfile(row).read())
                            continue
                        require(
                            row.isreg() and sqlite_backups.NAME.fullmatch(row.name),
                            "Unknown file in this backup.",
                        )
                        path = target / row.name
                        path.parent.mkdir(mode=0o700, exist_ok=True)
                        with open(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
                            shutil.copyfileobj(archive.extractfile(row), file, PIECE)
                        names.append(row.name)
            except Error:
                raise
            except (tarfile.TarError, EOFError, ValueError) as exc:
                raise Error("This backup cannot be read. A newer Dailies may have made it.") from exc
        require(names == about.get("files"), "This backup is not complete.")
        left_out, changed = about.get("left_out", []), about.get("changed", [])
        sqlite_backups.check(target, names, [row["id"] for row in left_out])
        return Contents(about["made"], about["version"], names, left_out, changed)

    def make(self, unproven: set[str] | None = None) -> Backup:
        """Copy, encrypt and send everything, read it back if asked, then drop the oldest ones.

        The name of a copy that was sent but not proven stays in unproven, whatever went wrong.
        """
        unproven = set() if unproven is None else unproven
        with self._working() as work:
            now, taken = int(self.clock()), {each.made for each in self.list()}
            while now in taken:  # Names order by second. Two in one second would have no order.
                now += 1
            sealed, left_out, history = self._seal(work, now)
            self._note(history)
            names = tuple(row["name"] for row in left_out)
            changed = tuple(row["name"] for row, mark in history if not mark)
            short = bool(names or changed)
            made = Backup(file_name(self.key, now, short), now, short, names, changed)
            unproven.add(made.name)
            self.place.put(sealed, made.name)
            sealed.unlink()
        if self.settings["backups.check"]:
            try:
                self.check(made.name)
            except StorageError:
                raise
            except Error:
                # The copy is bad. Storage that refuses to delete keeps it, and the error still counts.
                with suppress(Error):
                    self.place.drop(made.name)
                raise
        unproven.discard(made.name)
        self._drop_old(made)
        return made

    def _note(self, history: History) -> None:
        try:
            with closing(SqliteStore(self.settings.folder / sqlite_backups.ACCESS)) as store:
                access = Access(store, via="server", clock=self.clock, rules=self.settings.rules)
                access.note_history("history.mark", [(row["id"], mark) for row, mark in history])
        except Error:
            print("dailies-server: could not record the history check.", flush=True)

    def _drop_old(self, made: Backup) -> None:
        """Keep the chosen number of each kind, so an incomplete backup never pushes out a complete one."""
        keep = self.settings["backups.keep"]
        if not keep:
            return
        # Never drop the copy just made, even if the clock was set back and the others look newer.
        others = [each for each in self.list() if each.name != made.name]
        same = [each for each in others if each.incomplete == made.incomplete]
        dropped = same[: max(0, len(same) + 1 - keep)]
        complete = [each for each in [*others, made] if not each.incomplete and each not in dropped]
        if not made.incomplete and len(complete) >= keep:
            # An incomplete backup older than every complete one that is kept holds nothing newer.
            oldest = min(each.made for each in complete)
            dropped += [each for each in others if each.incomplete and each.made < oldest]
        for old in dropped:
            self.place.drop(old.name)

    def check(self, name: str | None = None) -> tuple[str, Contents]:
        """Fetch a backup, the newest unless told otherwise, and prove that it can be opened."""
        chosen = self._chosen(name)
        with self._working() as work:
            return chosen.name, self._fetch(chosen, work)

    def _fetch(self, chosen: Backup, work: Path) -> Contents:
        self.place.get(chosen.name, work / "sealed")
        (work / "data").mkdir(mode=0o700)
        contents = self.open(work / "sealed", work / "data")
        require(
            contents.made == chosen.made, "This file holds a backup from another time than its name says."
        )
        short = bool(contents.left_out or contents.changed)
        require(short == chosen.incomplete, "This file does not match its name.")
        # A restore refuses a changed activity log, so a backup that holds one does not count as good.
        with closing(SqliteStore(work / "data" / sqlite_backups.ACCESS)) as store:
            Access(store, via="check", clock=self.clock, rules=self.settings.rules).check_chain()
        return contents

    def restore(self, name: str | None, *, keep_keys: bool = False) -> tuple[str, Contents]:
        """Put a backup where the server has no data yet."""
        folder = self.settings.folder
        taken = f"{folder} is not empty. Move it away first, so that a restore never replaces anything."
        require(not folder.exists() or not any(folder.iterdir()), taken)
        chosen = self._chosen(name)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self._working() as work:
            data = work / "data"
            contents = self._fetch(chosen, work)
            with closing(SqliteStore(data / sqlite_backups.ACCESS)) as store:
                access = Access(store, via="restore", clock=self.clock, rules=self.settings.rules)
                access.restored(chosen.name, keep_keys=keep_keys)
                history = sqlite_chain.check_all(data)
                access.note_history("history.restore", [(row["id"], mark) for row, mark in history])
            sqlite_backups.ready(data, contents.names)
            try:
                # Claim both names first. This fails if anything took one of them in the meantime.
                (folder / "projects").mkdir(mode=0o700)
                try:
                    os.close(os.open(folder / sqlite_backups.ACCESS, os.O_CREAT | os.O_EXCL, 0o600))
                except FileExistsError:
                    (folder / "projects").rmdir()
                    raise
            except FileExistsError as exc:
                raise Error(taken) from exc
            # The server cannot start with the empty file, so the real one comes last.
            for part in ("projects", sqlite_backups.ACCESS):
                if (data / part).exists():
                    (data / part).replace(folder / part)
        return chosen.name, contents

    def _chosen(self, name: str | None) -> Backup:
        if name:
            known = self._known(name)
            require(known, "Use a name that dailies-server backup list shows with this backup key.")
            return known
        found = self.list()
        if not found:
            others = any(map(FILE.fullmatch, self.place.names()))
            raise Error(
                "The backups there were made with another key." if others else "There are no backups yet."
            )
        # An incomplete one lacks a project, so it is chosen only when there is no other.
        return ([each for each in found if not each.incomplete] or found)[-1]

    @contextmanager
    def _working(self) -> Iterator[Path]:
        """Work beside the server's data, which is just as private."""
        with tempfile.TemporaryDirectory(prefix=WORKING, dir=self.settings.folder) as home:
            yield Path(home)


# Making them on time


def clear_unfinished(folder: Path, now: float) -> None:
    """Drop the copies that a server left behind when it was stopped during a backup."""
    for path in folder.glob(WORKING + "*"):
        if path.is_dir() and not path.is_symlink() and path.stat().st_mtime < now - DAY:
            shutil.rmtree(path, ignore_errors=True)


def shortfall(made: Backup) -> str:
    without = [f"without {', '.join(made.left_out)}"] if made.left_out else []
    changed = [f"history does not check for {', '.join(made.changed)}"] if made.changed else []
    return "; ".join(without + changed)


def make_if_due(
    settings: Settings,
    clock: Callable[[], float] = time.time,
    place: Place | None = None,
    unproven: set[str] | None = None,
) -> float:
    """Make a backup if the newest proven one is too old. Return the seconds until the next look."""
    unproven = set() if unproven is None else unproven
    try:
        clear_unfinished(settings.folder, clock())
        backups = Backups(settings, clock=clock, place=place)
        found = [each for each in backups.list() if each.name not in unproven]
        every = settings["backups.every_hours"] * 3600
        # An incomplete one is a failure, so it is tried again as soon as any other failure.
        after = RETRY if found and found[-1].incomplete else every
        wait = found[-1].made + after - clock() if found else 0
        if wait <= 0:
            made = backups.make(unproven)
            detail, done, wait = made.name, not made.incomplete, every
            if made.incomplete:
                detail = f"incomplete, {shortfall(made)}"
                print(f"dailies-server: the backup is {detail}. Run dailies-server health.", flush=True)
                wait = RETRY
        else:
            return min(wait, RETRY)
    except Exception as error:
        # Never show details of what was unexpected. They can quote somebody's work.
        detail = str(error) if isinstance(error, Error) else type(error).__name__
        print(f"dailies-server: the backup failed. {detail}", flush=True)
        detail, done, wait = "failed", False, RETRY
    try:
        with closing(SqliteStore(settings.folder / sqlite_backups.ACCESS)) as store:
            Access(store, via="server", clock=clock, rules=settings.rules).note_backup(detail, done=done)
    except Error:
        print("dailies-server: could not record the backup.", flush=True)
    return min(wait, RETRY)


def make_apart(settings: Settings, stop: threading.Event) -> None:
    """Make backups in a process of its own, and end it if the server is gone."""
    server = multiprocessing.parent_process()

    class Stop:
        def wait(self, seconds: float) -> bool:
            return stop.wait(seconds) or server is not None and not server.is_alive()

    make_forever(settings, Stop())


def make_forever(settings: Settings, stop: threading.Event) -> None:
    wait, unproven = 5.0, set[str]()
    while not stop.wait(wait):
        wait = max(make_if_due(settings, unproven=unproven), 60)
