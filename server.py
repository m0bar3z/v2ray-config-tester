"""Tiny stdlib web server: static files plus a POST /api/test endpoint."""

import argparse
import json
import os
import select
import socket
from concurrent.futures import CancelledError
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import ThreadingMixIn

import tester
from subscription import import_links, SubscriptionError
from v2ray_uri import ConfigError, SUPPORTED, split_uris, split_clipboard

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "frontend", "dist")
MAX_BODY = 320 * 1024
BULK_WORKERS = 4
IMPORT_SLOTS = threading.BoundedSemaphore(3)
CONCURRENT_TESTS = threading.Semaphore(6)
DEFAULT_TIMEOUT = tester.DEFAULT_TIMEOUT
TEST_TIMEOUT = 75

STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".webmanifest": "application/manifest+json",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "v2ray-config-tester/1.0"
    protocol_version = "HTTP/1.1"

    def _send(self, code, body=b"", content_type="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, payload):
        self._send(code, json.dumps(payload))

    def log_message(self, fmt, *args):
        if self.server.verbose:
            super().log_message(fmt, *args)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            self._json(200, {"ok": True, "xray": tester.xray_available()})
            return
        self._serve_static(path)

    def do_HEAD(self):
        self.do_GET()

    def _serve_static(self, path):
        relative = "index.html" if path in ("/", "") else path.lstrip("/")
        target = os.path.normpath(os.path.join(STATIC_DIR, relative))
        # Refuse anything that escaped the static directory.
        if not target.startswith(STATIC_DIR + os.sep) and target != STATIC_DIR:
            self._send(403, "forbidden", "text/plain; charset=utf-8")
            return
        # SPA fallback: unknown extensionless paths render the app shell.
        if not os.path.isfile(target) and "." not in os.path.basename(relative):
            relative = "index.html"
            target = os.path.join(STATIC_DIR, relative)
        if not os.path.isfile(target):
            if relative == "index.html":
                self._send(
                    503,
                    "frontend is not built - run ./setup.sh or: "
                    "cd frontend && npm install && npm run build",
                    "text/plain; charset=utf-8",
                )
                return
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        ext = os.path.splitext(target)[1].lower()
        if ext not in STATIC_TYPES:
            self._send(403, "forbidden", "text/plain; charset=utf-8")
            return
        try:
            with open(target, "rb") as handle:
                body = handle.read()
        except OSError:
            self._send(500, "could not read file", "text/plain; charset=utf-8")
            return
        self._send(200, body, STATIC_TYPES[ext])

    def _disconnected(self):
        # Peek without consuming a possible next request on a keep-alive socket.
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            return bool(readable) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def do_POST(self):
        if self.path.split("?", 1)[0] not in ("/api/test", "/api/bulk", "/api/subscription"):
            self._send(404, "not found", "text/plain; charset=utf-8")
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._json(400, {"ok": False, "message": "invalid Content-Length"})
            return
        if length <= 0:
            self._json(400, {"ok": False, "message": "request body is empty"})
            return
        if length > MAX_BODY:
            # The rejected body remains unread; do not treat it as another request.
            self.close_connection = True
            self._json(413, {"ok": False, "message": "request body is too large"})
            return

        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json(400, {"ok": False, "message": "body must be valid JSON"})
            return
        if not isinstance(payload, dict):
            self._json(400, {"ok": False, "message": "body must be a JSON object"})
            return

        if self.path.split("?", 1)[0] == "/api/subscription":
            if self.headers.get_content_type() != "application/json":
                self._json(415, {"ok": False, "message": "Expected JSON."})
            elif not IMPORT_SLOTS.acquire(blocking=False):
                self._json(429, {"ok": False, "message": "Too many imports. Try again shortly."})
            else:
                try:
                    self._json(200, {"ok": True, "uris": import_links(payload.get("url"))})
                except SubscriptionError as exc:
                    self._json(400, {"ok": False, "message": str(exc)})
                finally:
                    IMPORT_SLOTS.release()
            return

        if not tester.xray_available():
            self._json(503, {
                "ok": False,
                "stage": "setup",
                "message": "xray binary is missing - run ./setup.sh to install it",
            })
            return

        if self.path.split("?", 1)[0] == "/api/bulk":
            self._handle_bulk(payload)
            return

        if not CONCURRENT_TESTS.acquire(timeout=5):
            self._json(429, {
                "ok": False,
                "stage": "busy",
                "message": "too many tests running, try again in a moment",
            })
            return
        try:
            result = tester.test_config(
                payload.get("uri", ""), cancelled=self._disconnected,
                url=payload.get("url", ""),
                timeout=payload.get("timeout", DEFAULT_TIMEOUT),
                want_exit_ip=bool(payload.get("exit_ip", True)),
            )
        except CancelledError:
            self.close_connection = True
            return
        except (tester.TestError, ConfigError) as exc:
            self._json(200, {"ok": False, "stage": "input", "message": str(exc), "log": []})
            return
        except Exception as exc:  # never leak a traceback to the client
            self.log_message("internal error: %r", exc)
            self._json(500, {"ok": False, "stage": "error", "message": "internal server error"})
            return
        finally:
            CONCURRENT_TESTS.release()
        self._json(200, result.to_dict())

    def _handle_bulk(self, payload):
        """Test a pasted list of configs, a few in parallel."""
        workers = payload.get("workers", BULK_WORKERS)
        if type(workers) is not int or not 1 <= workers <= tester.MAX_WORKERS:
            self._json(400, {"ok": False, "message": f"workers must be an integer from 1 to {tester.MAX_WORKERS}"})
            return
        raw = payload.get("uris") or payload.get("text") or ""
        skipped = 0
        if isinstance(raw, list):
            uris = [item.strip() for item in raw if isinstance(item, str) and item.strip()]
        elif isinstance(raw, str):
            uris, skipped = split_clipboard(raw)
        else:
            self._json(400, {"ok": False, "message": "uris must be a list or a string"})
            return

        if not uris:
            self._json(400, {"ok": False, "message": "no share links found in the input"})
            return
        try:
            url = tester.normalize_url(payload.get("url", ""))
        except tester.TestError as exc:
            self._json(200, {"ok": False, "stage": "input", "message": str(exc)})
            return

        if payload.get("stream") is True:
            self._stream_bulk(payload, uris, skipped, url, workers)
            return

        def worker():
            return tester.test_many(
                uris,
                url=url,
                timeout=payload.get("timeout", DEFAULT_TIMEOUT),
                want_exit_ip=bool(payload.get("exit_ip", True)),
                workers=workers, cancelled=self._disconnected,
            )

        try:
            with CONCURRENT_TESTS:
                results = worker()
        except CancelledError:
            self.close_connection = True
            return
        except (tester.TestError, ConfigError) as exc:
            self._json(200, {"ok": False, "stage": "input", "message": str(exc)})
            return
        except Exception as exc:
            self.log_message("bulk error: %r", exc)
            self._json(500, {"ok": False, "stage": "error", "message": "internal server error"})
            return

        rows = []
        for uri, result in zip(uris, results):
            row = result.to_dict()
            row["uri"] = uri
            rows.append(row)
        self._json(200, {
            "ok": True,
            "total": len(rows),
            "working": sum(1 for row in rows if row["ok"]),
            "skipped": skipped,
            "results": rows,
        })

    def _stream_bulk(self, payload, uris, skipped, url, workers):
        """Flush one JSON line per finished config; ordinary requests keep JSON."""
        started = False

        def emit(event):
            self.wfile.write((json.dumps(event) + "\n").encode("utf-8"))
            self.wfile.flush()

        done = working = 0

        def on_result(index, result):
            nonlocal done, working
            done += 1
            working += int(result.ok)
            row = result.to_dict()
            row["uri"] = uris[index]
            emit({"type": "result", "index": index, "result": row,
                  "done": done, "total": len(uris), "working": working})

        try:
            with CONCURRENT_TESTS:
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                self.close_connection = True
                self.end_headers()
                started = True
                emit({"type": "start", "total": len(uris), "skipped": skipped})
                tester.test_many(
                    uris, url=url, timeout=payload.get("timeout", DEFAULT_TIMEOUT),
                    want_exit_ip=bool(payload.get("exit_ip", True)),
                    workers=workers, cancelled=self._disconnected, on_result=on_result,
                )
                emit({"type": "done", "ok": True, "total": len(uris),
                      "working": working, "skipped": skipped})
        except (BrokenPipeError, ConnectionResetError, CancelledError):
            return
        except Exception as exc:
            self.log_message("stream error: %r", exc)
            message = str(exc) if isinstance(exc, (tester.TestError, ConfigError)) else "internal server error"
            if started:
                try:
                    emit({"type": "error", "message": message})
                except OSError:
                    pass
            else:
                self._json(500, {"ok": False, "message": message})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    verbose = False


def main():
    parser = argparse.ArgumentParser(description="v2ray-config-tester: test proxy configs through a local web UI.")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="bind port (default: 8000)")
    parser.add_argument("-v", "--verbose", action="store_true", help="log every request")
    args = parser.parse_args()

    if not tester.xray_available():
        print("warning: xray is not installed, run ./setup.sh", flush=True)

    Server.verbose = args.verbose
    httpd = Server((args.host, args.port), Handler)
    shown = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    print(f"v2ray-config-tester ready on http://{shown}:{args.port}  (ctrl-c to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping", flush=True)
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    main()
