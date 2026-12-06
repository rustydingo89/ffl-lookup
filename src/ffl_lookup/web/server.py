"""Tiny web front end on the standard library's HTTP server.

Routes::

    GET /                 the search page
    GET /api/search?...   JSON, same shape as `ffl-lookup search --json`
    GET /api/license?number=...  validate one FFL number and look it up
    GET /api/status       JSON describing the cache
    GET /healthz          200 "ok"

It is read-only, takes no uploads, and binds to 127.0.0.1 by default. It never
returns street addresses, ZIPs or phone numbers: there is no parameter that turns
them on, because many licensees are home-based. Put it
behind a reverse proxy with TLS (and auth, if you want) before exposing it.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..api import FFLLookup, LookupInputError, StoreError

PAGE = Path(__file__).with_name("index.html")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'"
    ),
}


def _first(params: dict, key: str) -> str | None:
    values = params.get(key)
    return values[0].strip() if values and values[0].strip() else None


def search_from_params(ffl: FFLLookup, params: dict) -> dict:
    """Run a search from parsed query-string parameters. Raises ``LookupInputError``."""
    radius = _first(params, "radius")
    result = ffl.search(
        query=_first(params, "q"),
        zip=_first(params, "zip"),
        radius=radius,
        license=_first(params, "license"),
        contains=_first(params, "contains") in ("1", "true", "on"),
        name=_first(params, "name"),
        state=_first(params, "state"),
        types=params.get("type") or None,
        transfer_capable=_first(params, "transfer") in ("1", "true", "on"),
        limit=_first(params, "limit") or 25,
        include_addresses=False,
    ).to_dict()
    _strip_path(result)
    return result


NO_DATA = (
    "No FFL data is loaded yet. Download the monthly list from the ATF Federal Firearms "
    "Listings page, then run `ffl-lookup import <file>` on this machine "
    "(or `ffl-lookup demo` to try it with made-up data)."
)


def _strip_path(payload: dict) -> dict:
    """The cache's location on disk is nobody's business but the operator's."""
    data = payload.get("data") if "data" in payload else payload
    if isinstance(data, dict):
        data.pop("path", None)
        if data.get("message"):
            data["message"] = (
                NO_DATA
                if "No FFL data" in data["message"]
                else ("The cache needs rebuilding. Run `ffl-lookup reindex` on this machine.")
            )
    return payload


def license_from_params(ffl: FFLLookup, params: dict) -> dict:
    number = _first(params, "number") or ""
    if len(number) > 60:
        raise LookupInputError("That is too long to be a license number.")
    return _strip_path(ffl.check_license(number))


def _public_store_error(exc: Exception) -> str:
    """Say what is wrong without showing file paths from the server."""
    text = str(exc)
    if "No FFL data" in text:
        return NO_DATA
    if "different version" in text:
        return "The cache needs rebuilding. Run `ffl-lookup reindex` on this machine."
    return "The FFL cache could not be read. Check the server's console."


def make_handler(ffl: FFLLookup):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ffl-lookup"
        sys_version = ""

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self) -> bool:
            """On a loopback bind, only answer to loopback host names (blocks DNS rebinding)."""
            bound = self.server.server_address[0]
            if bound not in ("127.0.0.1", "::1"):
                return True
            host = (self.headers.get("Host") or "").strip().lower()
            if host.startswith("["):
                name = host[1 : host.find("]")] if "]" in host else host
            else:
                name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
            return name in ("", "127.0.0.1", "localhost", "::1")

        def _json(self, code: int, payload: dict) -> None:
            self._send(code, json.dumps(payload).encode(), "application/json; charset=utf-8")

        def do_GET(self):  # noqa: N802 - http.server API
            url = urlparse(self.path)
            if not self._host_ok():
                self._json(421, {"error": "Unexpected Host header"})
            elif len(self.path) > 2048:
                self._json(414, {"error": "Request too long"})
            elif url.path == "/":
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/healthz":
                self._send(200, b"ok", "text/plain")
            elif url.path == "/api/status":
                self._json(200, _strip_path(ffl.status().to_dict()))
            elif url.path == "/api/search":
                try:
                    self._json(200, search_from_params(ffl, parse_qs(url.query)))
                except LookupInputError as exc:
                    self._json(400, {"error": str(exc)})
                except StoreError as exc:
                    self._json(503, {"error": _public_store_error(exc)})
            elif url.path == "/api/license":
                try:
                    self._json(200, license_from_params(ffl, parse_qs(url.query)))
                except LookupInputError as exc:
                    self._json(400, {"error": str(exc)})
                except StoreError as exc:
                    self._json(503, {"error": _public_store_error(exc)})
            else:
                self._json(404, {"error": "Not found"})

        def do_POST(self):  # noqa: N802
            self._json(405, {"error": "Read-only"})

        do_PUT = do_DELETE = do_PATCH = do_POST

        def log_message(self, fmt, *args):  # keep logs short, no query strings
            print(f"{self.address_string()} {self.command} {urlparse(self.path).path} -> {args[1]}")

    return Handler


def create_server(ffl: FFLLookup, host: str = "127.0.0.1", port: int = 8787) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(ffl))


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def serve(ffl: FFLLookup, host: str, port: int) -> None:
    server = create_server(ffl, host, port)
    shown = f"[{host}]" if ":" in host else host
    print(f"ffl-lookup web tool on http://{shown}:{server.server_address[1]}  (Ctrl-C to stop)")
    if host not in LOOPBACK:
        print(
            "warning: listening beyond this machine. There is no login; put it behind a "
            "reverse proxy with TLS and auth before exposing it."
        )
    status = ffl.status()
    if not status.ready:
        print("note: " + (status.message or NO_DATA))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
