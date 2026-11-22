#!/bin/bash
# Daily copy of the database, kept for 14 days (run by lexicon-backup.timer).
# Copies live in the data volume under backups/; download one from the app's
# More page (JSON export) or with: docker compose ... cp lexicon:/data/backups .
set -euo pipefail
cd /opt/lexicon/app
docker compose -f deploy/compose.prod.yaml --env-file deploy/.env exec -T lexicon python -c "
import datetime, pathlib, sqlite3
out = pathlib.Path('/data/backups'); out.mkdir(exist_ok=True)
src = sqlite3.connect('/data/lexicon.sqlite')
dst = sqlite3.connect(out / f'lexicon-{datetime.date.today()}.sqlite')
src.backup(dst); dst.close(); src.close()
cutoff = datetime.date.today() - datetime.timedelta(days=14)
for f in out.glob('lexicon-*.sqlite'):
    if datetime.date.fromisoformat(f.stem[8:]) < cutoff:
        f.unlink()
"
