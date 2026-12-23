"""The local web servers answer only their own pages, and only touch files inside the data folder."""

import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from src.swtorsim import config_load, data_access, mirror, rotation_builder, run_config, web_gui
from src.swtorsim.debug import debug_api
from src.swtorsim.debug.web_debugger import DebuggerRequestHandler

HANDLERS = {
    "simulator": web_gui.SimulatorRequestHandler,
    "rotation builder": rotation_builder.RotationBuilderRequestHandler,
    "debugger": DebuggerRequestHandler,
}
JSON = {"Content-Type": "application/json"}
# This PC itself, so nothing is sent to another machine even if a check breaks.
NETWORK_PATH = r"\\localhost\share\x.json"

# Method, headers and body of a request. {port} is the server's own port.
REFUSED = {
    "form on another website": ("POST", {"Origin": "https://evil.example", "Content-Type": "text/plain"}, "{}"),
    "script on another website": ("POST", {"Origin": "https://evil.example", **JSON}, "{}"),
    "sandboxed frame": ("POST", {"Origin": "null", **JSON}, "{}"),
    "page of another local program": ("POST", {"Origin": "http://127.0.0.1:1", **JSON}, "{}"),
    "form in a browser that sends no origin": ("POST", {"Content-Type": "text/plain"}, "{}"),
    "body without a type": ("POST", {}, "{}"),
    "website's own domain pointed at this PC": ("GET", {"Host": "evil.example:{port}"}, None),
    "the same, with a matching origin": (
        "POST", {"Host": "evil.example:{port}", "Origin": "http://evil.example:{port}", **JSON}, "{}"),
    "script tag on another website": ("GET", {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "script"}, None),
    "frame on another website": ("GET", {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "iframe"}, None),
}
ALLOWED = {
    "the server's own page": (
        "POST", {"Origin": "http://127.0.0.1:{port}", "Sec-Fetch-Site": "same-origin", **JSON}, "{}"),
    "opened as localhost": ("POST", {"Host": "localhost:{port}", "Origin": "http://localhost:{port}", **JSON}, "{}"),
    "opened by IPv6 address": ("GET", {"Host": "[::1]:{port}"}, None),
    "address bar": ("GET", {"Sec-Fetch-Site": "none", "Sec-Fetch-Dest": "document"}, None),
    "link on another website": ("GET", {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "document"}, None),
    "link from another of these servers": ("GET", {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Dest": "document"}, None),
    "script on this PC": ("POST", JSON, "{}"),
    "request without a body": ("POST", {"Origin": "http://127.0.0.1:{port}"}, None),
}


class ServerTestCase(unittest.TestCase):
    def serve(self, name: str) -> int:
        server = ThreadingHTTPServer(("127.0.0.1", 0), HANDLERS[name])
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server.server_address[1]

    def request(self, port: int, method: str, path: str, headers: dict, body: str | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        self.addCleanup(conn.close)
        conn.request(method, path, body, {k: v.format(port=port) for k, v in headers.items()})
        response = conn.getresponse()
        return response.status, response.read().decode("utf-8")


class WhoMayAskTest(ServerTestCase):
    @mock.patch.dict(debug_api.ACTIONS, {"nothing": lambda payload: {}})  # the debugger only reads known requests
    def test_only_the_servers_own_pages_are_answered(self):
        for name in HANDLERS:
            port = self.serve(name)
            for cases, refused in ((REFUSED, True), (ALLOWED, False)):
                for case, (method, headers, body) in cases.items():
                    with self.subTest(server=name, case=case):
                        status = self.request(port, method, "/api/nothing", headers, body)[0]
                        self.assertEqual(status == 403, refused, status)


class FileAccessTest(ServerTestCase):
    """Runs in a throwaway project folder, so a hole would never touch real files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        for module, name, value in (
            (web_gui, "SWTORSIM_ROOT", self.root),
            (rotation_builder, "SWTORSIM_ROOT", self.root),
            (data_access, "DATA_DIR", self.root / "data"),
        ):
            patcher = mock.patch.object(module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.write("data/builds/ok.json", {"Mastery": 1})
        self.write("secret.json", {"password": "SECRET", "steps": []})
        self.write(".claude/settings.json", {"mine": True})
        self.write("other/custom/x.json", {"mine": True})

    def write(self, rel: str, data: dict) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def read(self, rel: str) -> dict:
        return json.loads((self.root / rel).read_text(encoding="utf-8"))

    def test_only_files_in_the_data_folder_are_read(self):
        outside = ["secret.json", "data/../secret.json", "../secret.json", str(self.root / "secret.json"), NETWORK_PATH]
        for name, route in (
            ("simulator", "/api/build_stats"),
            ("simulator", "/api/run_config"),
            ("rotation builder", "/api/rotation"),
            ("rotation builder", "/api/run_config"),
        ):
            port = self.serve(name)
            for path in outside:
                with self.subTest(route=route, path=path):
                    status, text = self.request(port, "GET", f"{route}?path={quote(path)}", {})
                    self.assertEqual(status, 500)
                    self.assertIn("data folder", text)
                    self.assertNotIn("SECRET", text)
            self.assertEqual(self.request(port, "GET", f"{route}?path=data/builds/ok.json", {})[0], 200)

    def test_an_import_lands_in_its_custom_folder(self):
        port = self.serve("simulator")
        for class_folder, spec_folder in (("../../..", ".claude"), ("..", ".."), (str(self.root), ".claude")):
            body = {"category": "choices", "class_folder": class_folder, "spec_folder": spec_folder,
                    "filename": "../settings.json", "content": {"planted": True}}
            status, text = self.request(port, "POST", "/api/custom_file/import", JSON, json.dumps(body))
            self.assertEqual(status, 200, text)
            self.assertTrue(json.loads(text)["path"].startswith("data/Choices/custom/"), text)
        self.assertEqual(self.read(".claude/settings.json"), {"mine": True})

    def test_the_pages_get_the_script_that_asks(self):
        for name in ("simulator", "rotation builder"):
            status, text = self.request(self.serve(name), "GET", "/save_file.js", {})
            self.assertEqual(status, 200)
            self.assertIn("saveFile", text)

    def test_an_import_never_replaces_a_file_without_asking(self):
        port = self.serve("simulator")

        def send(v, **extra):
            body = {"category": "builds", "filename": "mine.json", "content": {"v": v}, **extra}
            status, text = self.request(port, "POST", "/api/custom_file/import", JSON, json.dumps(body))
            return status, json.loads(text).get("filename")

        self.assertEqual(send(1), (200, "mine.json"))
        self.assertEqual(send(1), (200, "mine.json"))
        self.assertEqual(send(2), (409, "mine.json"))
        self.assertEqual(self.read("data/builds/custom/mine.json"), {"v": 1})
        self.assertEqual(send(2, on_conflict="keep"), (200, "mine_2.json"))
        self.assertEqual(send(2, on_conflict="keep"), (200, "mine_2.json"))
        self.assertEqual(send(3, on_conflict="keep"), (200, "mine_3.json"))
        self.assertEqual(self.read("data/builds/custom/mine.json"), {"v": 1})
        self.assertEqual(send(4, on_conflict="replace"), (200, "mine.json"))
        self.assertEqual(self.read("data/builds/custom/mine.json"), {"v": 4})

    def test_the_builder_asks_only_for_an_imported_rotation(self):
        port = self.serve("rotation builder")

        def send(ability, **extra):
            body = {"class_folder": "assassin", "spec_folder": "hatred", "filename": "mine.json",
                    "steps": [{"type": "fixed", "ability_id": ability}], **extra}
            status, text = self.request(port, "POST", "/api/rotation/save", JSON, json.dumps(body))
            return status, json.loads(text).get("filename"), text

        self.assertEqual(send("thrash")[:2], (200, "mine.json"))
        self.assertEqual(send("maul", on_conflict="ask")[:2], (409, "mine.json"))
        self.assertEqual(send("maul", on_conflict="keep")[:2], (200, "mine_2.json"))
        self.assertEqual(send("maul")[:2], (200, "mine.json"))

    def test_only_custom_files_in_the_data_folder_are_deleted(self):
        port = self.serve("simulator")
        self.write("data/builds/custom/old.json", {})
        for path, status in (("other/custom/x.json", 500), ("data/builds/ok.json", 400), ("data/builds/custom/old.json", 200)):
            got = self.request(port, "POST", "/api/custom_file/delete", JSON, json.dumps({"path": path}))
            self.assertEqual(got[0], status, got)
        self.assertTrue((self.root / "other/custom/x.json").is_file())
        self.assertFalse((self.root / "data/builds/custom/old.json").exists())

    def test_a_network_path_is_refused_before_the_disk_is_touched(self):
        # Merely checking whether a network path exists signs in to that server.
        loaders = {
            "simulator": lambda: web_gui._resolve_workspace_path(NETWORK_PATH),
            "builder": lambda: rotation_builder._resolve_workspace_path(NETWORK_PATH),
            "JSON file": lambda: config_load.load_json_file(NETWORK_PATH),
            "run config check": lambda: run_config._is_file(NETWORK_PATH),
            "ability id": lambda: config_load.fqn_to_relative_path(r"\\localhost\share\x"),
            "mirrored ability id": lambda: mirror._load_parsed_blueprint(r"\\localhost\share\x", self.root / "data", {}),
            "debugger setup": lambda: debug_api.fight_source(None, {"rotation_path": NETWORK_PATH}),
        }
        touched = AssertionError("the disk was touched")
        with data_access.web_request(), \
                mock.patch.object(Path, "exists", side_effect=touched), \
                mock.patch.object(Path, "is_file", side_effect=touched), \
                mock.patch("os.path.exists", side_effect=touched), \
                mock.patch("os.path.isdir", side_effect=touched):
            for name, load in loaders.items():
                with self.subTest(loader=name), self.assertRaisesRegex(ValueError, "data folder"):
                    load()

    def test_a_linked_subfolder_still_works(self):
        real = self.root / "elsewhere"
        self.write("elsewhere/x.json", {"linked": True})
        link = self.root / "data" / "extractor"
        if sys.platform == "win32":
            import _winapi
            _winapi.CreateJunction(str(real), str(link))
        else:
            link.symlink_to(real, target_is_directory=True)
        data_access._allowed_folders.cache_clear()
        with data_access.web_request():
            path = web_gui._resolve_workspace_path("data/extractor/x.json")
            self.assertEqual(config_load.load_json_file(str(path)), {"linked": True})

    def test_the_command_line_is_not_limited(self):
        self.assertEqual(config_load.load_json_file(str(self.root / "secret.json"))["password"], "SECRET")


if __name__ == "__main__":
    unittest.main()
