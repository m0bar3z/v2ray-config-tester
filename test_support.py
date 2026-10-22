"""Local-only fixtures shared by the integration tests; no third-party packages."""

from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import uuid

import server
import tester


class TargetHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


def start_http(stack, httpd):
    """Start a bound server and register cleanup, including its worker thread."""
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    stack.callback(thread.join)
    stack.callback(httpd.server_close)
    stack.callback(httpd.shutdown)
    return f"http://127.0.0.1:{httpd.server_port}"


def stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def start_xray(stack, directory, client_id):
    """Pick a dynamic port, retry bind races, and wait for actual readiness."""
    env = {**tester._curl_env(), "XRAY_LOCATION_ASSET": tester.ASSET_DIR}
    last_log = ""
    for attempt in range(3):
        port = tester._free_port()
        config = {
            "log": {"loglevel": "warning"},
            "inbounds": [{
                "listen": "127.0.0.1", "port": port, "protocol": "vless",
                "settings": {"clients": [{"id": client_id}], "decryption": "none"},
                "streamSettings": {"network": "tcp", "security": "none"},
            }],
            "outbounds": [{"protocol": "freedom", "tag": "direct"}],
        }
        config_path = Path(directory, f"xray-{attempt}.json")
        log_path = Path(directory, f"xray-{attempt}.log")
        config_path.write_text(json.dumps(config), encoding="utf-8")
        with log_path.open("wb") as log:
            process = subprocess.Popen(
                [tester.XRAY_BIN, "run", "-c", str(config_path)],
                stdout=log, stderr=subprocess.STDOUT, env=env,
            )
        stack.callback(stop_process, process)
        deadline = time.monotonic() + 5
        while process.poll() is None and time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                    # Catch a competing listener when Xray loses a bind race.
                    time.sleep(0.05)
                    if process.poll() is None:
                        return port
                    break
            except OSError:
                time.sleep(0.02)
        stop_process(process)
        last_log = log_path.read_text(encoding="utf-8", errors="replace")
        if "address already in use" not in last_log.lower():
            raise RuntimeError(f"local Xray fixture failed to start: {last_log}")
    raise RuntimeError(f"could not bind the local Xray fixture after 3 attempts: {last_log}")


@dataclass
class LocalEnvironment:
    target: str
    good: str
    dead: str
    bad_reality: str
    api_url: str | None = None

    def post(self, payload):
        if not self.api_url:
            raise RuntimeError("start the fixture with with_api=True to use post()")
        port = int(self.api_url.rsplit(":", 1)[1])
        with closing(HTTPConnection("127.0.0.1", port, timeout=300)) as connection:
            connection.request("POST", "/api/bulk", json.dumps(payload),
                               {"Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())


@contextmanager
def local_environment(with_api=False):
    """Own all servers, reserved ports, subprocesses and temporary files."""
    if not tester.xray_available():
        raise RuntimeError("Xray is missing. Run ./setup.sh before the integration tests.")
    if not shutil.which("curl"):
        raise RuntimeError("curl is required for the integration tests.")
    with ExitStack() as stack:
        directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="v2ray-config-tester-test-"))
        target = start_http(stack, ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)) + "/"
        # Binding without listening reserves a port that reliably refuses TCP.
        dead_socket = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        dead_socket.bind(("127.0.0.1", 0))
        dead_port = dead_socket.getsockname()[1]
        client_id = str(uuid.uuid4())
        port = start_xray(stack, directory, client_id)
        base = f"vless://{client_id}@127.0.0.1"
        api_url = start_http(stack, server.Server(("127.0.0.1", 0), server.Handler)) if with_api else None
        yield LocalEnvironment(
            target=target,
            good=f"{base}:{port}?type=tcp&security=none#local-working",
            dead=f"{base}:{dead_port}?type=tcp&security=none#local-closed-port",
            bad_reality=(f"{base}:{port}?type=tcp&security=reality&pbk=BADKEY"
                         "&sni=localhost&sid=00#local-invalid-reality"),
            api_url=api_url,
        )


class LocalProxyTestCase(unittest.TestCase):
    with_api = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        cls.env = stack.enter_context(local_environment(with_api=cls.with_api))
