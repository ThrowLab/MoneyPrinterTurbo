"""Answer Runpod health checks on ``$PORT_HEALTH`` when it differs from ``$PORT``.

Runpod polls ``HEALTH_CHECK_PATH`` (default ``/ping``) on ``PORT_HEALTH``.
When that port is not the API port, this sidecar forwards the check to the
API's own ``/ping`` and maps the result to the Runpod contract:

* API answers 200  -> 200 (healthy)
* API not up yet   -> 204 (initializing)
* anything else    -> 503 (unhealthy)

https://docs.runpod.io/serverless/load-balancing/overview#health-checks
"""

from __future__ import annotations

import http.client
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API_PORT = int(os.environ.get("PORT", "80"))
HEALTH_PORT = int(os.environ.get("PORT_HEALTH", "80"))
HEALTH_PATH = os.environ.get("HEALTH_CHECK_PATH", "") or "/ping"


def api_status(port: int = API_PORT, timeout: float = 5.0) -> int:
    """Return the Runpod status code for the API's current ``/ping`` result."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/ping")
        status = connection.getresponse().status
    except ConnectionRefusedError:
        return 204
    except OSError:
        return 503
    finally:
        connection.close()
    return 200 if status == 200 else 503


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - stdlib handler name
        if self.path.split("?", 1)[0] != HEALTH_PATH:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        status = api_status()
        body = b'"pong"' if status == 200 else b""
        self.send_response(status)
        if body:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        # Runpod polls frequently; keep the worker log readable.
        return


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", HEALTH_PORT), HealthHandler)
    server.serve_forever()


if __name__ == "__main__":
    main()
