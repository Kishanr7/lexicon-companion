#!/bin/bash
# lexicon-companion: one-time server setup for Ubuntu 22.04/24.04 (Oracle Cloud
# Always Free, or any VPS). Paste the whole file into the "cloud-init script" box when
# creating the server, or run it once as root:  sudo bash cloud-init.sh
#
# 1. Put your own password on the LEXICON_PASSWORD line below.
# 2. If the GitHub repo is private, paste the read-only deploy key between the quotes.
set -euo pipefail

LEXICON_PASSWORD='CHANGE-ME'   # each device signs in once with this
DEPLOY_KEY=''                  # private repo only: the whole key, BEGIN to END lines

REPO_SSH=git@github.com:Kishanr7/lexicon-companion.git
REPO_HTTPS=https://github.com/Kishanr7/lexicon-companion.git
# GitHub's published SSH host key (docs.github.com, "GitHub's SSH key fingerprints")
GITHUB_HOST_KEY='github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl'

if [ "$LEXICON_PASSWORD" = "CHANGE-ME" ] || [ -z "$LEXICON_PASSWORD" ]; then
  echo "Set LEXICON_PASSWORD at the top of this script first." >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q docker.io docker-compose-v2 git curl
systemctl enable --now docker

# Oracle's Ubuntu images block everything but SSH inside the server too; open the web.
if command -v netfilter-persistent >/dev/null; then
  for port in 443 80; do
    iptables -C INPUT -p tcp --dport "$port" -j ACCEPT 2>/dev/null \
      || iptables -I INPUT 5 -p tcp -m state --state NEW --dport "$port" -j ACCEPT
  done
  netfilter-persistent save
fi

mkdir -p /opt/lexicon
url=$REPO_HTTPS
if [ -n "$(printf '%s' "$DEPLOY_KEY" | tr -d '[:space:]')" ]; then
  install -d -m 700 /root/.ssh
  printf '%s\n' "$DEPLOY_KEY" > /root/.ssh/lexicon_deploy
  chmod 600 /root/.ssh/lexicon_deploy
  grep -qF "$GITHUB_HOST_KEY" /root/.ssh/known_hosts 2>/dev/null || echo "$GITHUB_HOST_KEY" >> /root/.ssh/known_hosts
  export GIT_SSH_COMMAND="ssh -i /root/.ssh/lexicon_deploy -o IdentitiesOnly=yes"
  url=$REPO_SSH
fi
[ -d /opt/lexicon/app/.git ] || git clone --quiet "$url" /opt/lexicon/app
# Run the newest release (main may not have the deployment files yet).
git -C /opt/lexicon/app fetch --quiet --tags origin
latest=$(git -C /opt/lexicon/app tag -l 'v*' --sort=-v:refname | head -n 1)
git -C /opt/lexicon/app -c advice.detachedHead=false checkout --quiet "$latest"

umask 077
printf 'LEXICON_PASSWORD=%s\n' "$LEXICON_PASSWORD" > /opt/lexicon/app/deploy/.env

cat > /etc/systemd/system/lexicon-update.service <<'UNIT'
[Unit]
Description=lexicon-companion: deploy the newest release
After=docker.service network-online.target
Wants=network-online.target
[Service]
Type=oneshot
ExecStart=/bin/bash /opt/lexicon/app/deploy/update.sh
UNIT
cat > /etc/systemd/system/lexicon-update.timer <<'UNIT'
[Unit]
Description=lexicon-companion: check for a new release every 15 minutes
[Timer]
OnBootSec=1min
OnUnitActiveSec=15min
[Install]
WantedBy=timers.target
UNIT
cat > /etc/systemd/system/lexicon-backup.service <<'UNIT'
[Unit]
Description=lexicon-companion: daily database backup
[Service]
Type=oneshot
ExecStart=/bin/bash /opt/lexicon/app/deploy/backup.sh
UNIT
cat > /etc/systemd/system/lexicon-backup.timer <<'UNIT'
[Unit]
Description=lexicon-companion: back up the database every day
[Timer]
OnCalendar=daily
Persistent=true
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now lexicon-update.timer lexicon-backup.timer
bash /opt/lexicon/app/deploy/update.sh
echo "lexicon-companion is starting at $(cat /opt/lexicon/ADDRESS)"
