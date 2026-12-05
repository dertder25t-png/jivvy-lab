#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
mkdir -p "$UNIT_DIR"

cp "$ROOT_DIR/deploy/jivvy-lab.service" "$UNIT_DIR/jivvy-lab.service"
systemctl --user daemon-reload
systemctl --user enable --now jivvy-lab.service
systemctl --user restart jivvy-lab.service

echo "Jivvy AI Research Lab is now running in the background (no terminal needed)."
echo "Check status: systemctl --user status jivvy-lab.service"
echo "View logs:    journalctl --user -u jivvy-lab.service -f"
