"""Local web server for the game node viewer: serves tools/node_viewer_ui.html and a read-only JSON API."""

from __future__ import annotations

import json
import re
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

from extractor.viewer_data import ViewerData

ROOT = Path(__file__).resolve().parents[2]
UI_PATH = ROOT / "tools" / "node_viewer_ui.html"
LOCAL_HOSTS = ("127.0.0.1", "localhost")


class _Server(ThreadingHTTPServer):
    request_queue_size = 128  # a page asks for dozens of icons at once; with the default of 5 some are refused


def make_handler(data: ViewerData, icons_dirs: list[Path], attacks: Callable[[], dict[str, Any]] | None = None) -> type[BaseHTTPRequestHandler]:
    icons = {path.name.lower(): path for folder in reversed(icons_dirs) if folder.is_dir() for path in folder.glob("*.png")}
    game_changed = data.game_changed()

    def api(name: str, query: dict[str, str]):
        if name == "home":
            return {"disciplines": data.disciplines(), "built": data.meta["built"], "nodes": data.meta["nodes"],
                    "pts": data.meta["pts"], "game_changed": game_changed}
        if name == "discipline":
            return data.discipline(query.get("fqn", ""))
        if name == "map":
            return data.class_map(query.get("fqn", ""))
        if name == "node":
            return data.node(query.get("key", ""), query.get("dis") or None)
        if name == "tags":
            return data.tags(query.get("dis", ""))
        if name == "tag":
            return data.tag(query.get("key", ""), query.get("dis", ""))
        if name == "picked":
            return data.picked(query.get("key", ""), query.get("dis", ""), query.get("talents", "").split(","))
        if name == "bosses":
            return {"raids": data.bosses(), "players": data.players()}
        if name == "boss":
            return data.boss(query.get("key", ""), query.get("dis", ""), query.get("gear") != "0")
        if name == "plan":
            return data.plan(query.get("key", ""))
        if name == "story":
            return data.story(query.get("key", ""), query.get("mode", ""))
        if name == "attacks":
            return attacks() if attacks else None
        if name == "search":
            return data.search(query.get("q", ""))
        return None

    class Handler(BaseHTTPRequestHandler):
        server_version = "SwtorSimNodeViewer/1.0"

        def log_message(self, format, *args):  # keep the console quiet
            pass

        def _send(self, status: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, value) -> None:
            self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            # Another website can point its own name at this computer; only answer to the local names.
            if re.sub(r":\d+$", "", self.headers.get("Host") or "") not in LOCAL_HOSTS:
                self._json(403, {"error": "local access only"})
                return
            url = urlsplit(self.path)
            query = {key: values[0] for key, values in parse_qs(url.query).items()}
            try:
                if url.path in ("/", "/index.html"):
                    self._send(200, UI_PATH.read_bytes(), "text/html; charset=utf-8")
                elif url.path.startswith("/icons/"):
                    icon = icons.get(unquote(url.path[len("/icons/"):]).lower())
                    if icon is None:
                        self._json(404, {"error": "no such icon"})
                    else:
                        self._send(200, icon.read_bytes(), "image/png", cache="public, max-age=86400")
                else:
                    result = api(url.path.removeprefix("/api/"), query) if url.path.startswith("/api/") else None
                    self._json(200 if result is not None else 404, result if result is not None else {"error": "not found"})
            except (BrokenPipeError, ConnectionError):
                pass
            except Exception as exc:  # report to the page instead of dropping the connection
                traceback.print_exc()
                self._json(500, {"error": f"{type(exc).__name__}: {exc}"})

    return Handler


def serve(data: ViewerData, icons_dirs: list[Path], *, port: int = 8790, open_browser: bool = True,
          attacks: Callable[[], dict[str, Any]] | None = None) -> None:
    """Serve on the first free port from ``port`` and block until Ctrl+C. Only reachable from this computer."""
    handler = make_handler(data, icons_dirs, attacks)
    server = None
    for candidate in range(port, port + 20):
        try:
            server = _Server(("127.0.0.1", candidate), handler)
            break
        except OSError:
            continue
    if server is None:
        raise RuntimeError(f"No free port in {port}-{port + 19}")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"[OK] Node viewer running at {url} (Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
