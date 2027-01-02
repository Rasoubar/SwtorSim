"""Extractor: a bad Jedipedia download never replaces a saved name list, and a good one keeps a backup."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SWTORSIM_ROOT = Path(__file__).resolve().parents[1]
if str(SWTORSIM_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(SWTORSIM_ROOT / "src"))

from extractor.gom_cache import ensure_jedipedia_gom_js
from extractor.hashlist import BadNameListError, ensure_jedipedia_hash_list
from extractor.stable_ids import ensure_jedipedia_fnv1a64_js, parse_tag_hashes

HTML = b"<!DOCTYPE html><html><body>Something went wrong</body></html>"
HASHES = b"0000000A#0000000B#/resources/a.txt#0\n0000000C#0000000D#/resources/b.txt#0\n"
GOM = b"var GOM = Object.create(null);\nGOM.classes = Object.create(null);\nGOM.classes['20001'] = 'sysA';\n"
TAGS = b"var x = [\n'tag.abl.one',\n'tag.abl.two',\n];\n"
CASES = (
    (ensure_jedipedia_hash_list, "hashes.bin", HASHES),
    (ensure_jedipedia_gom_js, "gom.js", GOM),
    (ensure_jedipedia_fnv1a64_js, "fnv1a64.js", TAGS),
)


class NameListProtectionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cache = Path(self._tmp.name)

    def fetch(self, ensure, body):
        side = body if isinstance(body, Exception) else None
        reply = None if side else io.BytesIO(body)
        with mock.patch("urllib.request.urlopen", side_effect=side, return_value=reply):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                ensure(self.cache, force_download=True)
        return err.getvalue()

    def test_bad_downloads_keep_the_saved_list(self):
        for ensure, name, good in CASES:
            self.fetch(ensure, good)
            saved = (self.cache / name).read_bytes()
            for bad in (HTML, HTML * 50, b"", good[: len(good) // 3], OSError("offline")):
                with self.subTest(name=name, bad=str(bad)[:30]):
                    self.assertIn("[WARN]", self.fetch(ensure, bad))
                    self.assertEqual((self.cache / name).read_bytes(), saved)
        left = sorted(p.name for p in self.cache.iterdir())
        self.assertEqual(left, ["fnv1a64.js", "gom.js", "hashes.bin"], "temporary files left behind")

    def test_good_download_replaces_and_keeps_a_backup(self):
        for ensure, name, good in CASES:
            with self.subTest(name=name):
                self.fetch(ensure, good)
                before = (self.cache / name).read_bytes()
                extra = {"hashes.bin": b"0000000E#0000000F#/resources/c.txt#0\n", "gom.js": b"\n", "fnv1a64.js": b"\n"}
                self.assertEqual(self.fetch(ensure, good + extra[name]), "")
                self.assertNotEqual((self.cache / name).read_bytes(), before)
                self.assertEqual((self.cache / (name + ".bak")).read_bytes(), before)

    def test_bad_first_download_is_an_error(self):
        for ensure, name, _good in CASES:
            with self.subTest(name=name):
                with self.assertRaises(BadNameListError):
                    self.fetch(ensure, HTML)
                self.assertFalse((self.cache / name).exists())

    def test_tags_still_resolve(self):
        self.fetch(ensure_jedipedia_fnv1a64_js, TAGS)
        self.assertEqual(set(parse_tag_hashes(self.cache / "fnv1a64.js").values()), {"tag.abl.one", "tag.abl.two"})


if __name__ == "__main__":
    unittest.main()
