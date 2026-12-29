#!/usr/bin/env bash
# Runs on the server. Called by setup.sh, safe to run again.
set -euo pipefail
SLUG=$1; HUB=$HOME/hub; ME=$(whoami)
sudo timedatectl set-timezone Europe/Berlin
if [ ! -f /swapfile ]; then     # 1 GB of memory is enough, this is a safety net
  sudo fallocate -l 1G /swapfile; sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null; sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi
[ -f ~/.ssh/id_ed25519 ] || ssh-keygen -q -t ed25519 -N '' -C hub-collector -f ~/.ssh/id_ed25519
ssh-keyscan -t ed25519 github.com 2>/dev/null >> ~/.ssh/known_hosts; sort -u ~/.ssh/known_hosts -o ~/.ssh/known_hosts
cd "$HUB"
git remote set-url origin "git@github.com:$SLUG.git"
git config user.name "hub-collector"; git config user.email "hub-collector@users.noreply.github.com"

sudo tee /etc/systemd/system/hub-collector.service >/dev/null <<UNIT
[Unit]
Description=Hub monitor collector
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0
[Service]
User=$ME
WorkingDirectory=$HUB
ExecStart=/usr/bin/python3 -u $HUB/collector/collector.py run
Restart=always
RestartSec=20
[Install]
WantedBy=multi-user.target
UNIT
sudo tee /etc/systemd/system/hub-nightly.service >/dev/null <<UNIT
[Unit]
Description=Export finished days and push them to GitHub
[Service]
Type=oneshot
User=$ME
ExecStart=/bin/bash $HUB/azure/nightly.sh
UNIT
sudo tee /etc/systemd/system/hub-nightly.timer >/dev/null <<UNIT
[Unit]
Description=Every night at 04:30, German time
[Timer]
OnCalendar=*-*-* 04:30:00
Persistent=true
[Install]
WantedBy=timers.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable -q hub-collector hub-nightly.timer
sudo systemctl restart hub-collector hub-nightly.timer
echo "  collector: $(systemctl is-active hub-collector), nightly export: $(systemctl is-active hub-nightly.timer)"
