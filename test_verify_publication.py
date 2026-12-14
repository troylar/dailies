import io
import json
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError

from tools.verify_publication import RETRY_DELAYS, expected_hashes, verify

VERSION = "0.4.0"
WHEEL = f"dailies_tracker-{VERSION}-py3-none-any.whl"
SOURCE = f"dailies_tracker-{VERSION}.tar.gz"
MANIFEST = f"{'a' * 64}  {WHEEL}\n{'b' * 64}  {SOURCE}\n"
HASHES = expected_hashes(VERSION, MANIFEST)


def index(*names, corrupt=False):
    entries = [
        {"filename": name, "digests": {"sha256": "c" * 64 if corrupt else HASHES[name]}} for name in names
    ]
    return io.StringIO(json.dumps({"urls": entries}))


class PublicationTests(unittest.TestCase):
    def test_cached_miss_and_partial_index_converge(self):
        fetch = Mock(side_effect=[HTTPError(None, 404, None, {}, None), index(WHEEL), index(SOURCE, WHEEL)])
        sleep = Mock()
        verify(VERSION, HASHES, fetch=fetch, sleep=sleep)
        urls = [call.args[0].full_url for call in fetch.call_args_list]
        self.assertEqual(len(set(urls)), 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [5, 10])

    def test_mismatch_is_immediate(self):
        fetch = Mock(return_value=index(WHEEL, SOURCE, corrupt=True))
        sleep = Mock()
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            verify(VERSION, HASHES, fetch=fetch, sleep=sleep)
        self.assertEqual(fetch.call_count, 1)
        sleep.assert_not_called()

    def test_wait_is_bounded(self):
        fetch = Mock(side_effect=lambda *a, **k: index(WHEEL))
        with self.assertRaisesRegex(TimeoutError, "did not converge"):
            verify(VERSION, HASHES, fetch=fetch, sleep=Mock())
        self.assertEqual(fetch.call_count, len(RETRY_DELAYS) + 1)

    def test_manifest_must_contain_two_unique_release_files(self):
        for version, manifest in (
            ("0.4.0.dev0", MANIFEST),
            (VERSION, MANIFEST.splitlines()[0]),
            (VERSION, MANIFEST + MANIFEST),
            (VERSION, MANIFEST.replace(".whl", ".zip")),
        ):
            with self.subTest(version=version, manifest=manifest), self.assertRaises(ValueError):
                expected_hashes(version, manifest)
