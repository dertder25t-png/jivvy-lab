#!/bin/bash
# One-time setup (run with sudo): installs the swap helper root-owned and lets the Lab call it
# without a password, then grows swap to the given size (default 16 GB).
#   sudo bash deploy/install_swapctl.sh [GB]
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "run with sudo"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
USER_NAME="${SUDO_USER:?run via sudo from your normal user}"
SIZE="${1:-16}"

install -o root -g root -m 0755 "$HERE/jivvy-swapctl" /usr/local/sbin/jivvy-swapctl
RULE="/etc/sudoers.d/jivvy-swapctl"
echo "$USER_NAME ALL=(root) NOPASSWD: /usr/local/sbin/jivvy-swapctl" > "$RULE.tmp"
chmod 0440 "$RULE.tmp"
visudo -cf "$RULE.tmp" >/dev/null && mv "$RULE.tmp" "$RULE"
echo "installed /usr/local/sbin/jivvy-swapctl + $RULE"
/usr/local/sbin/jivvy-swapctl set-size "$SIZE"
