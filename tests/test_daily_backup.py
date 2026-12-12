import sqlite3
from contextlib import closing
from datetime import date, timedelta
from zipfile import ZipFile

from deploy.backup import backup


def test_daily_backup(tmp_path):
    day = date(2026, 1, 1)
    cover = tmp_path / "users/2/covers/3.jpg"
    cover.parent.mkdir(parents=True)
    cover.write_bytes(b"cover")
    (tmp_path / "anthropic.key").write_bytes(b"fixture")
    (tmp_path / "unrelated").touch()
    with closing(sqlite3.connect(tmp_path / "users/2/lexicon.sqlite")) as db:
        db.execute("CREATE TABLE words AS SELECT 'river' AS word")
    backup(tmp_path, day)
    with closing(sqlite3.connect(tmp_path / "backups/lexicon-2026-01-01-user-2.sqlite")) as copy:
        assert copy.execute("SELECT word FROM words").fetchone()[0] == "river"
    archive = tmp_path / "backups/lexicon-2026-01-01-files.zip"
    with ZipFile(archive) as saved:
        assert sorted(saved.namelist()) == ["anthropic.key", "users/2/covers/3.jpg"]
        assert saved.read("users/2/covers/3.jpg") == b"cover"
    backup(tmp_path, day + timedelta(days=15))
    assert not archive.exists()
