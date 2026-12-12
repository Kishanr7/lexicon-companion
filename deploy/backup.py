"""Run inside the app container, with the same owner as the data volume."""
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from zipfile import ZipFile


def backup(data: Path, today: date):
    out = data / "backups"
    out.mkdir(mode=0o700, exist_ok=True)
    out.chmod(0o700)
    for db in [data / "accounts.sqlite", data / "lexicon.sqlite", *data.glob("users/*/lexicon.sqlite")]:
        if not db.is_file():
            continue
        name = "accounts" if db.name == "accounts.sqlite" else (
            "single" if db.parent == data else "user-" + db.parent.name)
        dest = out / f"lexicon-{today}-{name}.sqlite"
        with closing(sqlite3.connect(db)) as src, closing(sqlite3.connect(dest)) as dst:
            src.backup(dst)
        dest.chmod(0o600)

    archive = out / f"lexicon-{today}-files.zip"
    temp = archive.with_suffix(".tmp")
    with ZipFile(temp, "w") as saved:
        for pattern in ("anthropic.key", "google-books.key", "covers/*", "users/*/covers/*"):
            for path in data.glob(pattern):
                if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(data.resolve()):
                    saved.write(path, path.relative_to(data))
    temp.chmod(0o600)
    temp.replace(archive)

    for path in out.glob("lexicon-*"):
        if path.suffix not in (".sqlite", ".zip"):
            continue
        try:
            stamp = date.fromisoformat(path.name[8:18])
        except ValueError:
            continue
        if stamp < today - timedelta(days=14):
            path.unlink()


if __name__ == "__main__":
    backup(Path("/data"), date.today())
