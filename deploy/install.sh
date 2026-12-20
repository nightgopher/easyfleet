#!/usr/bin/env bash
set -euo pipefail

REPO="${EASYFLEET_REPO:-nightgopher/easyfleet}"
MIRROR_BASE="${EASYFLEET_BASE_URL:-https://dl.hwj123hwj.asia/dl/easyfleet}"
INSTALL_DIR="${EASYFLEET_INSTALL_DIR:-$HOME/.local/bin}"
VERSION="${EASYFLEET_VERSION:-}"

need_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "Error: required command '$1' not found." >&2
    exit 1
  fi
}

need_cmd curl
need_cmd tar

OS="$(uname -s | tr '[:upper:]' '[:lower:]')"
case "$OS" in
  linux|darwin) ;;
  *) echo "Error: unsupported OS '$OS' (supported: linux, darwin)." >&2; exit 1 ;;
esac

ARCH="$(uname -m)"
case "$ARCH" in
  x86_64|amd64) ARCH="amd64" ;;
  arm64|aarch64) ARCH="arm64" ;;
  *) echo "Error: unsupported architecture '$ARCH' (supported: amd64, arm64)." >&2; exit 1 ;;
esac

if [ -z "$VERSION" ]; then
  VERSION="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest" 2>/dev/null \
    | sed -n 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1 || true)"
fi
if [ -z "$VERSION" ]; then
  echo "Error: could not determine latest EasyFleet release. Set EASYFLEET_VERSION=vX.Y.Z and retry." >&2
  exit 1
fi

CLEAN_VER="${VERSION#v}"
ARCHIVE="easyfleet_${CLEAN_VER}_${OS}_${ARCH}.tar.gz"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

download_with_fallback() {
  local name="$1"
  local dest="$2"
  if curl -fsSL "${MIRROR_BASE}/${VERSION}/${name}" -o "$dest" 2>/dev/null; then
    return 0
  fi
  if curl -fsSL "${MIRROR_BASE}/${name}" -o "$dest" 2>/dev/null; then
    return 0
  fi
  curl -fsSL "https://github.com/${REPO}/releases/download/${VERSION}/${name}" -o "$dest"
}

echo "Downloading EasyFleet ${VERSION} (${OS}/${ARCH})..."
download_with_fallback "$ARCHIVE" "${TMP}/${ARCHIVE}"

if download_with_fallback "SHA256SUMS.txt" "${TMP}/SHA256SUMS.txt" 2>/dev/null; then
  EXPECTED="$(grep " ${ARCHIVE}$" "${TMP}/SHA256SUMS.txt" | awk '{print $1}' | head -n 1 || true)"
  if [ -n "$EXPECTED" ]; then
    if command -v sha256sum >/dev/null 2>&1; then
      ACTUAL="$(sha256sum "${TMP}/${ARCHIVE}" | awk '{print $1}')"
    else
      ACTUAL="$(shasum -a 256 "${TMP}/${ARCHIVE}" | awk '{print $1}')"
    fi
    if [ "$EXPECTED" != "$ACTUAL" ]; then
      echo "Error: SHA-256 mismatch for ${ARCHIVE} (expected ${EXPECTED}, got ${ACTUAL})." >&2
      exit 1
    fi
    echo "SHA-256 verified."
  fi
fi

tar -xzf "${TMP}/${ARCHIVE}" -C "$TMP"
EXTRACTED="${TMP}/easyfleet_${CLEAN_VER}_${OS}_${ARCH}"

mkdir -p "$INSTALL_DIR"
install -m 0755 "${EXTRACTED}/easyfleet" "${INSTALL_DIR}/easyfleet"
if [ -f "${EXTRACTED}/easyfleet-workbench" ]; then
  install -m 0755 "${EXTRACTED}/easyfleet-workbench" "${INSTALL_DIR}/easyfleet-workbench"
fi

echo ""
echo "EasyFleet ${VERSION} installed to ${INSTALL_DIR}/easyfleet"
case ":${PATH}:" in
  *":${INSTALL_DIR}:"*) ;;
  *)
    echo "Note: add ${INSTALL_DIR} to your PATH:"
    echo "  export PATH=\"${INSTALL_DIR}:\$PATH\""
    ;;
esac
echo ""
echo "Try it now (10-second zero-dependency local mode):"
echo "  easyfleet --local"
echo "Then open http://127.0.0.1:8080 in your browser."
