#!/bin/bash
# The daily timer runs as root on the host. Write backups as the app user.
set -euo pipefail
cd /opt/lexicon/app
docker compose -f deploy/compose.prod.yaml --env-file deploy/.env exec -T lexicon python - < deploy/backup.py
