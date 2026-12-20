#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 5 ]; then
  echo "Usage: $0 <version> <arch: amd64|arm64> <easyfleet_bin> <workbench_bin> <out_dir>" >&2
  exit 1
fi

VERSION="$1"
ARCH="$2"
EASYFLEET_BIN="$3"
WORKBENCH_BIN="$4"
OUT_DIR="$5"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

PKG="${WORK}/easyfleet_${VERSION}_${ARCH}"
mkdir -p \
  "${PKG}/DEBIAN" \
  "${PKG}/usr/local/bin" \
  "${PKG}/usr/share/easyfleet/deploy" \
  "${PKG}/etc/easyfleet" \
  "${PKG}/lib/systemd/system"

install -m 0755 "$EASYFLEET_BIN" "${PKG}/usr/local/bin/easyfleet"
install -m 0755 "$WORKBENCH_BIN" "${PKG}/usr/local/bin/easyfleet-workbench"
install -m 0644 deploy/bridge.js "${PKG}/usr/share/easyfleet/deploy/bridge.js"

cat > "${PKG}/etc/easyfleet/workbench.env.example" <<'EOF'
# Copy to /etc/easyfleet/workbench.env (or ~/.config/easyfleet/workbench.env)
# UI_ORIGIN=https://easyfleet.example.com
# API_ORIGIN=https://multica.example.com
# MULTICA_ORIGIN=http://127.0.0.1:17880
# FLEET_SOCKET=/run/fleet/dispatch.sock
EOF

cat > "${PKG}/lib/systemd/system/easyfleet-workbench.service" <<'EOF'
[Unit]
Description=EasyFleet multi-device workbench gateway
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/usr/share/easyfleet
EnvironmentFile=-/etc/easyfleet/workbench.env
ExecStart=/usr/local/bin/easyfleet-workbench -socket ${FLEET_SOCKET:-/run/fleet/dispatch.sock} -multica ${MULTICA_ORIGIN:-http://127.0.0.1:17880} -ui-origin ${UI_ORIGIN} -api-origin ${API_ORIGIN}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

cat > "${PKG}/DEBIAN/control" <<EOF
Package: easyfleet
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Maintainer: EasyFleet <noreply@github.com>
Description: EasyFleet multi-device AI workbench and telemetry dashboard
 Includes the standalone easyfleet binary (with --local / --demo zero-dependency
 mode) and the easyfleet-workbench private gateway for multi-device setups.
EOF

cat > "${PKG}/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v systemctl >/dev/null 2>&1; then
  systemctl daemon-reload >/dev/null 2>&1 || true
fi
echo "EasyFleet installed."
echo "  Quick local try: easyfleet --local"
echo "  Full setup docs: https://github.com/nightgopher/easyfleet/blob/main/docs/deployment.md"
EOF
chmod 0755 "${PKG}/DEBIAN/postinst"

mkdir -p "$OUT_DIR"
dpkg-deb --build --root-owner-group "$PKG" "${OUT_DIR}/easyfleet_${VERSION}_${ARCH}.deb"
