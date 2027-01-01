#!/usr/bin/env bash
# Download the Xray core into ./bin and build the React dashboard.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="$DIR/bin"
VERSION="${XRAY_VERSION:-v26.3.27}"

install_xray() {
  if [ -x "$BIN/xray" ]; then
    echo "xray already installed: $("$BIN/xray" version | head -1)"
    return 0
  fi

  if [ "$(uname -s)" != "Linux" ]; then
    echo "error: setup.sh supports Linux only; on Windows use a Linux distribution in WSL2" >&2
    exit 1
  fi

  command -v curl >/dev/null || { echo "error: curl is required" >&2; exit 1; }
  command -v unzip >/dev/null || { echo "error: unzip is required" >&2; exit 1; }

  case "$(uname -m)" in
    x86_64|amd64) ARCH=64 ;;
    aarch64|arm64) ARCH=arm64-v8a ;;
    armv7l) ARCH=arm32-v7a ;;
    *) echo "error: unsupported architecture $(uname -m)" >&2; exit 1 ;;
  esac

  local zip="Xray-linux-${ARCH}.zip"
  local url="https://github.com/XTLS/Xray-core/releases/download/${VERSION}/${zip}"
  TMP="$(mktemp -d)"

  echo "downloading $url"
  curl -fsSL -o "$TMP/xray.zip" "$url"
  mkdir -p "$BIN"
  unzip -oq "$TMP/xray.zip" -d "$BIN"
  chmod +x "$BIN/xray"
  echo "installed: $("$BIN/xray" version | head -1)"
  rm -rf "$TMP"
  TMP=""
}

TMP=""
trap '[ -n "$TMP" ] && rm -rf "$TMP"' EXIT

build_frontend() {
  command -v npm >/dev/null || {
    echo "error: npm is required to build the dashboard (install Node.js 20+)" >&2
    exit 1
  }
  local frontend="$DIR/frontend"
  if [ ! -d "$frontend/node_modules" ]; then
    (cd "$frontend" && npm ci)
  fi
  (cd "$frontend" && npm run build)
}

install_xray
build_frontend
