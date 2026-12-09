#!/usr/bin/env bash
# install-user-service.sh — run the portrender web UI as a systemd *user* service
# (survives logout when `sudo loginctl enable-linger $USER` has been run on quasimodo).
#   scripts/install-user-service.sh                  # loopback only (the safe default)
#   scripts/install-user-service.sh --iface enp2s0   # expose on ONE named interface
#   scripts/install-user-service.sh --remove
#
# The default is loopback on purpose. This UI has no authentication, so
# --host 0.0.0.0 publishes it on every network the host is attached to --
# and quasimodo is attached to two (the fleet LAN and household wifi).
# Use --iface to expose it on exactly one; the address is resolved at every
# start, so no lease is ever baked into the unit.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOST="127.0.0.1"; IFACE=""; PORT="3070"; REMOVE=0
while [ $# -gt 0 ]; do case "$1" in
  --host) HOST="$2"; shift 2 ;; --iface) IFACE="$2"; shift 2 ;;
  --port) PORT="$2"; shift 2 ;; --remove) REMOVE=1; shift ;;
  *) echo "unknown arg $1" >&2; exit 2 ;; esac; done
UNIT_DIR="$HOME/.config/systemd/user"; UNIT="$UNIT_DIR/portrender.service"
if [ "$REMOVE" = 1 ]; then
  systemctl --user disable --now portrender.service 2>/dev/null || true
  rm -f "$UNIT"; systemctl --user daemon-reload; echo "removed"; exit 0
fi
mkdir -p "$UNIT_DIR"
if [ -n "$IFACE" ]; then BINDARGS="--iface $IFACE"; SHOWN="$IFACE's IPv4"; else BINDARGS="--host $HOST"; SHOWN="$HOST"; fi
sed -e "s|@ROOT@|$ROOT|g" -e "s|@BINDARGS@|$BINDARGS|g" -e "s|@PORT@|$PORT|g" -e "s|@PYTHON@|$(command -v python3)|g" \
    "$ROOT/systemd/portrender.service" >"$UNIT"
systemctl --user daemon-reload
systemctl --user enable --now portrender.service
sleep 1
systemctl --user --no-pager --lines=3 status portrender.service || true
echo "→ http://$SHOWN:$PORT   (linger: $(loginctl show-user "$USER" -p Linger --value 2>/dev/null || echo unknown))"
