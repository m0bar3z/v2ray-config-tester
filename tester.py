"""Boot a throwaway Xray instance for one config and probe a URL through it."""

import json
import os
import re
import signal
import socket
import subprocess
import tempfile
import time
from concurrent.futures import CancelledError, FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field, asdict, replace
from urllib.parse import urlsplit

from v2ray_uri import ConfigError, parse_uri

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
XRAY_BIN = os.path.join(BASE_DIR, "bin", "xray")
ASSET_DIR = os.path.join(BASE_DIR, "bin")

MAX_URL_LENGTH = 2048
MIN_TIMEOUT, MAX_TIMEOUT = 1.0, 60.0
DEFAULT_TIMEOUT = 5.0
MAX_WORKERS = 8
STARTUP_GRACE = 3.0
EXIT_IP_ENDPOINTS = (
    "https://api.ipify.org?format=json",
    "https://ifconfig.co/json",
)
BLOCKED_SCHEMES = ("file", "ftp", "gopher", "data", "javascript", "ws", "wss")


class TestError(Exception):
    """Raised when a probe cannot be carried out at all."""


@dataclass
class TestResult:
    ok: bool
    stage: str
    message: str
    url: str = ""
    scheme: str = ""
    address: str = ""
    port: int | None = None
    remark: str = ""
    http_code: int | None = None
    time_total: float | None = None
    time_connect: float | None = None
    time_tls: float | None = None
    time_appconnect: float | None = None
    size_download: int | None = None
    speed_download: float | None = None
    exit_ip: str = ""
    exit_country: str = ""
    log: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def xray_available():
    return os.path.isfile(XRAY_BIN) and os.access(XRAY_BIN, os.X_OK)


def normalize_url(raw):
    """Validate the probe target and return an absolute http(s) URL."""
    if not raw or not raw.strip():
        return "https://www.google.com/generate_204"
    url = raw.strip()
    if len(url) > MAX_URL_LENGTH:
        raise TestError(f"url is too long (max {MAX_URL_LENGTH} characters)")
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme in BLOCKED_SCHEMES or scheme not in ("http", "https"):
        raise TestError(f"only http and https urls are supported, got {scheme or 'none'!r}")
    if not parts.hostname:
        raise TestError("url is missing a hostname")
    return url


def _free_port():
    """Grab an ephemeral port by binding and releasing it."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def build_xray_config(outbound, port):
    """Wrap an outbound in a minimal, self-contained Xray config."""
    return {
        # "info" is the lowest level that records *why* an outbound failed.
        # At "warning" xray logs nothing for a refused dial, leaving curl's
        # misleading OpenSSL error as the only (wrong) explanation.
        "log": {"loglevel": "info"},
        "inbounds": [
            {
                "tag": "socks-in",
                "listen": "127.0.0.1",
                "port": port,
                "protocol": "socks",
                "settings": {"auth": "noauth", "udp": False},
                "sniffing": {
                    "enabled": True,
                    "destOverride": ["http", "tls", "quic"],
                    "routeOnly": True,
                },
            }
        ],
        # No routing rules: with no rules Xray sends everything to the first
        # outbound, which is the proxy under test. Adding a catch-all rule here
        # would silently send probe traffic direct and make dead configs "pass".
        "outbounds": [outbound, {"tag": "block", "protocol": "blackhole", "settings": {}}],
    }


def _curl_env():
    """A clean env so curl never inherits a system proxy.

    Proxy variables are removed entirely rather than neutralised with no_proxy
    wildcards: `--noproxy '*'` also defeats an explicit --socks5, which would
    make every probe silently bypass the tunnel and report dead configs as
    working. An empty no_proxy keeps the explicit --socks5 authoritative.
    """
    env = dict(os.environ)
    for key in (
        "http_proxy", "https_proxy", "ftp_proxy", "all_proxy",
        "HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "ALL_PROXY",
    ):
        env.pop(key, None)
    env["no_proxy"] = ""
    env["NO_PROXY"] = ""
    return env


def _check_cancel(cancelled):
    if cancelled and cancelled():
        raise CancelledError()


def _capture(args, timeout, env, cancelled):
    """Poll during subprocess I/O so disconnects also stop in-flight probes."""
    _check_cancel(cancelled)
    deadline = time.monotonic() + timeout
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, env=env) as proc:
        try:
            while True:
                _check_cancel(cancelled)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(args, timeout)
                try:
                    out, err = proc.communicate(timeout=min(remaining, 0.1))
                    return subprocess.CompletedProcess(args, proc.returncode, out, err)
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if proc.poll() is None:
                proc.kill()


def _run_curl(args, timeout, cancelled=None):
    try:
        proc = _capture(["curl", "-sS", "--noproxy", "", *args],
                        timeout, _curl_env(), cancelled)
    except subprocess.TimeoutExpired:
        return None, "timed out"
    except FileNotFoundError:
        raise TestError("curl is not installed on this system")
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        return None, detail[-1] if detail else f"curl exited with code {proc.returncode}"
    return proc, None


def _read_log(path, proc):
    """Collect xray's log lines, preferring them over a bare exit code."""
    lines = []
    if os.path.exists(path):
        try:
            with open(path, "r", errors="replace") as handle:
                lines = [line.rstrip() for line in handle if line.strip()]
        except OSError:
            pass
    if not lines and proc.poll() is not None:
        lines = [f"xray exited with code {proc.returncode}"]
    return lines[-12:]


def _wait_for_port(port, proc, log_path, deadline, cancelled=None):
    while time.time() < deadline:
        _check_cancel(cancelled)
        if proc.poll() is not None:
            raise TestError("xray rejected the config", _read_log(log_path, proc))
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return
        except OSError:
            time.sleep(0.1)
    proc.terminate()
    raise TestError("xray did not open its local port in time", _read_log(log_path, proc))


def _shorten(line):
    """Trim xray's nested 'a > b > c' error chain down to its root cause."""
    if "> " in line:
        line = line.rsplit("> ", 1)[-1].strip()
    if ": " in line and line.lower().startswith(("infra", "main", "app", "transport")):
        line = line.split(": ", 1)[-1]
    return line


def _check_config(outbound, cancelled=None):
    """Ask xray to validate the outbound before spending time on a probe."""
    config = build_xray_config(outbound, 1)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
        json.dump(config, handle)
        path = handle.name
    try:
        proc = _capture(
            [XRAY_BIN, "run", "-test", "-c", path],
            timeout=15, cancelled=cancelled,
            env={**_curl_env(), "XRAY_LOCATION_ASSET": ASSET_DIR},
        )
        if proc.returncode != 0:
            lines = [
                line.strip() for line in (proc.stdout or "").splitlines()
                if line.strip()
            ]
            # xray prints a version banner and an [Info] line before failing;
            # the line starting with "Failed to start" holds the real cause.
            failures = [line for line in lines if line.lower().startswith("failed to start")]
            errors = failures or [
                line for line in lines
                if "[Error]" in line or "error:" in line.lower()
            ]
            if not errors:
                errors = [
                    line for line in lines
                    if not line.startswith("Xray ")
                    and "A unified platform" not in line
                    and "[Info]" not in line
                ]
            if not errors:
                errors = lines
            message = _shorten(errors[0])
            raise TestError(message, [_shorten(line) for line in errors[-6:]])
    except subprocess.TimeoutExpired:
        raise TestError("xray took too long to validate the config")
    finally:
        os.unlink(path)


def _fetch_exit_ip(port, timeout, cancelled):
    """Best-effort lookup of the address traffic actually exits from."""
    for endpoint in EXIT_IP_ENDPOINTS:
        proc, _ = _run_curl(
            ["--socks5", f"127.0.0.1:{port}", "--max-time", str(min(timeout, 8)),
             "--connect-timeout", "4", endpoint],
            timeout=min(timeout, 8) + 3, cancelled=cancelled,
        )
        if proc is None:
            continue
        try:
            data = json.loads(proc.stdout)
        except (json.JSONDecodeError, TypeError):
            continue
        ip = data.get("ip") or data.get("origin") or ""
        if ip:
            return ip.split(",")[0].strip(), str(data.get("country") or data.get("country_iso") or "")
    return "", ""


def test_config(uri, url=None, timeout=DEFAULT_TIMEOUT, want_exit_ip=False, precheck=True, cancelled=None):
    """Parse a share URI, run it through Xray, and fetch `url` over it.

    Returns a TestResult. Never raises for a merely failing config; TestError is
    reserved for problems that stop the probe from running (bad input, no core).
    """
    _check_cancel(cancelled)
    url = normalize_url(url)
    timeout = max(MIN_TIMEOUT, min(float(timeout or DEFAULT_TIMEOUT), MAX_TIMEOUT))

    if not xray_available():
        raise TestError("xray binary is missing; run ./setup.sh to install it")

    try:
        outbound = parse_uri(uri)
    except ConfigError as exc:
        return TestResult(ok=False, stage="parse", message=str(exc), url=url)

    vnext = (outbound.get("settings", {}).get("vnext") or outbound.get("settings", {}).get("servers") or [{}])[0]
    result = TestResult(
        ok=False,
        stage="start",
        message="",
        url=url,
        scheme=outbound.get("_uri_scheme", ""),
        address=vnext.get("address", ""),
        port=vnext.get("port"),
        remark=outbound.get("_remark", ""),
    )

    if precheck:
        try:
            _check_config(outbound, cancelled)
        except TestError as exc:
            result.stage = "config"
            result.message = exc.args[0] if exc.args else str(exc)
            result.log = list(exc.args[1]) if len(exc.args) > 1 else []
            return result

    env = {**_curl_env(), "XRAY_LOCATION_ASSET": ASSET_DIR}
    proc = None
    config_path = log_path = None
    port = 0
    last_error = None

    # _free_port() releases the port before xray binds it, so parallel workers
    # can lose the race and get "address already in use". Retry on a fresh port
    # rather than reporting a working config as broken.
    for _attempt in range(3):
        port = _free_port()
        config_path, log_path = _write_config(outbound, port)
        try:
            proc = _spawn_xray(config_path, log_path, env)
        except OSError as exc:
            _unlink(config_path, log_path)
            raise TestError(f"could not start xray: {exc}") from exc
        try:
            _wait_for_port(port, proc, log_path, time.time() + STARTUP_GRACE, cancelled)
        except CancelledError:
            _terminate(proc, log_path)
            _unlink(config_path, log_path)
            raise
        except TestError as exc:
            log = list(exc.args[1]) if len(exc.args) > 1 else _read_log(log_path, proc)
            _terminate(proc, log_path)
            _unlink(config_path, log_path)
            last_error = exc
            if any("address already in use" in line.lower() for line in log):
                continue
            result.stage = "connect"
            result.message = exc.args[0] if exc.args else str(exc)
            result.log = log
            return result
        break
    else:
        result.stage = "connect"
        result.message = "could not reserve a local port for xray"
        result.log = list(last_error.args[1]) if last_error and len(last_error.args) > 1 else []
        return result

    try:
        result.stage = "request"
        proc_result, error = _run_curl(
            ["--socks5", f"127.0.0.1:{port}",
             "-o", os.devnull,
             "--max-time", str(timeout),
             "--connect-timeout", str(timeout),
             "-w", "%{http_code} %{time_total} %{time_connect} %{time_appconnect} %{size_download} %{speed_download}",
             url],
            timeout=timeout + 5, cancelled=cancelled,
        )
        if error or proc_result is None:
            result.stage = "request"
            result.log = _read_log(log_path, proc)
            result.message = _diagnose(result.log, _explain(error or "no response"))
            return result

        fields = (proc_result.stdout or "").strip().split()
        if len(fields) != 6:
            result.message = "could not parse the response"
            return result

        code = int(fields[0] or 0)
        result.http_code = code
        result.time_total = round(float(fields[1]), 3)
        result.time_connect = round(float(fields[2]), 3)
        result.time_appconnect = round(float(fields[3]), 3)
        result.time_tls = round(float(fields[3]), 3) if code else None
        result.size_download = int(float(fields[4] or 0))
        result.speed_download = round(float(fields[5]) / 1024, 1)

        if 200 <= code < 400:
            result.ok = True
            result.stage = "done"
            result.message = f"reachable in {result.time_total:.2f}s (HTTP {code})"
            if want_exit_ip:
                result.exit_ip, result.exit_country = _fetch_exit_ip(port, timeout, cancelled)
        else:
            result.stage = "request"
            result.log = _read_log(log_path, proc)
            result.message = _diagnose(result.log, f"server replied with HTTP {code}")
        return result
    finally:
        _terminate(proc, log_path)
        _unlink(config_path, log_path)


def test_many(uris, url=None, timeout=DEFAULT_TIMEOUT, want_exit_ip=False, workers=4,
              progress=None, on_result=None, cancelled=None):
    """Test many share URIs, a few at a time, preserving input order.

    Exact duplicate URIs are only probed once and the result is reused, which
    matters because subscription files usually repeat the same server under
    several names. `progress` is called as (done, total) after each result.
    `on_result(index, result)` runs as each probe completes, including duplicates,
    without waiting for earlier inputs. The returned list stays in input order.
    """
    results = [None] * len(uris)
    seen = {}
    for index, uri in enumerate(uris):
        key = uri.strip()
        seen.setdefault(key, []).append(index)

    done = 0

    def run(key):
        try:
            result = test_config(key, url, timeout=timeout, want_exit_ip=want_exit_ip,
                               cancelled=cancelled)
        except TestError as exc:
            result = TestResult(
                ok=False,
                stage="setup",
                message=str(exc),
                url=url or "",
            )
        return result

    # Keep only one wave of work outstanding so cancellation never drains
    # a large queue of stale probes.
    limit = max(1, min(workers, MAX_WORKERS))
    remaining = iter(seen.items())
    pending = {}
    with ThreadPoolExecutor(max_workers=limit) as pool:
        while True:
            _check_cancel(cancelled)
            while len(pending) < limit:
                item = next(remaining, None)
                if item is None:
                    break
                key, indexes = item
                pending[pool.submit(run, key)] = indexes
            if not pending:
                break
            finished, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in finished:
                result = future.result()
                for index in pending.pop(future):
                    results[index] = replace(result)
                    done += 1
                    if on_result:
                        on_result(index, results[index])
                    if progress:
                        progress(done, len(uris))
    return results


def _write_config(outbound, port):
    """Write a throwaway config next to its own log file."""
    path = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False).name
    with open(path, "w") as handle:
        json.dump(build_xray_config(outbound, port), handle)
    return path, path + ".log"


def _spawn_xray(config_path, log_path, env):
    with open(log_path, "w") as log_handle:
        return subprocess.Popen(
            [XRAY_BIN, "run", "-c", config_path],
            stdout=log_handle, stderr=subprocess.STDOUT,
            env=env, start_new_session=True,
        )


def _unlink(*paths):
    for path in paths:
        if not path:
            continue
        try:
            os.unlink(path)
        except OSError:
            pass


def _terminate(proc, log_path):
    """Stop xray and its children, escalating if it ignores SIGTERM."""
    if proc.poll() is not None:
        return
    for sig, wait in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 1.0)):
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except OSError:
                return
        try:
            proc.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


def _diagnose(log_lines, fallback):
    """Prefer xray's own failure reason over curl's misleading TLS complaint.

    When a remote is dead, curl reports an OpenSSL error because the tunnel
    dies mid-handshake, which looks like a key problem. Xray logs the real
    cause, so pull the bracketed dial failure out of it when present.
    """
    causes = []
    for line in log_lines or []:
        for match in re.findall(r"\[([^\[\]]*(?:dial tcp|refused|timeout|unreachable|no such host|reset)[^\[\]]*)\]", line):
            causes.append(match.strip())
    if causes:
        text = causes[-1].lower()
        if "connection refused" in text:
            return "connection refused by the proxy server - wrong address or port"
        if "no such host" in text or "lookup" in text:
            return "the proxy server's hostname could not be resolved"
        if "unreachable" in text or "no route" in text:
            return "no network route to the proxy server"
        if "timeout" in text or "deadline" in text:
            return "the proxy server did not answer in time"
        if "reset" in text:
            return "connection reset by the proxy server - wrong id or sni"
        if "certificate" in text or "tls handshake" in text:
            return "TLS handshake failed - the key, sni or short id may be wrong"
        return causes[-1]
    return fallback


def _explain(error):
    """Turn raw curl/socket noise into something a person can act on."""
    text = error.lower()
    if "connection to proxy closed" in text or "socks" in text and "refused" in text:
        return "proxy server closed the connection - check address, port and credentials"
    if "timed out" in text or "timeout" in text:
        return "timed out with no response - config is likely dead or blocked"
    if "connection refused" in text:
        return "connection refused by the proxy server - wrong address or port"
    if "could not resolve" in text or "name or service not known" in text:
        return "the proxy server's hostname could not be resolved"
    if "no route to host" in text or "network is unreachable" in text:
        return "no network route to the proxy server"
    if "connection reset" in text:
        return "connection reset by the proxy server - wrong id or sni"
    if "ssl" in text or "tls" in text or "certificate" in text:
        return "TLS handshake failed - the key, sni or short id may be wrong"
    match = re.search(r"^\d+:\s*(.+)$", error)
    return match.group(1) if match else error
