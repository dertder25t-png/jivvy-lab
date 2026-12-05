#!/usr/bin/env bash
# Installs/updates the StreamCoder memory fence (systemd user slice). Safe to run repeatedly.
# Budget on this 30 GB laptop: slice 16G total = coder server 6G + embed server 2G + one job 8G.
# The desktop keeps the other ~14G. Inside the fence the kernel kills only the job that overruns.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)/streamcoder.slice"
dst="$HOME/.config/systemd/user/streamcoder.slice"
mkdir -p "$(dirname "$dst")"
if ! cmp -s "$src" "$dst"; then
  cp "$src" "$dst"
  systemctl --user daemon-reload
fi
