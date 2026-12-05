"""Dependency-free HTTP API and dashboard (stdlib only)."""
from __future__ import annotations

import json
import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import io, service
from .errors import EngineError

MAX_BODY = 1_000_000
WEB = Path(__file__).parent / "web" / "index.html"
log = logging.getLogger("bondengine")


def make_handler(data_dir: Path) -> type[BaseHTTPRequestHandler]:
    calendar = io.load_calendar(data_dir / "holidays.json")
    curve = io.load_curve(data_dir / "curve.json")
    samples = {
        "bonds": io.read_json(data_dir / "bonds.json"),
        "settlement": curve.curve_date.isoformat(),
        "demand": dict(zip(("prices", "quantities"), io.load_demand(data_dir / "demand.csv"))),
        "orders": [{"order_id": o.order_id, "price": o.price, "lots": o.lots}
                   for o in io.load_orders(data_dir / "orderbook.csv")],
    }
    routes = {
        "/api/price": lambda body: service.price_request(body, calendar, curve),
        "/api/elasticity": service.elasticity_request,
        "/api/book": service.book_request,
    }

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: HTTPStatus, payload: Any) -> None:
            self._send(status, json.dumps(payload, allow_nan=False).encode(),
                       "application/json")

        def do_GET(self) -> None:  # noqa: N802 (stdlib naming)
            if self.path == "/":
                self._send(HTTPStatus.OK, WEB.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/health":
                self._json(HTTPStatus.OK, {"status": "ok"})
            elif self.path == "/api/samples":
                self._json(HTTPStatus.OK, samples)
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            route = routes.get(self.path)
            if route is None:
                return self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            # Requiring a JSON content type blocks cross-site "simple" requests.
            if self.headers.get_content_type() != "application/json":
                return self._json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                                  {"error": "Content-Type must be application/json"})
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._json(HTTPStatus.LENGTH_REQUIRED, {"error": "length required"})
            if not 0 < length <= MAX_BODY:
                return self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                                  {"error": "body size out of range"})
            try:
                body = io.parse_json(self.rfile.read(length).decode("utf-8"))
                if not isinstance(body, dict):
                    raise EngineError("body must be a JSON object")
                self._json(HTTPStatus.OK, route(body))
            except (EngineError, UnicodeDecodeError) as exc:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception:  # never leak internals; log them
                log.exception("unhandled error on %s", self.path)
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal error"})

        def log_message(self, fmt: str, *args: Any) -> None:
            log.info("%s " + fmt, self.address_string(), *args)

    return Handler


def serve(data_dir: Path, host: str = "127.0.0.1", port: int = 8000) -> None:
    server = ThreadingHTTPServer((host, port), make_handler(data_dir))
    print(f"Dashboard: http://{'localhost' if host == '0.0.0.0' else host}:{port}  (Ctrl+C stops)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
