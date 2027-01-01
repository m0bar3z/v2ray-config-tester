# v2ray-config-tester

Test whether your proxy configs actually connect. Paste a share link or a whole
subscription into a local web interface and get real connection results, latency,
and an optional exit IP, powered by Xray-core.

![v2ray-config-tester showing completed local demo tests](docs/screenshot.png)

*The screenshot uses generated local fixtures, with working, closed-port, and
invalid configs. It contains no personal subscriptions or public proxy servers.*

## Features

- Supports VLESS, VMess, Trojan, Shadowsocks, and SOCKS share links.
- Accepts one config, multiple links, or a base64 subscription.
- Tests four configs at a time and displays each result as soon as it finishes.
- Shows a tested/total counter, progress, and working configs sorted by latency.
- Copies working links or exports completed results as TSV while a batch runs.
- The dashboard is a React, Vite, and TypeScript app; the backend uses Python's
  standard library only. `./setup.sh` builds the dashboard, so no pip install or
  Node.js is needed at runtime.

## Supported systems and requirements

The installer supports **Linux** on x86_64, ARM64, and ARMv7. Development and
integration tests have been verified on Linux x86_64. Windows users can run the
Linux tools inside WSL2; native Windows and macOS installation are not supported.

Install these tools using your operating system's package manager:

- **Python 3.10 or newer**
- **Node.js 20 or newer** with **npm** (to build the React dashboard)
- **Bash**
- **curl**
- **unzip** (for the Xray download)
- **Git** (to clone the repository)

Internet access is required to download Xray and test external websites. Once
Xray is installed, the automated tests use local servers and work offline.

## Quick start

After cloning the repository, run these commands from its root:

```bash
./setup.sh
python3 server.py
```

Open **http://127.0.0.1:8000** in your browser. Paste your configs, choose a target
URL, and click **test config**. Keep the terminal open; press Ctrl+C to stop.

`setup.sh` downloads a pinned Xray release into `bin/` (skipping the download if
an executable is already installed there) and builds the dashboard in
`frontend/` into `frontend/dist/`. The binary, downloaded assets, `node_modules`,
and build output are excluded from Git. To select a different upstream version
for a fresh install:

```bash
XRAY_VERSION=v26.3.27 ./setup.sh
```

This setting does not replace an existing installation.

### Root npm commands

After `./setup.sh`, install the development tools once with `npm ci` in the
repository root. Stop any existing backend on port 8000 before starting development.

```bash
npm run dev
```

Open the URL Vite prints (usually **http://localhost:5173**). Vite reloads
frontend changes and proxies `/api` to the Python server on port 8000.
Press Ctrl+C to stop both services.

| Command | Action |
| --- | --- |
| `npm run build` | Type-check and build the dashboard into `frontend/dist/` |
| `npm start` | Serve the built dashboard and API in the background on port 8000 |
| `npm stop` | Stop the background server |
| `npm test` | Run the Python test suite |

### Run in the background

```bash
./manage.sh start
./manage.sh status
./manage.sh logs -f
./manage.sh restart
./manage.sh stop
```

The manager stores local process state and logs in the ignored `run/` directory.
It manages servers it started itself. Stop a foreground `python3 server.py`
process with Ctrl+C before switching to the manager.

To select another port or test from the terminal:

```bash
python3 server.py --port 8080
./manage.sh test '<share-link>' 'https://www.google.com/generate_204'
```

Use the port shown in the server's startup message. `--host` changes the bind
address, and `-v` enables request logging.

## How testing works

1. The browser sends your config to the local Python server.
2. Python parses the share link and validates the generated Xray configuration.
3. A temporary Xray process exposes a local SOCKS5 port for that config.
4. curl requests your chosen website **through that proxy**, measuring the
   response time. It can also request the proxy's exit IP.
5. The result is sent back to the browser, and the temporary Xray process and
   files are cleaned up.

A successful result means the proxy reached that target at that moment. It does
not measure sustained download speed or long-term stability. A failed result
can also mean the selected website is blocked or the timeout was too short.

## Bulk testing

Paste links on separate lines, separated by whitespace, or as a base64
subscription. There is **no fixed config count limit**. Requests are limited to
**320 KiB**, and browser bulk runs have a **10-minute timeout**.

The list updates as each probe finishes, including failures. Working configs
appear first, fastest at the top. The counter includes all completed tests.
Already received results remain available if a run is interrupted.

- **copy working** copies passing links as soon as the first one is available.
- **export** copies all completed results as TSV for a spreadsheet.
- Exact duplicate links are tested once. Pasted duplicate links are removed;
  links with different names are treated as different links.
- Non-link lines are counted as skipped. Invalid links get a failure result.
- The ordinary JSON API returns results in input order; the UI sorts its list.

## Supported inputs

| Scheme | Supported forms |
| --- | --- |
| `vless://` | Reality, TLS; TCP, WebSocket, gRPC, HTTP, XHTTP |
| `vmess://` | Base64 JSON in v2rayN format |
| `trojan://` | Trojan share links |
| `ss://` | Legacy and SIP002 Shadowsocks links |
| `socks://`, `socks5://` | SOCKS proxy links |

Reality links need the server's public key (`pbk`), server name (`sni`), and short
ID (`sid`). Actual protocol and transport support also depends on the installed
Xray version.

## Tests

Install the prerequisites and Xray first, then run the complete suite from the
repository root:

```bash
./setup.sh
python3 -m unittest discover -p '*test.py' -v
```

Each test script can also run independently:

```bash
python3 selftest.py     # real local proxy: working, closed port, invalid config
python3 conctest.py     # 12 real probes with four parallel workers
python3 bulktest.py     # API, ordering, duplicates, subscriptions, 1,500-link inputs
python3 streamtest.py   # successful results arrive before slow earlier configs
```

No app server needs to be running. Fixtures automatically create and clean up
their own HTTP targets, Xray servers, API servers, temporary directories, and
dynamically assigned ports. Tests do not use Google, public proxies, or exit-IP
services. The bulk tests use real local proxies for connectivity checks and
mock probes for large-input parsing checks. The streaming tests use controlled
probes over real local HTTP connections.

## Local use and privacy

Keep the server bound to **127.0.0.1**, its default. It has no authentication;
anyone who can reach it can ask your machine to initiate proxy tests.

Configs are processed by the local Python server. Probe traffic goes to your
chosen target through the tested proxy. Enabling **show exit ip** also contacts
the configured IP lookup services through that proxy. Keep personal configs,
logs, and exported results out of public issues and screenshots.

## Troubleshooting

- **The page says offline:** start the server and open the HTTP URL it prints.
  Opening `index.html` directly as a file does not work.
- **Xray is missing:** run `./setup.sh`. Setup also requires curl and unzip.
- **The port is in use:** stop the existing server or choose `--port 8080`.
- **A batch is too large:** split it into smaller requests below 320 KiB.
- **A run times out:** completed results stay visible. Copy them and test the
  remaining links in a smaller batch.
- **A config fails:** inspect its message and try a different target or timeout.
  Run `python3 selftest.py` to verify the local testing pipeline itself.

Check server health directly:

```bash
curl --noproxy '*' http://127.0.0.1:8000/api/health
```

## License and acknowledgments

v2ray-config-tester's code is available under the [MIT license](LICENSE).

Proxy execution is provided by [Xray-core](https://github.com/XTLS/Xray-core),
developed by the XTLS project and licensed under MPL-2.0. See
[third-party notices](THIRD_PARTY_NOTICES.md) for attribution and download details.
