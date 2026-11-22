#!/bin/bash
# Daily copy of every database (the accounts list and each reader's books and words),
# kept for 14 days (run by lexicon-backup.timer). Copies live in the data volume under
# backups/. Each reader can also download their own data from More -> Download JSON.
set -euo pipefail
cd /opt/lexicon/app
docker compose -f deploy/compose.prod.yaml --env-file deploy/.env exec -T lexicon python -c "
import datetime, pathlib, sqlite3
data = pathlib.Path('/data'); out = data / 'backups'; out.mkdir(exist_ok=True)
today = datetime.date.today()
for db in [data / 'accounts.sqlite', data / 'lexicon.sqlite', *sorted(data.glob('users/*/lexicon.sqlite'))]:
    if not db.exists():
        continue
    name = 'accounts' if db.name == 'accounts.sqlite' else ('user-' + db.parent.name if db.parent.name != 'data' else 'single')
    src = sqlite3.connect(db)
    dst = sqlite3.connect(out / f'lexicon-{today}-{name}.sqlite')
    src.backup(dst); dst.close(); src.close()
cutoff = today - datetime.timedelta(days=14)
for f in out.glob('lexicon-*.sqlite'):
    try:
        if datetime.date.fromisoformat(f.stem[8:18]) < cutoff:
            f.unlink()
    except ValueError:
        pass
"
