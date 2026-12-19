"""Exchange synthetic public reports between installed wheels on native CI runners."""

import argparse
import base64
import hashlib
import io
import json
import multiprocessing
import os
import sqlite3
import sys
import tempfile
from contextlib import ExitStack, closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from dailies import artifacts, file_grants, quarantine, team, team_view
from dailies.storage import Store
from dailies.tracker import Error

PLATFORMS = {"linux": "Linux", "darwin": "macOS", "win32": "Windows"}
NOW = 1_780_000_000
TITLE = "Résumé · Manila 東京"
PROJECT = "Portal"
PRIVATE = "private journal entry"


class InterruptedStore(Store):
    """Exit after staging the revision, event and projection, before commit."""

    def append(self, feature, changes):
        super().append(feature, changes)
        assert self.db.in_transaction
        assert len(artifacts.listing(self.db, "APP-1")) == 2
        os._exit(41)


def revise(root, owner, base, interrupt):
    store_type = InterruptedStore if interrupt else Store
    store = store_type(root / "revision.db", clock=lambda: NOW)
    store.write("APP-1", "attach", owner, add=root / "revision.bin", base=base)
    os._exit(42)  # Committed, without normal connection shutdown.


def revision_snapshot(store):
    assert store.db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    return (
        store.read("APP-1").events,
        artifacts.listing(store.db, "APP-1"),
        store.db.execute("SELECT * FROM attachments").fetchall(),
        store.db.execute("SELECT * FROM file_versions").fetchall(),
        store.db.execute("SELECT * FROM file_blobs").fetchall(),
    )


def check_exit(operation, args, expected):
    child = multiprocessing.get_context("spawn").Process(target=operation, args=args)
    child.start()
    child.join(30)
    if child.is_alive():
        child.kill()
        child.join()
        raise TimeoutError("Attachment child did not exit")
    assert child.exitcode == expected, child.exitcode


def interrupt_export(root, uid, target, phase):
    write = Path.write_bytes
    link = os.link

    def partial(path, content):
        assert 0 < write(path, content[:3]) < len(content)
        os._exit(43)

    def publish(staged, output):
        link(staged, output)
        os._exit(44)

    stop = (
        patch.object(Path, "write_bytes", partial)
        if phase == "writing"
        else patch.object(os, "link", publish)
    )
    with closing(Store(root / "día.db", read_only=True).db) as db, stop:
        artifacts.read(db, "APP-1", uid, target, True)


def check_export_recovery(root, revisions):
    uid, expected = next(iter(revisions.items()))
    target = root / "review.bin"
    check_exit(interrupt_export, (root, uid, target, "writing"), 43)
    assert not target.exists()
    check_exit(interrupt_export, (root, uid, target, "published"), 44)
    assert target.read_bytes() == expected


def check_revision_recovery(root, owner):
    """Prove rollback and retry on a disposable database owned by this publisher."""
    source = root / "revision.bin"
    source.write_bytes(b"original")
    path = root / "revision.db"
    store = Store(path, clock=lambda: NOW)
    with closing(store.db):
        store.write("APP-1", "plan", owner, title=TITLE, project=PROJECT, refs=[])
        store.write("APP-1", "attach", owner, add=source)
        before = revision_snapshot(store)
        base = before[1][0]["id"]
    source.write_bytes(b"replacement")
    for interrupt, expected in ((True, 41), (False, 42)):
        check_exit(revise, (root, owner, base, interrupt), expected)
        store = Store(path, clock=lambda: NOW)
        with closing(store.db):
            after = revision_snapshot(store)
            assert artifacts.verified(store.db, "APP-1", base) == b"original"
            if interrupt:
                assert after == before
            else:
                events, items, attachments, versions, blobs = after
                assert events[:-1] == before[0]
                assert len(items) == len(attachments) == len(versions) == len(blobs) == 2
                assert any(item["id"] == base and item["status"] == "previous" for item in items)
                (current,) = [item for item in items if item["status"] == "current"]
                assert current["parents"] == [base]
                assert events[-1]["topic"] == artifacts.TOPIC
                assert events[-1]["payload"] == {"action": "revised", "attachment": current["id"]}
                assert artifacts.verified(store.db, "APP-1", current["id"]) == b"replacement"
                for protected in (True, False):
                    with redirect_stdout(io.StringIO()) as output:
                        artifacts.compare(
                            store.db, "APP-1", [base, current["id"]], True, metadata_only=protected
                        )
                    expected = f"--- {base}\n+++ {current['id']}\n@@ -1 +1 @@\n-original\n+replacement"
                    assert json.loads(output.getvalue())["diff"] == (None if protected else expected)
                assert artifacts.text_diff("a", "b", b"example", b"\x1b[31m") is None
                print(f"Verified {owner} isolated local comparison and protected metadata fallback")


def private_revisions(root, store, owner):
    """Exercise explicit local exports. Only report JSON may leave this runner."""
    source = root / "private-evidence-東京.bin"
    original = b"private-original\r\n\x00\x1a\xff"
    changed = b"private-update\n\x00\xff"
    source.write_bytes(original)
    store.write("APP-1", "attach", owner, add=source)
    (first,) = artifacts.listing(store.db, "APP-1")
    source.write_bytes(changed)
    store.write("APP-1", "attach", owner, add=source, base=first["id"])
    items = artifacts.listing(store.db, "APP-1")
    assert len(items) == 2
    current = next(item for item in items if item["status"] == "current")
    assert current["parents"] == [first["id"]]
    return {first["id"]: original, current["id"]: changed}


def check_exports(root, revisions):
    with closing(Store(root / "día.db", read_only=True).db) as db, redirect_stdout(io.StringIO()):
        for uid, content in revisions.items():
            target = root / f"{uid}.bin"
            try:
                artifacts.read(db, "LOCAL", uid, target, True)
            except Error:
                assert not target.exists()
            else:
                raise AssertionError("Exported an attachment from a different issue")
            artifacts.read(db, "APP-1", uid, target, True)
            assert target.read_bytes() == content
            target.write_bytes(b"local edit")
            try:
                artifacts.read(db, "APP-1", uid, target, True)
            except FileExistsError:
                assert target.read_bytes() == b"local edit"
            else:
                raise AssertionError("Reused an existing export destination")


def publish(destination, owner):
    destination.mkdir()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        check_revision_recovery(root, owner)
        print(f"{owner} recovered an interrupted local revision and verified the committed retry")
        store = Store(root / "día.db", clock=lambda: NOW)
        with closing(store.db):
            store.write("LOCAL", "plan", owner, title="Excluded", project="Private", refs=[])
            store.write("APP-1", "plan", owner, title=TITLE, project=PROJECT, refs=["dailies:portal"])
            store.write("APP-1", "note", owner, detail=PRIVATE)
            store.write("APP-1", "add", owner, name="Check the release")
            store.write("APP-1", "start", owner, id=1)
            revisions = private_revisions(root, store, owner)
            for revision in (1, 2):
                if revision == 2:
                    store.write("APP-1", "done", owner, id=1)
                result = team.publish(store, root, [PROJECT], owner, include_roadmap=True)
                assert result["revision"] == revision and result["issues"] == 1
                data = Path(result["file"]).read_bytes()
                assert PRIVATE.encode() not in data and b"Excluded" not in data
                report = json.dumps(json.loads(data), ensure_ascii=False)
                assert "private-evidence" not in report
                for uid, content in revisions.items():
                    assert uid not in report
                    assert content.splitlines()[0].decode() not in report
                    assert hashlib.sha256(content).hexdigest() not in report
                    assert base64.b64encode(content).decode() not in report
                (destination / Path(result["file"]).name).write_bytes(data)
        publish_proof(destination, owner, data)
        check_export_recovery(root, revisions)
        check_exports(root, revisions)
        print(f"{owner} verified interrupted exports before and after publication")


def check(reader, revision, incomplete=False):
    reports, warnings = reader.read(NOW)
    assert len(warnings) == (len(PLATFORMS) if incomplete else 0), warnings
    assert len(reports) == len(PLATFORMS)
    assert {r["owner"] for r in reports} == set(PLATFORMS.values())
    for report in reports:
        assert report["version"] == 2 and report["revision"] == revision
        (issue,) = report["issues"]
        assert issue["title"] == TITLE and issue["project"] == PROJECT
        assert issue["done"] == revision - 1 and issue["total"] == 1
    board = team_view.dashboard(reports, warnings, NOW, {})
    assert board["count"] == 1 and len(board["items"][0]["records"]) == len(PLATFORMS)
    assert board["totals"] == dict(total=1, done=revision - 1, blocked=0, disputed=0)


def interrupt_hold(path, record, key, scope, revision, body, grant, signature, split):
    """Stop before either commit, then between witness and primary commit."""

    def interrupt(code, operation, *_):
        if code == sqlite3.SQLITE_TRANSACTION and operation == "COMMIT":
            os._exit(54)
        return sqlite3.SQLITE_OK

    with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(record)) as witness:
        if split:
            db.set_authorizer(interrupt)
        else:
            db.create_function("stop_here", 0, lambda: os._exit(53))
            db.execute("""CREATE TEMP TRIGGER stop_hold AFTER INSERT ON held
                BEGIN SELECT stop_here(); END""")
        quarantine.hold(
            db,
            key,
            scope,
            revision,
            hashlib.sha256(body).digest(),
            body,
            grant=grant,
            witness=witness,
            signature=signature,
            max_bytes=1048576,
            byte_budget=10485760,
            slots=10,
        )


def sender_fields(owner, public, body):
    scope = hashlib.sha256(f"native-sender-v1/{owner}".encode()).digest()
    revision = hashlib.sha256(scope + b"/2").digest()
    grant = file_grants.Grant(1, 4102444800, public)
    return scope, revision, grant, hashlib.sha256(body).digest()


def publish_proof(destination, owner, body):
    """The public key travels with the report. Its pin travels through job outputs."""
    from cryptography.hazmat.primitives.asymmetric import mldsa

    sender = mldsa.MLDSA65PrivateKey.generate()
    public = sender.public_key().public_bytes_raw()
    scope, revision, grant, digest = sender_fields(owner, public, body)
    signature = sender.sign(grant.revision(scope, revision, digest), file_grants.REVISION)
    with (destination / f"proof-{owner}.bin").open("xb") as stream:
        stream.write(public + signature)
    output = f"{owner.lower()}_pin={file_grants.fingerprint(public).hex()}"
    print(output)
    if "GITHUB_OUTPUT" in os.environ:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
            print(output, file=stream)


def check_sender(source, owner, body):
    """Exercise admission without access to the publisher's signing key."""
    from cryptography.hazmat.primitives.asymmetric import mldsa

    proof = source / f"proof-{owner}.bin"
    assert not proof.is_symlink() and proof.is_file()
    with proof.open("rb") as stream:
        public, signature = stream.read(1952), stream.read(3310)
    assert len(signature) == 3309
    assert file_grants.fingerprint(public).hex() == os.environ[f"{owner.upper()}_PIN"]
    scope, revision, grant, digest = sender_fields(owner, public, body)
    issuer = mldsa.MLDSA65PrivateKey.generate()
    pin = issuer.public_key().public_bytes_raw()
    key = os.urandom(32)
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as separate:
        path, record = Path(tmp) / "held.db", Path(separate) / "record.db"
        with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(record)) as witness:
            quarantine.initialize(db, key, scope, pin, witness=witness)
            decision = issuer.sign(grant.message(scope), file_grants.GRANT)
            assert quarantine.authorize(db, key, scope, pin, grant, decision, witness=witness)

            def stage(payload):
                return quarantine.hold(
                    db,
                    key,
                    scope,
                    revision,
                    hashlib.sha256(payload).digest(),
                    payload,
                    grant=grant,
                    witness=witness,
                    signature=signature,
                    max_bytes=1048576,
                    byte_budget=1048576,
                    slots=1,
                )

            try:
                stage(body + b" ")
            except Error as exc:
                assert str(exc) == file_grants.INVALID
            else:
                raise AssertionError("Changed report accepted")
            assert not db.execute("SELECT count(*) FROM held").fetchone()[0]
            assert stage(body) is True
            assert stage(body) is False
        with (
            closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db,
            closing(sqlite3.connect(record.as_uri() + "?mode=ro", uri=True)) as witness,
        ):
            quarantine.verify(db, key, scope, revision, digest)
            assert quarantine.inventory(db, key, scope, witness=witness) == quarantine.Inventory(
                False, (revision,), ()
            )
            assert quarantine.verified_size(db, key, scope, revision, witness=witness) == len(body)
            print(f"Verified {owner} read-only inventory and byte count")
            check_local_review(db, witness, key, scope, revision, grant, signature)
            print(f"Verified {owner} local review, destination change and replay refusal")
        check_review_restart(path, record, (key, scope, revision, grant, signature))
    print(f"Verified {owner} sender proof, changed report refusal, retry and reopen")


def review_reservation(path, record, evidence, target, policy, seed, decide):
    from cryptography.hazmat.primitives.asymmetric import mldsa

    key, scope, revision, grant, signature = evidence
    operator = mldsa.MLDSA65PrivateKey.from_seed_bytes(seed)
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db,
        closing(sqlite3.connect(record.as_uri() + "?mode=ro", uri=True)) as witness,
        target.open("xb", buffering=0) as handle,
    ):
        choice = quarantine.LocalChoice(handle, policy, operator.public_key().public_bytes_raw())

        def consent(request):
            assert not db.in_transaction and not witness.in_transaction
            return decide(request, operator.sign(request.message(), quarantine.EXPORT_REVIEW), handle)

        quarantine.review_export(
            db,
            key,
            scope,
            revision,
            witness=witness,
            grant=grant,
            signature=signature,
            resolve=lambda: choice,
            decide=consent,
        )


def interrupt_review(path, record, evidence, target, policy, seed):
    def interrupt(request, signed, handle):
        # Save only the synthetic public proof for an intentional replay on restart.
        (path.parent / "proof.bin").write_bytes(request.message() + signed)
        assert handle.write(b"local edit") == 10
        os.fsync(handle.fileno())
        os._exit(55)

    review_reservation(path, record, evidence, target, policy, seed, interrupt)


def check_review_restart(path, record, evidence):
    from cryptography.hazmat.primitives.asymmetric import mldsa

    selected = path.parent.resolve() / "selection"
    selected.mkdir()
    target = selected / "reserved.bin"
    seed, policy = os.urandom(32), os.urandom(32)
    args = (path, record, evidence, target, policy, seed)
    before = path.read_bytes(), record.read_bytes()
    check_exit(interrupt_review, args, 55)
    proof = (path.parent / "proof.bin").read_bytes()
    message, stale = proof[:-3309], proof[-3309:]
    public = mldsa.MLDSA65PrivateKey.from_seed_bytes(seed).public_key()
    public.verify(stale, message, quarantine.EXPORT_REVIEW)
    assert target.read_bytes() == b"local edit"
    previous = selected.with_name("preserved")
    selected.rename(previous)
    selected.mkdir()

    def replay(request, signed, handle):
        assert request.nonce != message[:32]
        return stale

    try:
        review_reservation(*args, replay)
    except Error as exc:
        assert str(exc) == file_grants.INVALID
    else:
        raise AssertionError("Accepted interrupted approval after restart")
    assert target.read_bytes() == b""
    target.rename(selected / "declined.bin")
    review_reservation(*args, lambda request, signed, handle: signed)
    assert target.read_bytes() == (selected / "declined.bin").read_bytes() == b""
    assert (previous / target.name).read_bytes() == b"local edit"
    assert before == (path.read_bytes(), record.read_bytes())
    print("Verified interrupted consent, preserved edit, stale refusal and fresh review")


def check_local_review(db, witness, key, scope, revision, grant, signature):
    """A fixed local test operator. No path, private material or approval crosses runners."""
    from cryptography.hazmat.primitives.asymmetric import mldsa

    operator = mldsa.MLDSA65PrivateKey.generate()
    public = operator.public_key().public_bytes_raw()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        selected = root / "selected"
        child = selected / "local"
        child.mkdir(parents=True)
        first = child / "reserved.bin"
        second = child / "alternate.bin"
        with ExitStack() as handles:
            initial, descriptor = quarantine._directory_chain(first, handles)
            if sys.platform == "win32":
                assert descriptor is None
                assert all(len(item[-1]) == 24 for item in initial)
            else:
                assert descriptor is not None and not os.get_inheritable(descriptor)
                assert os.path.samestat(os.fstat(descriptor), child.stat())
                print("Verified descriptor-relative directory review")
        previous = root / "previous"
        selected.rename(previous)
        selected.mkdir()
        (previous / "local").rename(child)
        with ExitStack() as handles:
            updated, _ = quarantine._directory_chain(first, handles)
        assert initial[-1] == updated[-1] and initial != updated
        print("Verified directory identity change above the selected parent")
        with first.open("xb", buffering=0) as handle, second.open("xb", buffering=0) as alternate:
            choice = quarantine.LocalChoice(handle, os.urandom(32), public)
            changed = quarantine.LocalChoice(alternate, choice.policy, public)
            exercise_review(db, witness, key, scope, revision, grant, signature, operator, choice, changed)
        assert first.read_bytes() == b"local edit" and second.read_bytes() == b""
        print("Verified live file reservation and refusal after a local edit")


def check_windows_consent(review, choice):
    """Observe real Win32 handles without replacing any operating system calls."""
    from dailies import windows_directory as native

    live = {}
    released = []
    inspected = False
    read = native._read
    close = native._close

    def remember(api, handle, field, size):
        value = read(api, handle, field, size)
        if field == native.FILE_ID_INFO:
            assert handle not in live
            live[handle] = (api, value)
        return value

    def release(api, handle):
        close(api, handle)
        del live[handle]
        released.append(handle)

    def cancel(request):
        nonlocal inspected
        assert len(live) == len(Path(choice.reservation.name).parents)
        for handle, (api, identity) in live.items():
            assert read(api, handle, native.FILE_ID_INFO, 24) == identity
        inspected = True
        return None

    with patch.object(native, "_read", remember), patch.object(native, "_close", release):
        try:
            review(lambda: choice, cancel)
        except Error as exc:
            assert str(exc) == quarantine.REVIEW_ERROR
        else:
            raise AssertionError("A cancelled decision was accepted")
    assert inspected and not live and len(released) == len(Path(choice.reservation.name).parents)
    print("Verified live Windows directory identities and cleanup on cancellation")


def exercise_review(db, witness, key, scope, revision, grant, signature, operator, choice, changed):
    approvals = []

    def sign(request):
        assert request.destination == choice.destination
        approvals.append(operator.sign(request.message(), quarantine.EXPORT_REVIEW))
        return approvals[-1]

    def review(resolve, decide):
        quarantine.review_export(
            db,
            key,
            scope,
            revision,
            witness=witness,
            grant=grant,
            signature=signature,
            resolve=resolve,
            decide=decide,
        )

    if sys.platform == "win32":
        check_windows_consent(review, choice)
    review(lambda: choice, sign)

    def edit(request):
        signed = sign(request)
        choice.reservation.write(b"local edit")
        return signed

    for resolve, decide in (
        (lambda: choice, lambda _: approvals[0]),
        (iter((choice, changed)).__next__, sign),
        (lambda: choice, edit),
    ):
        try:
            review(resolve, decide)
        except Error as exc:
            assert str(exc) in {file_grants.INVALID, quarantine.REVIEW_ERROR}
        else:
            raise AssertionError("Local review accepted a replay or a changed destination")


def check_quarantine(reports):
    # Public cross-platform fixtures, signed locally with independent synthetic keys.
    from cryptography.hazmat.primitives.asymmetric import mldsa

    issuer = mldsa.MLDSA65PrivateKey.generate()
    sender = mldsa.MLDSA65PrivateKey.generate()
    pin = issuer.public_key().public_bytes_raw()
    grant = file_grants.Grant(1, 4102444800, sender.public_key().public_bytes_raw())
    key, scope = os.urandom(32), os.urandom(32)
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as separate:
        record = Path(separate) / "record.db"
        root = Path(tmp)
        path = root / "held.db"
        local = root / "Local edits.txt"
        local.write_bytes(b"preserve")
        with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(record)) as witness:
            quarantine.initialize(db, key, scope, pin, witness=witness)
            signed = issuer.sign(grant.message(scope), file_grants.GRANT)
            assert quarantine.authorize(db, key, scope, pin, grant, signed, witness=witness)
        payloads = [b"synthetic marker: Local edits.txt"] + reports
        pins = [(os.urandom(32), hashlib.sha256(body).digest()) for body in payloads]
        signatures = [
            sender.sign(grant.revision(scope, rev, digest), file_grants.REVISION) for rev, digest in pins
        ]
        for split in (False, True):
            check_exit(
                interrupt_hold,
                (path, record, key, scope, pins[0][0], payloads[0], grant, signatures[0], split),
                54 if split else 53,
            )
        with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(record)) as witness:
            assert db.execute("SELECT count(*) FROM held").fetchone() == (0,)
            assert quarantine.inventory(db, key, scope, witness=witness) == quarantine.Inventory(
                False, (), (pins[0][0],)
            )
            # The independent record reserved the interrupted revision.
            try:
                quarantine.hold(
                    db,
                    key,
                    scope,
                    *pins[1],
                    payloads[1],
                    grant=grant,
                    witness=witness,
                    signature=signatures[1],
                    max_bytes=1048576,
                    byte_budget=10485760,
                    slots=10,
                )
            except Error as exc:
                assert str(exc) == quarantine.RECOVERY
            else:
                raise AssertionError("Accepted unrelated work before recovering the split commit")
            for (rev, digest), body, signature in zip(pins, payloads, signatures, strict=True):
                for expected in (True, False):
                    assert (
                        quarantine.hold(
                            db,
                            key,
                            scope,
                            rev,
                            digest,
                            body,
                            grant=grant,
                            witness=witness,
                            signature=signature,
                            max_bytes=1048576,
                            byte_budget=10485760,
                            slots=10,
                        )
                        is expected
                    )
        with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(record)) as witness:
            with closing(sqlite3.connect(":memory:")) as old:
                db.backup(old)
                revoked = file_grants.Grant(2, 0, None)
                decision = issuer.sign(revoked.message(scope), file_grants.GRANT)
                assert quarantine.authorize(db, key, scope, pin, revoked, decision, witness=witness)
                old.backup(db)
            try:
                quarantine.hold(
                    db,
                    key,
                    scope,
                    *pins[0],
                    payloads[0],
                    grant=grant,
                    witness=witness,
                    signature=signatures[0],
                    max_bytes=1048576,
                    byte_budget=10485760,
                    slots=10,
                )
            except Error as exc:
                assert str(exc) == quarantine.RECOVERY
            else:
                raise AssertionError("Restored a revoked permission")
            print("Verified split-commit repair and refusal of a pre-revocation backup")
            assert quarantine.authorize(db, key, scope, pin, revoked, decision, witness=witness)
        with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(record)) as witness:
            try:
                quarantine.hold(
                    db,
                    key,
                    scope,
                    *pins[0],
                    payloads[0],
                    grant=grant,
                    witness=witness,
                    signature=signatures[0],
                    max_bytes=1048576,
                    byte_budget=10485760,
                    slots=10,
                )
            except Error as exc:
                assert str(exc) == file_grants.INVALID
            else:
                raise AssertionError("Accepted a replay after sender revocation")
            print("Verified signed quarantine admission and revocation after reopen")
            for rev, digest in pins:
                quarantine.verify(db, key, scope, rev, digest)
            assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert local.read_bytes() == b"preserve" and set(root.iterdir()) == {local, path}
        raw = path.read_bytes()
        assert key not in raw and all(body not in raw for body in payloads)
        print("Verified quarantine recovery and six cross-platform reports")


def receive(source, root):
    folder = root / "Données 東京"
    folder.mkdir()
    local = root / "Local edits.txt"
    local.write_bytes(b"preserve")
    reader = team.Folder(folder)
    first = {}
    second = {}
    paths = list(source.glob("dailies-*.json"))
    assert len(paths) == 2 * len(PLATFORMS), "Expected two reports from each publisher"
    owners = {}
    for path in paths:
        report = team.read_file(path)
        publisher = report["source"]
        assert owners.setdefault(publisher, report["owner"]) == report["owner"]
        revision = report["revision"]
        assert revision in (1, 2)
        assert path.name == f"dailies-{publisher}-{revision % 2}.json"
        files = first if revision == 1 else second
        files[publisher] = path.read_bytes()
    assert len(first) == len(PLATFORMS) and first.keys() == second.keys()
    assert set(owners.values()) == set(PLATFORMS.values())
    for publisher, body in second.items():
        check_sender(source, owners[publisher], body)
    check_quarantine([*first.values(), *second.values()])
    expected = {}
    for publisher, data in first.items():
        target = folder / f"dailies-{publisher}-1.json"
        expected[target] = data
        target.write_bytes(data)
    check(reader, 1)
    for publisher, latest in second.items():
        (folder / f"dailies-{publisher}-0.json").write_bytes(latest[:32])
    check(reader, 1, incomplete=True)
    check(team.Folder(folder), 1, incomplete=True)
    for publisher, latest in second.items():
        temporary = folder / "sync.part"
        temporary.write_bytes(latest)
        target = folder / f"dailies-{publisher}-0.json"
        temporary.replace(target)
        expected[target] = latest
        duplicate = folder / f"dailies-{publisher}-copy.json"
        duplicate.write_bytes(latest)
        expected[duplicate] = latest
    check(reader, 2)
    check(team.Folder(folder), 2)
    # Deliver the old generation alone after the newer generation was observed.
    for path in list(expected):
        if not path.name.endswith("-1.json"):
            path.unlink()
    reports, warnings = reader.read(NOW)
    assert len(warnings) == len(PLATFORMS) and all("Delayed snapshot" in w for w in warnings)
    assert len(reports) == len(PLATFORMS) and all(r["revision"] == 2 for r in reports)
    for path, data in expected.items():
        if not path.exists():
            path.write_bytes(data)
    check(reader, 2)
    check(team.Folder(folder), 2)
    assert {p: p.read_bytes() for p in folder.iterdir()} == expected
    assert local.read_bytes() == b"preserve" and set(root.iterdir()) == {folder, local}


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run this check with assertions enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["publish", "receive"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    platform = PLATFORMS[sys.platform]
    if args.action == "publish":
        publish(args.folder, platform)
        print(f"{platform} published two synthetic revisions")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            receive(args.folder, Path(tmp))
        print(f"{platform} read all three publishers and recovered after an interrupted copy")
