#!/bin/bash
# Keeps the server on the newest release and its HTTPS address up to date.
# Run by lexicon-update.timer every 15 minutes, and once at setup.
set -euo pipefail
APP=/opt/lexicon/app
cd "$APP"
if [ -f /root/.ssh/lexicon_deploy ]; then
  export GIT_SSH_COMMAND="ssh -i /root/.ssh/lexicon_deploy -o IdentitiesOnly=yes"
fi

# The address: <public-ip>.sslip.io resolves to this server, so HTTPS works without
# buying a domain. Re-checked every run, so attaching a static IP later just works.
ip=$(curl -fsS --max-time 10 https://checkip.amazonaws.com | tr -d '[:space:]')
domain="${ip//./-}.sslip.io"
env=deploy/.env
# A real name (LEXICON_HOSTNAME=lexicon.example.dev in deploy/.env) is served too, with its
# own certificate; the sslip.io address keeps working.
hostname=$(grep '^LEXICON_HOSTNAME=' "$env" | cut -d= -f2- | tr -d '[:space:]' || true)
grep -v '^LEXICON_DOMAIN=' "$env" > "$env.tmp" || true
echo "LEXICON_DOMAIN=$domain${hostname:+, $hostname}" >> "$env.tmp"
mv "$env.tmp" "$env"
chmod 600 "$env"
echo "https://${hostname:-$domain}" > /opt/lexicon/ADDRESS

# The newest release tag (v0.1.1, v0.2.0 ...): deploy it if it isn't running yet.
git fetch --quiet --tags origin
latest=$(git tag -l 'v*' --sort=-v:refname | head -n 1)
current=$(git describe --tags --exact-match 2>/dev/null || echo none)
compose=(docker compose -f deploy/compose.prod.yaml --env-file "$env")
if [ -n "$latest" ] && [ "$latest" != "$current" ]; then
  git -c advice.detachedHead=false checkout --quiet "$latest"
  "${compose[@]}" build --quiet
  echo "$(date -Is) deployed $latest" >> /opt/lexicon/deploy.log
fi
"${compose[@]}" up -d --remove-orphans
