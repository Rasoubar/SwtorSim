"""Rotations that were not loaded from the server (imported files, edited JSON) get the same checks as saved ones."""

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from src.swtorsim import data_access, web_gui
from src.swtorsim.pyodide_bridge import dispatch
from src.swtorsim.rotation_builder import RotationBuilderRequestHandler, checked_rotation_file

ROOT = Path(__file__).resolve().parents[1]
HOSTILE = "<img src=x onerror=alert(1)>"


def step(**fields) -> list[dict]:
    return [{"type": "fixed", "ability_id": "maul", **fields}]


class RotationParseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builder = cls.serve(RotationBuilderRequestHandler)
        cls.simulator = cls.serve(web_gui.SimulatorRequestHandler)

    @classmethod
    def serve(cls, handler) -> str:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_address[1]}"

    def request(self, path: str, body: dict | None = None, server: str | None = None) -> dict:
        url = (server or self.builder) + path
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(url, data, {"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return json.load(error)

    def test_an_imported_file_loads_like_a_saved_one(self):
        files = sorted((ROOT / "data" / "rotations").rglob("*.json"))
        self.assertTrue(files)
        for file in files:
            with self.subTest(file=file.name):
                content = json.loads(file.read_text(encoding="utf-8-sig"))
                saved = self.request(f"/api/rotation?path={file.relative_to(ROOT).as_posix()}")
                del saved["path"], saved["filename"]
                self.assertEqual(self.request("/api/rotation/parse", {"content": content}), saved)
                self.assertEqual(json.loads(dispatch("PARSE_ROTATION", json.dumps({"content": content}))), saved)

    def test_extra_blocks_survive_loading_and_importing(self):
        content = {
            "blocks": [{"name": "Execute", "steps": step(), "leave": {"used": "maul"}}],
            "sequence": [*step(), {"type": "loop_anchor"}, {"type": "block_enter", "block": "Execute"}],
        }
        for loaded in (
            self.request("/api/rotation/parse", {"content": content}),
            json.loads(dispatch("PARSE_ROTATION", json.dumps({"content": content}))),
        ):
            self.assertEqual((loaded["steps"], loaded["blocks"]), (content["sequence"], content["blocks"]))
        self.assertEqual(checked_rotation_file(content), (content, []))

    def test_text_is_refused_where_a_number_belongs(self):
        for name, content in {
            "lead": step(lead_time=HOSTILE),
            "clip ticks": step(clip={"channel_min_ticks": HOSTILE}),
            "clip seconds": step(clip={"channel_min_seconds": HOSTILE}),
            "stop ticks": step(stop={"after_ticks": HOSTILE}),
            "stop seconds": step(stop={"after_seconds": HOSTILE}),
            "stop GCDs": step(stop={"after_gcds": HOSTILE}),
            "pre-combat wait": {"pre_combat": [{"wait": HOSTILE}], "sequence": []},
            "weave lead": {"weave": [{"ability_id": "maul", "lead_time": HOSTILE}], "sequence": []},
        }.items():
            with self.subTest(field=name):
                self.assertIn("error", self.request("/api/rotation/parse", {"content": content}))
                self.assertIn("error", json.loads(dispatch("PARSE_ROTATION", json.dumps({"content": content}))))

    def test_an_import_into_the_simulator_is_checked_too(self):
        steps = step(note=HOSTILE, clip={"extra": HOSTILE}) + [{"type": HOSTILE, "ability_id": "maul"}]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "data").mkdir()
            with mock.patch.object(web_gui, "SWTORSIM_ROOT", root), mock.patch.object(data_access, "DATA_DIR", root / "data"):
                result = self.request("/api/custom_file/import", {"filename": "a.json", "content": steps}, self.simulator)
            stored = (root / result["path"]).read_text(encoding="utf-8")
        in_browser = json.loads(dispatch("CHECK_ROTATION_FILE", json.dumps({"content": steps})))
        self.assertEqual(json.loads(stored), [{"type": "fixed", "ability_id": "maul", "clip": {}}])
        self.assertEqual(json.loads(in_browser["content"]), json.loads(stored))
        self.assertEqual(result["warnings"], in_browser["warnings"])
        self.assertIn("unknown step type", result["warnings"][0])

    def test_the_check_keeps_every_shipped_rotation_as_it_is(self):
        for file in sorted((ROOT / "data" / "rotations").rglob("*.json")):
            with self.subTest(file=file.name):
                content = json.loads(file.read_text(encoding="utf-8-sig"))
                if isinstance(content, dict):
                    content.pop("notes", None)  # a remark in the file that nothing reads
                self.assertEqual(checked_rotation_file(content), (content, []))


if __name__ == "__main__":
    unittest.main()
