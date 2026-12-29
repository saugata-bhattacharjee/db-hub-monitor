#!/usr/bin/env bash
# Runs on the server every night: export finished days, push them to GitHub.
# GitHub then builds the warehouse and the hosted app updates itself.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 collector/collector.py export
git add data/live/raw
git diff --cached --quiet || git commit -q -m "Data up to $(ls data/live/raw/manifest_*.json | tail -1 | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}')"
for i in 1 2 3; do
  git pull -q --rebase origin "$(git branch --show-current)" && git push -q origin HEAD && { echo "pushed"; exit 0; }
  sleep $((i * 20))
done
echo "could not reach GitHub, the next run tries again"; exit 1
