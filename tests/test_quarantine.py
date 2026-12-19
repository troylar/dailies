"""Only synthetic, opaque payloads enter the disconnected staging store."""

import ctypes
import hashlib
import os
import sqlite3
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric import mldsa

from dailies import file_grants as grants
from dailies import quarantine as q
from dailies import windows_directory
from dailies.tracker import Error


class Quarantine(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "held.db"
        self.db = self.enterContext(closing(sqlite3.connect(self.path)))
        self.key, self.scope, self.rev = (os.urandom(32) for _ in range(3))
        self.body = b"opaque local fixture: example.txt"
        self.digest = hashlib.sha256(self.body).digest()
        custody = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.record = custody / "record.db"
        self.witness = self.enterContext(closing(sqlite3.connect(self.record)))
        self.limits = dict(witness=self.witness, max_bytes=128, byte_budget=2 * len(self.body), slots=2)
        self.issuer = mldsa.MLDSA65PrivateKey.generate()
        self.sender = mldsa.MLDSA65PrivateKey.generate()
        self.pin = self.issuer.public_key().public_bytes_raw()
        self.grant = grants.Grant(1, 4102444800, self.sender.public_key().public_bytes_raw())
        q.initialize(self.db, self.key, self.scope, self.pin, witness=self.witness)
        self.assertTrue(self.apply(self.grant))

    def apply(self, grant, issuer=None):
        signer = issuer or self.issuer
        return q.authorize(
            self.db,
            self.key,
            self.scope,
            signer.public_key().public_bytes_raw(),
            grant,
            signer.sign(grant.message(self.scope), grants.GRANT),
            witness=self.witness,
        )

    def proof(self, rev, digest):
        return dict(
            grant=self.grant,
            signature=self.sender.sign(self.grant.revision(self.scope, rev, digest), grants.REVISION),
        )

    def stage(self, rev=None, body=None, **limits):
        blob = self.body if body is None else body
        return q.hold(
            self.db,
            self.key,
            self.scope,
            self.rev if rev is None else rev,
            hashlib.sha256(blob).digest(),
            blob,
            **self.proof(self.rev if rev is None else rev, hashlib.sha256(blob).digest()),
            **(self.limits | limits),
        )

    def test_identity_and_replay(self):
        with self.assertRaises(Error):
            q.verify(self.db, self.key, self.scope, self.rev, self.digest)
        self.assertTrue(self.stage())
        self.assertFalse(self.stage(slots=1))
        with self.assertRaises(Error):
            self.stage(body=b"other")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertIsNone(q.verify(db, self.key, self.scope, self.rev, self.digest))
        raw = self.path.read_bytes()
        for value in (self.body, self.digest, self.key):
            self.assertNotIn(value, raw)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_boundaries(self):
        for options in [
            dict(slots=0),
            dict(max_bytes=1),
            dict(max_bytes=q.MAX_BYTES + 1),
            dict(slots=201),
            dict(byte_budget=True),
            dict(byte_budget=1),
            dict(body=b""),
            dict(rev=b"x"),
        ]:
            with self.subTest(options=options), self.assertRaises(Error):
                self.stage(**options)
        with self.assertRaises(Error):
            q.hold(
                self.db,
                self.key,
                self.scope,
                self.rev,
                self.digest,
                b"changed",
                **self.proof(self.rev, self.digest),
                **self.limits,
            )
        self.assertTrue(self.stage(max_bytes=len(self.body)))
        self.assertTrue(self.stage(os.urandom(32)))
        with self.assertRaisesRegex(Error, "limit"):
            self.stage(os.urandom(32), slots=3)

    def test_fail_closed(self):
        with self.assertRaises(Error):
            q.initialize(self.db, self.key, self.scope, self.pin, witness=self.witness)
        self.db.execute("BEGIN")
        with self.assertRaises(Error):
            self.stage()
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        for key, scope in [(os.urandom(32), self.scope), (self.key, os.urandom(32))]:
            with self.assertRaises(Error):
                q.hold(
                    self.db,
                    key,
                    scope,
                    self.rev,
                    self.digest,
                    self.body,
                    **self.proof(self.rev, self.digest),
                    **self.limits,
                )
        self.assertTrue(self.stage())
        with self.db:
            self.db.execute("UPDATE held SET revision=?", (self.scope,))
        with self.assertRaises(Error):
            self.stage(self.scope)
        with self.db:
            self.db.execute("UPDATE held SET sealed=X'00'")
        with self.assertRaises(Error):
            self.stage(self.scope)

    def test_competing_writers(self):
        barrier = Barrier(2)

        def write(rev):
            with (
                closing(sqlite3.connect(self.path)) as db,
                closing(sqlite3.connect(self.record)) as witness,
            ):
                barrier.wait(timeout=10)
                try:
                    return q.hold(
                        db,
                        self.key,
                        self.scope,
                        rev,
                        self.digest,
                        self.body,
                        **self.proof(rev, self.digest),
                        **(self.limits | dict(slots=1, witness=witness)),
                    )
                except Error as error:
                    self.assertIn("limit", str(error))
                    return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(write, [self.rev, os.urandom(32)]), [True, False])

    def test_reject_inconsistent_budget(self):
        self.stage()
        with self.db:
            self.db.execute("UPDATE held SET sealed=X'00'")
        with self.assertRaisesRegex(Error, "Cannot verify"):
            self.stage(os.urandom(32))

    def test_revocation_and_rotation(self):
        self.assertFalse(self.apply(self.grant))
        self.assertTrue(self.stage())
        revoked = grants.Grant(2, 0, None)
        self.assertTrue(self.apply(revoked))
        with self.assertRaisesRegex(Error, "Stale"):
            self.apply(self.grant)
        with self.assertRaisesRegex(Error, "conflicting"):
            self.apply(grants.Grant(2, self.grant.expires, self.grant.sender))
        with self.assertRaises(Error):
            self.stage()
        with self.assertRaises(Error):
            self.stage(os.urandom(32))
        q.verify(self.db, self.key, self.scope, self.rev, self.digest)
        new = mldsa.MLDSA65PrivateKey.generate()
        replacement = grants.Grant(3, self.grant.expires, new.public_key().public_bytes_raw())
        self.assertTrue(self.apply(replacement))
        with self.assertRaises(Error):
            self.stage()
        self.grant = replacement
        with self.assertRaises(Error):
            self.stage()
        self.sender = new
        self.assertTrue(self.stage(os.urandom(32)))

    def test_authority_and_scope(self):
        with self.assertRaises(Error):
            self.apply(grants.Grant(2, 0, None), self.sender)
        with self.assertRaises(Error):
            self.apply(grants.Grant(2, 4102444800, self.pin))
        for grant in (
            grants.Grant(True, 0, None),
            grants.Grant(2, 1, None),
            grants.Grant(2, 0, b""),
            grants.Grant(2, -1, None),
            grants.Grant(2, 1, b"invalid"),
        ):
            with self.assertRaises(Error):
                self.apply(grant)
        revoked = grants.Grant(2, 0, None)
        for signature in [
            b"",
            self.issuer.sign(revoked.message(self.scope), grants.REVISION),
            self.issuer.sign(revoked.message(os.urandom(32)), grants.GRANT),
        ]:
            with self.assertRaises(Error):
                q.authorize(
                    self.db, self.key, self.scope, self.pin, revoked, signature, witness=self.witness
                )
        with patch("dailies.team_notices._provider", side_effect=ImportError), self.assertRaises(Error):
            self.stage()
        self.assertTrue(self.stage())

    def test_signature_binds_revision_and_bytes(self):
        proof = self.proof(self.rev, self.digest)
        for rev, body in [(os.urandom(32), self.body), (self.rev, b"another")]:
            with self.assertRaises(Error):
                q.hold(
                    self.db,
                    self.key,
                    self.scope,
                    rev,
                    hashlib.sha256(body).digest(),
                    body,
                    **proof,
                    **self.limits,
                )
        self.assertEqual(self.db.execute("SELECT count(*) FROM held").fetchone(), (0,))

    def test_expiry_during_write(self):
        with (
            patch("dailies.quarantine.time.time", side_effect=[self.grant.expires - 1, self.grant.expires]),
            self.assertRaises(Error),
        ):
            self.stage()
        self.assertEqual(self.db.execute("SELECT count(*) FROM held").fetchone(), (0,))
        with (
            patch("dailies.quarantine.time.time", return_value=self.grant.expires),
            self.assertRaises(Error),
        ):
            self.stage()

    def test_legacy_verify_only(self):
        self.assertTrue(self.stage())
        with self.db:
            self.db.execute("UPDATE custodian SET proof=?", (q._seal(self.key, self.scope, b""),))
        q.verify(self.db, self.key, self.scope, self.rev, self.digest)
        with self.assertRaises(Error):
            self.stage(os.urandom(32))
        with self.assertRaises(Error):
            self.apply(self.grant)

    def test_revoke_before_writer_lock(self):
        original = grants.verify

        def revoke_after_check(*args):
            original(*args)
            if args[-1] == grants.REVISION:
                self.apply(grants.Grant(2, 0, None))

        with patch.object(grants, "verify", revoke_after_check), self.assertRaises(Error):
            self.stage()
        self.assertEqual(self.db.execute("SELECT count(*) FROM held").fetchone(), (0,))

    def test_unconfigured_store_and_revoked_sender(self):
        with (
            closing(sqlite3.connect(":memory:")) as db,
            closing(sqlite3.connect(self.record.with_name("empty.db"))) as witness,
        ):
            q.initialize(db, self.key, self.scope, self.pin, witness=witness)
            with self.assertRaises(Error):
                q.hold(
                    db,
                    self.key,
                    self.scope,
                    self.rev,
                    self.digest,
                    self.body,
                    **self.proof(self.rev, self.digest),
                    **(self.limits | dict(witness=witness)),
                )
            self.assertEqual(db.execute("SELECT count(*) FROM held").fetchone(), (0,))
        revoked = grants.Grant(2, 0, None)
        self.apply(revoked)
        with self.assertRaises(Error):
            q.hold(
                self.db,
                self.key,
                self.scope,
                self.rev,
                self.digest,
                self.body,
                grant=revoked,
                signature=bytes(3309),
                **self.limits,
            )

    def test_interrupted_revocation_can_retry(self):
        revoked = grants.Grant(2, 0, None)
        self.db.execute("""CREATE TRIGGER interrupt AFTER UPDATE ON custodian
                           BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply(revoked)
        self.db.execute("DROP TRIGGER interrupt")
        self.assertTrue(self.apply(revoked))
        self.assertFalse(self.apply(revoked))
        with self.assertRaises(Error):
            self.stage()

    def snapshot(self):
        copy = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.backup(copy)
        return copy

    def test_restore_before_revocation(self):
        self.assertTrue(self.stage())
        old = self.snapshot()
        revoked = grants.Grant(2, 0, None)
        self.assertTrue(self.apply(revoked))
        old.backup(self.db)
        for rev in (self.rev, os.urandom(32)):
            with self.assertRaisesRegex(Error, "recovery"):
                self.stage(rev)
        with self.assertRaisesRegex(Error, "Stale"):
            self.apply(self.grant)
        self.assertTrue(self.apply(revoked))
        self.assertFalse(self.apply(revoked))
        with self.assertRaisesRegex(Error, "authorization"):
            self.stage()
        q.verify(self.db, self.key, self.scope, self.rev, self.digest)

    def test_missing_history(self):
        old = self.snapshot()
        other = os.urandom(32)
        self.stage()
        self.stage(other)
        old.backup(self.db)
        with self.assertRaisesRegex(Error, "recovery"):
            self.stage(os.urandom(32))
        with self.assertRaisesRegex(Error, "Cannot verify"):
            self.stage(body=b"changed after restore")
        self.assertTrue(self.stage(other))
        self.assertTrue(self.stage())
        self.assertFalse(self.stage())
        self.assertNotIn(self.digest, self.record.read_bytes())

    def test_wrong_or_missing_witness(self):
        with closing(sqlite3.connect(self.record.with_name("missing.db"))) as missing:
            for invalid in (self.db, missing):
                with self.assertRaisesRegex(Error, "recovery"):
                    self.stage(witness=invalid)
            with closing(sqlite3.connect(":memory:")) as other:
                q.initialize(other, self.key, self.scope, self.pin, witness=missing)
            with self.assertRaisesRegex(Error, "recovery"):
                self.stage(witness=missing)
        with self.witness:
            self.witness.execute("DELETE FROM recovery")
        with self.assertRaisesRegex(Error, "recovery"):
            self.stage()

    def test_recovery_commit_failure(self):
        self.witness.execute("""CREATE TRIGGER stop AFTER UPDATE ON recovery
            BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.stage()
        self.assertEqual(self.db.execute("SELECT count(*) FROM held").fetchone(), (0,))
        self.witness.execute("DROP TRIGGER stop")
        self.assertTrue(self.stage())

    def test_split_commit(self):
        # Deny just the primary COMMIT. The independent record has already committed.
        def interrupt(code, action, *_):
            if code == sqlite3.SQLITE_TRANSACTION and action == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(interrupt)
        with self.assertRaises(sqlite3.DatabaseError):
            self.stage()
        self.db.set_authorizer(None)
        self.assertEqual(self.db.execute("SELECT count(*) FROM held").fetchone(), (0,))
        with self.assertRaises(Error):
            self.stage(body=b"other")
        self.assertTrue(self.stage())
        revoked = grants.Grant(2, 0, None)
        self.db.set_authorizer(interrupt)
        with self.assertRaises(sqlite3.DatabaseError):
            self.apply(revoked)
        self.db.set_authorizer(None)
        with self.assertRaisesRegex(Error, "recovery"):
            self.stage()
        self.assertTrue(self.apply(revoked))
        self.assertFalse(self.apply(revoked))

    def inventory(self):
        return q.inventory(self.db, self.key, self.scope, witness=self.witness)

    def size(self, revision):
        return q.verified_size(self.db, self.key, self.scope, revision, witness=self.witness)

    def test_inventory_restore(self):
        self.assertEqual(self.inventory(), q.Inventory(False, (), ()))
        other = b"Z" * 32
        self.stage(other)
        before = self.snapshot()
        self.stage()
        self.assertEqual(self.inventory(), q.Inventory(False, tuple(sorted([self.rev, other])), ()))
        revoked = grants.Grant(2, 0, None)
        self.apply(revoked)
        before.backup(self.db)
        self.assertEqual(self.inventory(), q.Inventory(True, (other,), (self.rev,)))
        with self.assertRaisesRegex(Error, "recovery"):
            self.size(other)
        self.apply(revoked)
        self.assertEqual(self.inventory(), q.Inventory(False, (other,), (self.rev,)))
        self.assertEqual(self.size(other), len(self.body))
        for rev in (self.rev, bytes(32), b"bad"):
            with self.assertRaises(Error):
                self.size(rev)

    def test_inventory_read_only(self):
        self.stage()
        paths = self.path, self.record
        before = [p.read_bytes() for p in paths]
        with (
            closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db,
            closing(sqlite3.connect(self.record.as_uri() + "?mode=ro", uri=True)) as witness,
        ):
            self.assertEqual(
                q.inventory(db, self.key, self.scope, witness=witness), q.Inventory(False, (self.rev,), ())
            )
            self.assertEqual(
                q.verified_size(db, self.key, self.scope, self.rev, witness=witness), len(self.body)
            )
        self.assertEqual(before, [p.read_bytes() for p in paths])

    def test_inventory_does_not_claim_integrity(self):
        self.stage()
        with self.db:
            self.db.execute("UPDATE held SET sealed=zeroblob(48)")
        self.assertEqual(self.inventory().present, (self.rev,))
        with self.assertRaises(Error):
            self.size(self.rev)
        with self.db:
            self.db.execute("INSERT INTO held VALUES(?,?)", (bytes(32), b"unknown"))
        with self.assertRaisesRegex(Error, "recovery"):
            self.inventory()
        with self.assertRaisesRegex(Error, "recovery"):
            q.inventory(self.db, self.key, self.scope, witness=self.db)

    def prepare_review(self):
        self.stage()
        self.approver = mldsa.MLDSA65PrivateKey.generate()
        self.target = self.path.parent.resolve() / "review" / "local" / "reserved.bin"
        self.target.parent.mkdir(parents=True)
        self.file = self.enterContext(self.target.open("xb", buffering=0))
        self.choice = q.LocalChoice(
            self.file, os.urandom(32), self.approver.public_key().public_bytes_raw()
        )

    def consent(self, request):
        self.assertFalse(self.db.in_transaction or self.witness.in_transaction)
        return self.approver.sign(request.message(), q.EXPORT_REVIEW)

    def review(self, decide, **overrides):
        options = dict(
            witness=self.witness,
            resolve=lambda: self.choice,
            decide=decide,
            **self.proof(self.rev, self.digest),
        )
        return q.review_export(self.db, self.key, self.scope, self.rev, **(options | overrides))

    def test_explicit_review(self):
        self.prepare_review()
        signed = []

        def approve(request):
            self.assertEqual(request.revision, self.rev)
            self.assertEqual(request.digest, self.digest)
            self.assertEqual(request.size, len(self.body))
            self.assertEqual(request.destination, self.choice.destination)
            self.assertNotIn(self.body, request.message())
            signed.append(self.consent(request))
            return signed[-1]

        before = [p.read_bytes() for p in (self.path, self.record)]
        self.assertIsNone(self.review(approve))
        self.assertEqual(before, [p.read_bytes() for p in (self.path, self.record)])
        with self.assertRaises(Error):
            self.review(lambda _: signed[0])
        with self.assertRaises(Error):
            self.review(lambda _: None)

    def test_review_preserves_edits(self):
        self.prepare_review()

        def edit(request):
            self.assertNotIn(os.fsencode(self.target), request.message())
            self.file.write(b"local edit")
            return self.consent(request)

        with self.assertRaisesRegex(Error, "destination"):
            self.review(edit)
        self.assertEqual(self.target.read_bytes(), b"local edit")
        with self.assertRaises(Error):
            self.review(self.fail)
        self.file.close()
        self.target.write_bytes(b"")
        with self.target.open("ab", buffering=0) as existing, self.assertRaises(Error):
            self.review(
                self.fail, resolve=lambda: q.LocalChoice(existing, self.choice.policy, self.choice.approver)
            )

    @unittest.skipIf(os.name == "nt", "Moving a parent of an open file is platform dependent")
    def test_review_rejects_changed_ancestor(self):
        self.prepare_review()

        def move(request):
            parent = self.target.parent
            old = parent.parent.with_name("previous")
            parent.parent.rename(old)
            parent.parent.mkdir()
            (old / parent.name).rename(parent)
            self.assertTrue(os.path.samestat(os.fstat(self.file.fileno()), self.target.stat()))
            return self.consent(request)

        with self.assertRaisesRegex(Error, "destination"):
            self.review(move)
        self.assertEqual(self.target.read_bytes(), b"")
        self.assertIsNone(self.review(self.consent))

    def windows_api(self):
        api = Mock()
        api.CreateFileW.return_value = 2**34 + 1
        api.CloseHandle.return_value = 1

        def query(handle, field, buffer, size):
            self.assertEqual(handle, api.CreateFileW.return_value)
            if field == 9:
                self.assertEqual(size, 8)
                buffer.raw = stat.FILE_ATTRIBUTE_DIRECTORY.to_bytes(4, "little") + bytes(4)
            else:
                self.assertEqual((field, size), (18, 24))
                buffer.raw = bytes(range(24))
            return 1

        api.GetFileInformationByHandleEx.side_effect = query
        return api

    def test_windows_directory_lifetime(self):
        self.prepare_review()
        api = self.windows_api()
        count = len(self.target.parents)

        def check(request):
            self.assertEqual(api.CreateFileW.call_count, count)
            api.CloseHandle.assert_not_called()
            return self.consent(request)

        with (
            patch.object(q.sys, "platform", "win32"),
            patch.object(ctypes, "WinDLL", create=True, return_value=api),
        ):
            self.review(check)
            self.assertEqual(api.CloseHandle.call_count, 2 * count)
            for call in api.CreateFileW.call_args_list:
                self.assertEqual(call.args[1:], (128, 3, None, 3, 0x02200000, None))

    def test_windows_handle_errors(self):
        self.prepare_review()
        for value in (None, windows_directory.INVALID_HANDLE):
            api = self.windows_api()
            api.CreateFileW.return_value = value
            with (
                patch.object(q.sys, "platform", "win32"),
                patch.object(ctypes, "WinDLL", create=True, return_value=api),
                self.assertRaisesRegex(Error, "destination"),
            ):
                self.review(self.fail)
            api.CloseHandle.assert_not_called()
        for tags in (
            None,
            bytes(8),
            bytes.fromhex("1004000000000000"),
            bytes.fromhex("1000000001000000"),
            bytes.fromhex("1000000000000000"),
        ):
            api = self.windows_api()

            def invalid(handle, field, buffer, size, tags=tags):
                if tags is None:
                    return 0
                buffer.raw = tags if field == 9 else bytes(24)
                return 1

            api.GetFileInformationByHandleEx.side_effect = invalid
            with (
                patch.object(q.sys, "platform", "win32"),
                patch.object(ctypes, "WinDLL", create=True, return_value=api),
                self.assertRaisesRegex(Error, "destination"),
            ):
                self.review(self.fail)
            api.CloseHandle.assert_called_once_with(api.CreateFileW.return_value)
        api = self.windows_api()
        api.CloseHandle.return_value = 0
        with (
            patch.object(ctypes, "WinDLL", create=True, return_value=api),
            self.assertRaises(OSError),
            ExitStack() as stack,
        ):
            windows_directory.pin(self.target.parent, stack)

    def test_windows_identity_change(self):
        self.prepare_review()
        api = self.windows_api()

        def change(request):
            def replacement(handle, field, buffer, size):
                buffer.raw = bytes.fromhex("1000000000000000") if field == 9 else b"x" * 24
                return 1

            api.GetFileInformationByHandleEx.side_effect = replacement
            return self.consent(request)

        with (
            patch.object(q.sys, "platform", "win32"),
            patch.object(ctypes, "WinDLL", create=True, return_value=api),
            self.assertRaisesRegex(Error, "destination"),
        ):
            self.review(change)
        self.assertEqual(api.CloseHandle.call_count, 2 * len(self.target.parents))

    def test_review_rejects_redirected_parent(self):
        self.prepare_review()
        original = os.lstat
        parent = self.target.parent.parent
        for mode, flags in ((stat.S_IFLNK, 0), (stat.S_IFDIR, stat.FILE_ATTRIBUTE_REPARSE_POINT)):

            def inspect(path, mode=mode, flags=flags):
                self.assertNotEqual(Path(path), self.target.parent)
                if Path(path) == parent:
                    return SimpleNamespace(st_mode=mode, st_file_attributes=flags)
                return original(path)

            with (
                patch.object(q.sys, "platform", "win32"),
                patch.object(ctypes, "WinDLL", create=True, return_value=self.windows_api()),
                patch.object(os, "lstat", side_effect=inspect),
                self.assertRaisesRegex(Error, "destination"),
            ):
                self.review(self.fail)

    @unittest.skipUnless(os.name == "posix", "POSIX directory handles")
    def test_anchors_remain_open_through_consent(self):
        self.prepare_review()
        original = os.open
        handles = []

        def observe(name, flags, *, dir_fd=None):
            self.assertTrue(flags & os.O_NOFOLLOW and flags & os.O_DIRECTORY)
            if dir_fd is not None:
                self.assertEqual(dir_fd, handles[-1])
                self.assertNotIn("/", name)
            fd = original(name, flags, dir_fd=dir_fd)
            handles.append(fd)
            return fd

        def inspect(request):
            self.assertEqual(len(handles), len(self.target.parents))
            for fd, parent in zip(handles, reversed(self.target.parents), strict=True):
                self.assertTrue(os.path.samestat(os.fstat(fd), parent.stat()))
                self.assertFalse(os.get_inheritable(fd))
            return self.consent(request)

        def interrupt(request):
            inspect(request)
            raise KeyboardInterrupt

        with patch.object(os, "open", side_effect=observe):
            self.review(inspect)
            self.assertEqual(len(handles), 2 * len(self.target.parents))
            for fd in handles:
                with self.assertRaises(OSError):
                    os.fstat(fd)
            handles.clear()
            with self.assertRaises(KeyboardInterrupt):
                self.review(interrupt)
            for fd in handles:
                with self.assertRaises(OSError):
                    os.fstat(fd)

    @unittest.skipUnless(os.name == "posix", "POSIX directory handles")
    def test_partial_walk_releases_anchors(self):
        self.prepare_review()
        original = os.open
        handles = []

        def refuse(name, flags, *, dir_fd=None):
            if dir_fd is not None:
                raise OSError("private directory")
            handles.append(original(name, flags))
            return handles[-1]

        with (
            patch.object(os, "open", side_effect=refuse),
            self.assertRaisesRegex(Error, "destination") as err,
        ):
            self.review(self.fail)
        self.assertNotIn("private directory", str(err.exception))
        self.assertEqual(len(handles), 1)
        with self.assertRaises(OSError):
            os.fstat(handles[0])

    @unittest.skipUnless(os.name == "posix", "POSIX directory handles")
    def test_redirect_during_review(self):
        self.prepare_review()

        def redirect(request):
            parent = self.target.parent
            moved = parent.with_name("moved")
            parent.rename(moved)
            parent.symlink_to(moved, target_is_directory=True)
            self.assertTrue(os.path.samestat(os.fstat(self.file.fileno()), self.target.stat()))
            return self.consent(request)

        with self.assertRaisesRegex(Error, "destination"):
            self.review(redirect)
        self.assertEqual(self.target.read_bytes(), b"")

    def test_unsupported_platform(self):
        self.prepare_review()
        with patch.object(q.sys, "platform", "other"), self.assertRaisesRegex(Error, "destination"):
            self.review(self.fail)

    def test_directory_scope(self):
        for path in (Path("relative"), self.path / ".." / "reserved", self.path / Path(*(["x"] * 129))):
            with self.assertRaisesRegex(Error, "destination"):
                with ExitStack() as handles:
                    q._directory_chain(path, handles)

    def test_review_checks_live_destination(self):
        self.prepare_review()
        with (
            patch.object(os, "lstat", side_effect=OSError("private filename")),
            self.assertRaisesRegex(Error, "destination"),
        ):
            self.review(self.fail)
        alias = self.path.with_name("alias.bin")
        alias.hardlink_to(self.target)
        with self.assertRaises(Error):
            self.review(self.fail)

    def test_closed_during_review(self):
        self.prepare_review()

        def close(request):
            self.file.close()
            return self.consent(request)

        with self.assertRaises(Error):
            self.review(close)
        self.assertEqual(self.target.read_bytes(), b"")

    @unittest.skipIf(os.name == "nt", "An open reservation cannot be renamed on Windows")
    def test_entry_replaced_while_deciding(self):
        self.prepare_review()

        def replace(request):
            self.target.rename(self.path.with_name("moved"))
            self.target.touch()
            return self.consent(request)

        with self.assertRaises(Error):
            self.review(replace)
        self.assertEqual(self.target.read_bytes(), b"")

    def test_review_requires_local_choice(self):
        self.prepare_review()
        for choice in (
            None,
            q.LocalChoice(b"path", bytes(32), self.choice.approver),
            q.LocalChoice(self.file, bytes(32), self.pin),
            q.LocalChoice(self.file, bytes(32), self.grant.sender),
        ):
            with self.assertRaises(Error):
                self.review(self.fail, resolve=lambda choice=choice: choice)
        with self.assertRaises(Error):
            self.review(self.fail, signature=bytes(3309))
        with self.assertRaises(Error):
            self.review(self.fail, grant=grants.Grant(2, 0, None))
        with self.assertRaises(Error):
            self.review(lambda request: self.sender.sign(request.message(), q.EXPORT_REVIEW))

    def test_selection_changes_during_review(self):
        self.prepare_review()
        for replacement in (
            None,
            q.LocalChoice(
                self.enterContext(self.path.with_name("other.bin").open("xb", buffering=0)),
                self.choice.policy,
                self.choice.approver,
            ),
            q.LocalChoice(self.file, os.urandom(32), self.choice.approver),
        ):
            with self.assertRaises(Error):
                self.review(self.consent, resolve=iter((self.choice, replacement)).__next__)

        def revoke(request):
            self.apply(grants.Grant(2, 0, None))
            return self.consent(request)

        with self.assertRaises(Error):
            self.review(revoke)
        with self.assertRaises(Error):
            self.review(self.fail)

    def test_review_expiry_and_loss(self):
        self.prepare_review()
        with patch.object(q.time, "monotonic", side_effect=[0, 300]), self.assertRaises(Error):
            self.review(self.consent)
        with patch.object(q.time, "time", return_value=self.grant.expires), self.assertRaises(Error):
            self.review(self.fail)

        def remove(request):
            with self.db:
                self.db.execute("DELETE FROM held")
            return self.consent(request)

        with self.assertRaises(Error):
            self.review(remove)

    def test_review_binds_exact_fields(self):
        from dataclasses import replace

        self.prepare_review()
        for field in ("scope", "revision", "digest", "destination", "policy", "nonce", "approver_pin"):
            with self.subTest(field=field), self.assertRaises(Error):
                self.review(
                    lambda request, field=field: self.consent(replace(request, **{field: os.urandom(32)}))
                )
        with self.assertRaises(Error):
            self.review(lambda request: self.consent(replace(request, size=request.size + 1)))
        with self.assertRaises(Error):
            self.review(lambda request: self.consent(replace(request, expires=request.expires + 1)))
        with patch.object(q.time, "time", side_effect=[100, 400]), self.assertRaises(Error):
            self.review(self.consent)
        with patch.object(q.time, "time", side_effect=[100, 99]), self.assertRaises(Error):
            self.review(self.consent)

    def test_revoked_during_destination_recheck(self):
        self.prepare_review()
        lookups = 0

        def resolve():
            nonlocal lookups
            lookups += 1
            if lookups == 2:
                self.assertFalse(self.db.in_transaction or self.witness.in_transaction)
                self.apply(grants.Grant(2, 0, None))
            return self.choice

        with self.assertRaisesRegex(Error, "Export review"):
            self.review(self.consent, resolve=resolve)
        self.assertEqual(lookups, 2)
