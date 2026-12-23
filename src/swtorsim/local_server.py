"""Shared base of the local web servers: simulator, Rotation Builder and Debugger.

They listen on this PC only, but any website open in a browser on this PC can still send them requests, and they save
files. ``LocalRequestHandler`` answers only requests made by the server's own pages.
"""

import json
import re
from http.server import BaseHTTPRequestHandler

from src.swtorsim.data_access import web_request

# localhost or a plain IP address. Any other name could be a website's own domain that it pointed at this PC.
_LOCAL_HOST = re.compile(r"(localhost|\d{1,3}(\.\d{1,3}){3}|\[[0-9a-f:]+\])(:\d{1,5})?", re.IGNORECASE)


class LocalRequestHandler(BaseHTTPRequestHandler):
    """Refuses requests from other websites before they are routed, and keeps file access inside ``data/``."""

    def handle_one_request(self) -> None:
        with web_request():
            super().handle_one_request()

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        reason = self._refusal_reason()
        if reason is None:
            return True
        self._refuse(reason)
        return False

    def _refusal_reason(self) -> str | None:
        host = self.headers.get("Host", "")
        if not _LOCAL_HOST.fullmatch(host):
            return f"Open this page as http://127.0.0.1:{self.server.server_address[1]}/ instead."
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower() != f"http://{host}".lower():
            return "This request came from another website."
        # Browsers also label requests that carry no Origin. Following a link here is fine, embedding a page or data is not.
        if self.headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin"):
            if self.command != "GET" or self.headers.get("Sec-Fetch-Dest") != "document":
                return "This request came from another website."
        # A form on another website cannot send JSON, which also covers browsers without the two headers above.
        if self.headers.get("Content-Length", "0") != "0" and self.headers.get_content_type() != "application/json":
            return "Requests to this server must be sent as JSON."
        return None

    def _refuse(self, reason: str) -> None:
        # Read what was sent first: closing with unread data can drop the answer before the sender sees it.
        length = self.headers.get("Content-Length", "")
        if length.isdecimal():
            self.rfile.read(min(int(length), 65536))
        body = json.dumps({"error": reason}).encode("utf-8")
        self.send_response(403)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
