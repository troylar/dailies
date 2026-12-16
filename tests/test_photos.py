"""Synthetic pixels, real encrypted SQLite, mock keyring and no external requests."""

import base64
import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from contextlib import closing, redirect_stdout
from http.client import HTTPConnection
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from dailies import cli, photos, vault, web
from dailies.storage import Store
from dailies.tracker import Error


@unittest.skipUnless(
    find_spec("PIL") and find_spec("sqlcipher3"), "Install photos and protected test providers"
)
class Photos(unittest.TestCase):
    def setUp(self):
        from PIL import Image, PngImagePlugin

        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / "profile.vault"
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(self.directory),
                DAILIES_DB=str(self.path),
                DAILIES_USER="Sam",
                DAILIES_SESSION="",
                DAILIES_PHOTOS="local",
            )
        )
        self.keys = {}
        ring = self.enterContext(patch.object(vault, "backend")).return_value
        ring.get_password.side_effect = lambda service, key: self.keys.get(key)
        ring.set_password.side_effect = lambda service, key, value: self.keys.update({key: value})
        self.command("vault-create", str(self.path))
        self.client = self.enterContext(patch.object(photos, "HTTPSConnection"))
        self.file = self.directory / "private.png"
        meta = PngImagePlugin.PngInfo()
        meta.add_text("comment", "Private caption")
        image = Image.new("RGB", (400, 300), "green")
        image.save(self.file, pnginfo=meta)
        image.save(self.directory / "example.jpg")
        self.body = self.file.read_bytes()

    def command(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(list(args))
        return out.getvalue()

    def read(self):
        return web.view(self.path, "view=photo", None, False)[2]["image"]

    def test_preview(self):
        args = ("profile", "--revision", "0", "--preview")
        for invalid in [(), ("--remove-photo",), ("--name", "Other")]:
            with self.assertRaisesRegex(Error, "Choose"):
                self.command(*args, *invalid)
        local = ("--photo", str(self.file))
        with self.assertRaisesRegex(Error, "revision"):
            self.command(*args, *local, "--revision", "3")
        self.assertIn("Preview only", self.command(*args, *local))
        preview = json.loads(self.command(*args, *local, "--json"))
        self.assertEqual(base64.b64decode(preview["image"]), photos.thumbnail(self.body))
        self.assertIsNone(self.read())
        self.command("profile", "--revision", "0", *local)
        self.assertEqual(self.read(), preview["image"])
        self.client.assert_not_called()

    def test_import(self):
        from PIL import Image

        self.assertIsNone(self.read())
        self.assertIn("Photo saved", self.command("profile", "--photo", str(self.file), "--revision", "0"))
        data = base64.b64decode(self.read())
        details = json.loads(self.command("storage", "--breakdown", "--json"))["breakdown"]
        self.assertEqual(details["photo_bytes"], len(data))
        self.assertEqual(details["attachment_bytes"], 0)
        self.assertNotIn(b"Private caption", data)
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.size, (256, 256))
            self.assertFalse(image.info)
        with patch.dict(os.environ, DAILIES_USER="Kai"):
            self.assertIsNone(self.read())
        with self.assertRaisesRegex(Error, "revision"):
            self.command("profile", "--revision", "0", "--remove-photo")
        self.command("profile", "--revision", "1", "--name", "Sam")
        self.assertEqual(base64.b64decode(self.read()), data)
        self.command("profile", "--revision", "2", "--photo", str(self.directory / "example.jpg"))
        with patch.dict(os.environ, DAILIES_PHOTOS="initials"):
            with self.assertRaises(Error):
                self.read()
            self.command("profile", "--revision", "3", "--remove-photo")
        self.assertIsNone(self.read())
        self.command("profile", "--revision", "4", "--photo", str(self.file))
        self.command("profile", "--revision", "5", "--reset")
        self.assertIsNone(self.read())
        self.client.assert_not_called()
        with closing(Store(self.path, read_only=True).db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
        self.assertNotIn(data, next(self.path.glob("*.cipher")).read_bytes())

    def test_invalid(self):
        with patch.dict(sys.modules, {"PIL": None}), self.assertRaisesRegex(Error, "extra"):
            photos.thumbnail(self.body)
        with self.assertRaisesRegex(Error, "JPEG"):
            photos.thumbnail(b"other")
        for limit in ["MAX_PIXELS", "MAX_BYTES"]:
            with patch.object(photos, limit, 1), self.assertRaises(Error):
                photos.thumbnail(self.body)
        with (
            patch.dict(os.environ, DAILIES_DB=str(self.directory / "plain.db")),
            self.assertRaisesRegex(Error, "protected"),
        ):
            self.command("profile", "--revision", "0", "--photo", str(self.file))
        with self.assertRaisesRegex(Error, "Gravatar"):
            self.command("profile", "--revision", "0", "--gravatar")
        self.client.assert_not_called()

    def test_remote(self):
        self.enterContext(patch.dict(os.environ, DAILIES_PHOTOS="gravatar"))
        self.enterContext(patch.object(sys.stdin, "isatty", return_value=True))
        self.enterContext(patch.object(photos.getpass, "getpass", return_value=" Sam@Example.org "))
        args = ("profile", "--revision", "0", "--gravatar")
        with patch("builtins.input", return_value="no"), self.assertRaises(Error):
            self.command(*args)
        self.client.assert_not_called()
        conn = self.client.return_value
        response = conn.getresponse.return_value
        response.status = 404
        with patch("builtins.input", return_value="yes"), self.assertRaisesRegex(Error, "unchanged"):
            self.command(*args)
        self.assertIsNone(self.read())
        response.status = 200
        response.read.return_value = self.body
        with patch("builtins.input", return_value="yes"):
            preview = json.loads(self.command(*args, "--preview", "--json"))
            self.assertEqual(base64.b64decode(preview["image"]), photos.thumbnail(self.body))
            self.assertIsNone(self.read())
        with patch("builtins.input", return_value="yes"):
            result = self.command(*args, "--json")
        digest = hashlib.sha256(b"sam@example.org").hexdigest()
        conn.request.assert_called_with("GET", f"/avatar/{digest}?s=256&r=g&d=404")
        self.assertNotIn(digest, result)
        self.assertNotIn("example.org", result)
        self.assertTrue(self.read())
        self.assertEqual(conn.close.call_count, 3)

    def test_web(self):
        server = self.enterContext(web.server(self.path, 0, False))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        host = f"127.0.0.1:{server.server_port}"

        def post(op, revision=0, **fields):
            with closing(HTTPConnection(host, timeout=5)) as conn:
                conn.request(
                    "POST",
                    "/api/photo",
                    json.dumps(dict(op=op, revision=revision, **fields)),
                    {"Origin": "http://" + host, "X-Dailies": "1", "Content-Type": "application/json"},
                )
                response = conn.getresponse()
                body = response.read()
                return response.status, json.loads(body) if response.status != 404 else None

        self.assertEqual(post("remove")[0], 404)
        server.edit = True
        raw = base64.b64encode(self.body).decode()
        response, preview = post("preview", image=raw)
        self.assertEqual(response, 200)
        self.assertIsNone(self.read())
        self.assertEqual(post("save", image=preview["image"])[0], 200)
        self.assertEqual(self.read(), preview["image"])
        self.assertEqual(post("remove")[0], 409)
        self.assertEqual(post("remove", 1)[0], 200)
        self.assertIsNone(self.read())
        self.assertEqual(post("gravatar", 2, consent=True, digest="a" * 64)[0], 409)
        self.client.assert_not_called()
        with patch.dict(os.environ, DAILIES_PHOTOS="gravatar"):
            self.assertEqual(post("gravatar", 2, consent=False, digest="a" * 64)[0], 409)
            self.client.assert_not_called()
            response = self.client.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = self.body
            self.assertEqual(post("gravatar", 2, consent=True, digest="a" * 64)[1], preview)
            self.assertIsNone(self.read())
