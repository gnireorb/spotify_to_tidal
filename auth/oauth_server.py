"""
Lightweight local HTTP server to capture OAuth callback codes.
Spins up on the host/port parsed from the redirect URI, waits for
a single callback, then shuts down.
"""

import threading
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler


class _CallbackHandler(BaseHTTPRequestHandler):
    """Handles the OAuth redirect and extracts the authorization code."""

    code: str | None = None
    state: str | None = None
    error: str | None = None
    expected_path: str = "/callback"

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)

        if parsed.path == self.expected_path:
            _CallbackHandler.code = params.get("code", [None])[0]
            _CallbackHandler.state = params.get("state", [None])[0]
            _CallbackHandler.error = params.get("error", [None])[0]

            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            if _CallbackHandler.code:
                self.wfile.write(b"<h2>Authorization successful! You can close this tab.</h2>")
            else:
                msg = _CallbackHandler.error or "Unknown error"
                self.wfile.write(f"<h2>Authorization failed: {msg}</h2>".encode())

            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass  # Silence request logs


def wait_for_callback(redirect_uri: str) -> tuple[str | None, str | None]:
    """
    Parse the redirect_uri to determine host, port, and path, then start
    a local HTTP server and block until the OAuth callback arrives.
    Returns (code, state) or (None, None) on error.
    """
    parsed = urllib.parse.urlparse(redirect_uri)
    host = parsed.hostname or "localhost"
    port = parsed.port or 8888
    path = parsed.path or "/callback"

    _CallbackHandler.code = None
    _CallbackHandler.state = None
    _CallbackHandler.error = None
    _CallbackHandler.expected_path = path

    server = HTTPServer((host, port), _CallbackHandler)
    print(f"  Listening on {host}:{port}{path} ...")
    server.serve_forever()

    if _CallbackHandler.error:
        print(f"  OAuth error: {_CallbackHandler.error}")
        return None, None

    return _CallbackHandler.code, _CallbackHandler.state
