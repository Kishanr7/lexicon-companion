"""All reading and writing of the user's data (SQLite).

The schema is built from numbered migrations so later steps (guesses, reviews, written
and spoken sentences, conversations, other source types) are added as new migrations
without rewriting what is stored. See docs/decisions.md for the data model.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from .text import recall_forms, LANGUAGES, clean_text, clean_word, fold_accents, fold_key, lemma_candidates, related, sentence_contains, word_key

MIGRATIONS: list[str] = [
    # 1: v0.1 Recognise
    """
    CREATE TABLE sources (
        id          INTEGER PRIMARY KEY,
        kind        TEXT NOT NULL DEFAULT 'book',   -- later: 'conversation', 'email', 'meeting'
        title       TEXT NOT NULL,
        author      TEXT NOT NULL DEFAULT '',
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    );
    CREATE TABLE words (
        id          INTEGER PRIMARY KEY,
        key         TEXT NOT NULL UNIQUE,           -- casefolded, cleaned: decides "same word"
        fold_key    TEXT NOT NULL,                  -- key without accents, for suggestions only
        headword    TEXT NOT NULL,                  -- how the word is shown
        phonetic    TEXT NOT NULL DEFAULT '',
        audio_url   TEXT NOT NULL DEFAULT '',
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    );
    CREATE INDEX words_fold_key ON words(fold_key);
    CREATE TABLE senses (
        id              INTEGER PRIMARY KEY,
        word_id         INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
        part_of_speech  TEXT NOT NULL DEFAULT '',
        definition      TEXT NOT NULL,
        example         TEXT NOT NULL DEFAULT '',
        origin          TEXT NOT NULL DEFAULT 'dictionary',  -- 'dictionary' or 'user'
        created_at      TEXT NOT NULL
    );
    CREATE INDEX senses_word ON senses(word_id);
    CREATE TABLE encounters (
        id            INTEGER PRIMARY KEY,
        word_id       INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
        source_id     INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
        page          TEXT NOT NULL DEFAULT '',     -- text: "xii", "45-46", or empty
        sentence      TEXT NOT NULL,
        surface_form  TEXT NOT NULL DEFAULT '',     -- the form met in the text: "ameliorated"
        sense_id      INTEGER REFERENCES senses(id) ON DELETE SET NULL,
        client_id     TEXT UNIQUE,                  -- makes repeated submissions safe
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL
    );
    CREATE INDEX encounters_word ON encounters(word_id);
    CREATE INDEX encounters_source ON encounters(source_id);
    CREATE TABLE settings (
        key    TEXT PRIMARY KEY,
        value  TEXT NOT NULL
    );
    CREATE TABLE dictionary_cache (
        term        TEXT PRIMARY KEY,
        provider    TEXT NOT NULL,
        payload     TEXT NOT NULL,
        fetched_at  TEXT NOT NULL
    );
    """,
    # 2: v0.1.3 shelves. Every book sits on one shelf; existing books are "reading".
    """
    ALTER TABLE sources ADD COLUMN shelf TEXT NOT NULL DEFAULT 'reading';
    ALTER TABLE sources ADD COLUMN started_at TEXT;
    ALTER TABLE sources ADD COLUMN finished_at TEXT;
    ALTER TABLE sources ADD COLUMN cover TEXT NOT NULL DEFAULT '';  -- '', 'openlibrary', 'upload'
    UPDATE sources SET started_at = created_at;
    """,
    # 3: v0.1.9 languages. Every book and word has one; existing ones are English. A word
    # is unique within its language, so "words" is rebuilt with UNIQUE(language, key)
    # (SQLite can't change a constraint in place; foreign keys are off while it runs).
    """
    ALTER TABLE sources ADD COLUMN language TEXT NOT NULL DEFAULT 'en';
    CREATE TABLE words_new (
        id          INTEGER PRIMARY KEY,
        language    TEXT NOT NULL DEFAULT 'en',     -- 'en', 'hi': the book's where first met
        key         TEXT NOT NULL,                  -- casefolded, cleaned: decides "same word"
        fold_key    TEXT NOT NULL,                  -- looser key, for suggestions only
        headword    TEXT NOT NULL,                  -- how the word is shown
        phonetic    TEXT NOT NULL DEFAULT '',
        audio_url   TEXT NOT NULL DEFAULT '',
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL,
        UNIQUE (language, key)
    );
    INSERT INTO words_new(id, language, key, fold_key, headword, phonetic, audio_url, created_at, updated_at)
        SELECT id, 'en', key, fold_key, headword, phonetic, audio_url, created_at, updated_at FROM words;
    DROP TABLE words;
    ALTER TABLE words_new RENAME TO words;
    CREATE INDEX words_fold_key ON words(language, fold_key);
    """,
    # 4: existing words start due for their first recall.
    """
    ALTER TABLE words ADD COLUMN review_due TEXT;
    ALTER TABLE words ADD COLUMN review_stage INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE words ADD COLUMN review_revision INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE guesses (
        id INTEGER PRIMARY KEY, client_id TEXT NOT NULL UNIQUE,
        word_id INTEGER NOT NULL REFERENCES words(id) ON DELETE CASCADE,
        encounter_id INTEGER NOT NULL REFERENCES encounters(id) ON DELETE CASCADE,
        mode TEXT NOT NULL CHECK (mode IN ('meaning','cloze','re-encounter')),
        guess TEXT NOT NULL, correct INTEGER, self_grade INTEGER,
        revision INTEGER NOT NULL, context TEXT NOT NULL, review_due TEXT, created_at TEXT NOT NULL
    );
    CREATE INDEX guesses_encounter ON guesses(encounter_id);
    CREATE INDEX words_review_due ON words(review_due);
    """,
]

SHELVES = ("want", "reading", "finished")  # want to read, reading now, finished

NOT_FOUND_TTL = timedelta(days=3)
MAX_SENTENCE = 2000
MAX_WORD = 100
MAX_FIELD = 300


class NotFound(Exception):
    pass


class Invalid(Exception):
    def __init__(self, message: str, field: str = ""):
        super().__init__(message)
        self.field = field


class Conflict(Exception):
    def __init__(self, message: str, **details):
        super().__init__(message)
        self.details = details


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            self._migrate(db)

    # -- plumbing ---------------------------------------------------------------------

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:  # one transaction: commit on success, roll back on error
                yield db
        finally:
            db.close()

    def _migrate(self, db: sqlite3.Connection) -> None:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version >= len(MIGRATIONS):
            return
        # Rebuilding a table must not cascade-delete the rows that point at it.
        db.execute("PRAGMA foreign_keys=OFF")
        for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            db.executescript(f"BEGIN; {sql} PRAGMA user_version={i}; COMMIT;")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("The database upgrade left broken links; restore the backup.")
        db.execute("PRAGMA foreign_keys=ON")

    @staticmethod
    def _text(value, name: str, limit: int, required: bool = False, word: bool = False) -> str:
        value = clean_word(value) if word else clean_text(value)
        if required and not value:
            raise Invalid(f"Please enter the {name}.", name)
        if len(value) > limit:
            raise Invalid(f"The {name} is too long (at most {limit} characters).", name)
        return value

    # -- sources (books) ----------------------------------------------------------------

    def _source_row(self, db, source_id: int) -> sqlite3.Row:
        row = db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
        if not row:
            raise NotFound("That book no longer exists.")
        return row

    @staticmethod
    def _shelf(value) -> str:
        if value not in SHELVES:
            raise Invalid("Choose a shelf: want to read, reading or finished.", "shelf")
        return value

    @staticmethod
    def _language(value) -> str:
        if value not in LANGUAGES:
            raise Invalid("Choose the book's language: English, Hindi or Urdu.", "language")
        return value

    def list_sources(self, shelf: str | None = None) -> list[dict]:
        where, params = "", ()
        if shelf is not None:
            where, params = "WHERE s.shelf=?", (self._shelf(shelf),)
        with self.connect() as db:
            rows = db.execute(
                f"""SELECT s.*, COUNT(e.id) AS encounter_count, COUNT(DISTINCT e.word_id) AS word_count,
                          MAX(e.created_at) AS last_saved_at
                   FROM sources s LEFT JOIN encounters e ON e.source_id = s.id {where}
                   GROUP BY s.id
                   ORDER BY COALESCE(MAX(e.created_at), s.finished_at, s.started_at, s.created_at) DESC, s.id DESC""",
                params,
            ).fetchall()
        return [dict(r) for r in rows]

    def create_source(self, title, author="", kind="book", shelf="reading", language="en") -> dict:
        title = self._text(title, "title", MAX_FIELD, required=True)
        author = self._text(author, "author", MAX_FIELD)
        if kind != "book":
            raise Invalid("Only books are supported in this version.", "kind")
        shelf = self._shelf(shelf)
        language = self._language(language or "en")
        ts = now()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._check_source_title(db, title, author)
            cur = db.execute(
                "INSERT INTO sources(kind,title,author,language,shelf,started_at,finished_at,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (kind, title, author, language, shelf, ts if shelf != "want" else None, ts if shelf == "finished" else None, ts, ts),
            )
            return dict(self._source_row(db, cur.lastrowid))

    @staticmethod
    def _check_source_title(db, title: str, author: str, source_id: int | None = None) -> None:
        other = db.execute(
            "SELECT id FROM sources WHERE lower(title)=lower(?) AND lower(author)=lower(?) AND id IS NOT ?",
            (title, author, source_id),
        ).fetchone()
        if other:
            raise Conflict("You already have this book.", source_id=other["id"])

    def set_cover(self, source_id: int, cover: str) -> None:
        with self.connect() as db:
            db.execute("UPDATE sources SET cover=?, updated_at=? WHERE id=?", (cover, now(), source_id))

    def get_source(self, source_id: int) -> dict:
        with self.connect() as db:
            src = dict(self._source_row(db, source_id))
            rows = db.execute(
                """SELECT e.id AS encounter_id, e.page, e.sentence, e.surface_form, e.created_at,
                          w.id AS word_id, w.headword, s.definition, s.part_of_speech
                   FROM encounters e JOIN words w ON w.id=e.word_id LEFT JOIN senses s ON s.id=e.sense_id
                   WHERE e.source_id=? ORDER BY e.created_at DESC, e.id DESC""",
                (source_id,),
            ).fetchall()
        src["encounters"] = [dict(r) for r in rows]
        src["word_count"] = len({r["word_id"] for r in rows})
        return src

    def update_source(self, source_id: int, title=None, author=None, shelf=None, language=None) -> dict:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._source_row(db, source_id)
            title = self._text(title, "title", MAX_FIELD, required=True) if title is not None else row["title"]
            author = self._text(author, "author", MAX_FIELD) if author is not None else row["author"]
            if (title, author) != (row["title"], row["author"]):
                self._check_source_title(db, title, author, source_id)
            ts = now()
            started, finished = row["started_at"], row["finished_at"]
            if shelf is not None and self._shelf(shelf) != row["shelf"]:
                if shelf == "reading":
                    started, finished = started or ts, None
                elif shelf == "finished":
                    started, finished = started or ts, ts
                else:
                    finished = None
            else:
                shelf = row["shelf"]
            db.execute(
                "UPDATE sources SET title=?, author=?, shelf=?, started_at=?, finished_at=?, updated_at=? WHERE id=?",
                (title, author, shelf, started, finished, ts, source_id),
            )
            if language is not None and self._language(language) != row["language"]:
                self._change_language(db, source_id, row["language"], language)
            return dict(self._source_row(db, source_id))

    @staticmethod
    def _change_language(db, source_id: int, old: str, new: str) -> None:
        """Set a book's language. Words met only in this book move with it (the reader
        set the language late); a word also met elsewhere, or already saved in the new
        language, stays where it is."""
        db.execute("UPDATE sources SET language=? WHERE id=?", (new, source_id))
        rows = db.execute(
            """SELECT w.id, w.key, w.headword FROM words w WHERE w.language=?
               AND EXISTS (SELECT 1 FROM encounters e WHERE e.word_id=w.id AND e.source_id=?)
               AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.word_id=w.id AND e.source_id<>?)""",
            (old, source_id, source_id),
        ).fetchall()
        for w in rows:
            if not db.execute("SELECT 1 FROM words WHERE language=? AND key=?", (new, w["key"])).fetchone():
                db.execute("UPDATE words SET language=?, fold_key=? WHERE id=?", (new, fold_key(w["headword"], new), w["id"]))

    def delete_source(self, source_id: int) -> dict:
        """Delete a book, its encounters, and any word that was only ever met in it."""
        with self.connect() as db:
            self._source_row(db, source_id)
            enc = db.execute("SELECT COUNT(*) FROM encounters WHERE source_id=?", (source_id,)).fetchone()[0]
            db.execute("DELETE FROM sources WHERE id=?", (source_id,))
            words = self._delete_orphan_words(db)
            if self._get_setting(db, "current_source_id") == str(source_id):
                db.execute("DELETE FROM settings WHERE key='current_source_id'")
        return {"deleted_encounters": enc, "deleted_words": words}

    def source_delete_preview(self, source_id: int) -> dict:
        with self.connect() as db:
            self._source_row(db, source_id)
            enc = db.execute("SELECT COUNT(*) FROM encounters WHERE source_id=?", (source_id,)).fetchone()[0]
            only_here = db.execute(
                """SELECT COUNT(*) FROM words w WHERE EXISTS (SELECT 1 FROM encounters e WHERE e.word_id=w.id AND e.source_id=?)
                   AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.word_id=w.id AND e.source_id<>?)""",
                (source_id, source_id),
            ).fetchone()[0]
        return {"encounters": enc, "words_only_here": only_here}

    @staticmethod
    def _delete_orphan_words(db) -> int:
        return db.execute(
            "DELETE FROM words WHERE NOT EXISTS (SELECT 1 FROM encounters e WHERE e.word_id=words.id)"
        ).rowcount

    # -- settings -----------------------------------------------------------------------

    @staticmethod
    def _get_setting(db, key: str) -> str | None:
        row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def reserve_ai_call(self, day: date, limit: int) -> bool:
        # Each reader has a separate database. Reserve before contacting the provider.
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            saved = self._get_setting(db, "daily_ai_calls") or ""
            previous, _, count = saved.partition("/")
            used = int(count) if previous == day.isoformat() else 0
            if used >= limit:
                return False
            db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('daily_ai_calls',?)",
                       (f"{day.isoformat()}/{used + 1}",))
            return True

    def get_current_source(self) -> dict | None:
        with self.connect() as db:
            value = self._get_setting(db, "current_source_id")
            if value is None:
                return None
            row = db.execute("SELECT * FROM sources WHERE id=?", (int(value),)).fetchone()
            if row is None:
                return None
            out = dict(row)
            last = db.execute(
                "SELECT page FROM encounters WHERE source_id=? ORDER BY created_at DESC, id DESC LIMIT 1", (row["id"],)
            ).fetchone()
            out["last_page"] = last["page"] if last else ""
            return out

    def set_current_source(self, source_id: int | None) -> dict | None:
        with self.connect() as db:
            if source_id is None:
                db.execute("DELETE FROM settings WHERE key='current_source_id'")
                return None
            self._source_row(db, source_id)
            db.execute(
                "INSERT INTO settings(key,value) VALUES('current_source_id',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(source_id),),
            )
        return self.get_current_source()

    # -- dictionary cache ---------------------------------------------------------------

    def cache_get(self, term: str, provider: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM dictionary_cache WHERE term=? AND provider=?", (term, provider)).fetchone()
        if not row:
            return None
        payload = json.loads(row["payload"])
        if payload.get("status") == "not_found":
            fetched = datetime.strptime(row["fetched_at"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) - fetched > NOT_FOUND_TTL:
                return None
        return payload

    def cache_put(self, term: str, provider: str, payload: dict) -> None:
        if payload.get("status") not in ("ok", "not_found"):
            return  # never cache errors: the next try may work
        with self.connect() as db:
            db.execute(
                "INSERT INTO dictionary_cache(term,provider,payload,fetched_at) VALUES (?,?,?,?) "
                "ON CONFLICT(term) DO UPDATE SET provider=excluded.provider, payload=excluded.payload, fetched_at=excluded.fetched_at",
                (term, provider, json.dumps(payload), now()),
            )

    # -- words ----------------------------------------------------------------------------

    def _word_row(self, db, word_id: int) -> sqlite3.Row:
        row = db.execute("SELECT * FROM words WHERE id=?", (word_id,)).fetchone()
        if not row:
            raise NotFound("That word no longer exists.")
        return row

    def find_word(self, term: str, language: str = "en") -> dict | None:
        key = word_key(term)
        if not key:
            return None
        with self.connect() as db:
            row = db.execute("SELECT id FROM words WHERE language=? AND key=?", (language, key)).fetchone()
        return self.get_word(row["id"]) if row else None

    def similar_words(self, term: str, limit: int = 3, language: str = "en") -> list[dict]:
        """Saved words in the same language that look like another form of ``term``."""
        key = word_key(term)
        if not key:
            return []
        fk = fold_key(term, language)
        candidates = lemma_candidates(key, language) or [""]
        prefix = key[: max(3, len(key) - 4)].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        with self.connect() as db:
            rows = db.execute(
                f"""SELECT id, key, headword FROM words
                    WHERE language=? AND key<>? AND (fold_key=? OR key IN ({",".join("?" * len(candidates))})
                          OR key LIKE ? ESCAPE '\\')
                    LIMIT 100""",
                (language, key, fk, *candidates, prefix),
            ).fetchall()
        out = []
        for r in rows:
            if r["key"] == key:
                continue
            if fold_key(r["key"], language) == fk or related(r["key"], key, language):
                out.append({"id": r["id"], "headword": r["headword"]})
        return out[:limit]

    def list_words(self, q: str = "", source_id: int | None = None, sort: str = "recent") -> list[dict]:
        params: list = []
        where = []
        if q:
            # Search what was typed (quotes straightened, casefolded), without stripping
            # punctuation: "%" or "_" are searched for literally, not as wildcards.
            typed = clean_text(q).replace("’", "'").replace("‘", "'").casefold()

            def like(s: str) -> str:
                return "%" + s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

            where.append("(w.fold_key LIKE ? ESCAPE '\\' OR w.key LIKE ? ESCAPE '\\')")
            params += [like(fold_accents(typed)), like(typed)]
        if source_id is not None:
            where.append("EXISTS (SELECT 1 FROM encounters x WHERE x.word_id=w.id AND x.source_id=?)")
            params.append(source_id)
        order = {"recent": "last_met_at DESC, w.id DESC", "alpha": "w.key ASC", "count": "encounter_count DESC, w.key ASC"}.get(
            sort
        )
        if order is None:
            raise Invalid("Unknown sort order.", "sort")
        sql = f"""
            SELECT w.id, w.headword, w.phonetic, w.language, COUNT(e.id) AS encounter_count,
                   COUNT(DISTINCT e.source_id) AS source_count, MAX(e.created_at) AS last_met_at,
                   (SELECT s.definition FROM encounters e2 JOIN senses s ON s.id=e2.sense_id
                    WHERE e2.word_id=w.id ORDER BY e2.created_at DESC LIMIT 1) AS meaning
            FROM words w JOIN encounters e ON e.word_id=w.id
            {"WHERE " + " AND ".join(where) if where else ""}
            GROUP BY w.id ORDER BY {order}"""
        with self.connect() as db:
            return [dict(r) for r in db.execute(sql, params).fetchall()]

    def get_word(self, word_id: int) -> dict:
        with self.connect() as db:
            word = dict(self._word_row(db, word_id))
            word["senses"] = [
                dict(r) for r in db.execute("SELECT * FROM senses WHERE word_id=? ORDER BY id", (word_id,)).fetchall()
            ]
            word["encounters"] = [
                dict(r)
                for r in db.execute(
                    """SELECT e.*, s.title AS source_title, s.author AS source_author, s.kind AS source_kind
                       FROM encounters e JOIN sources s ON s.id=e.source_id
                       WHERE e.word_id=? ORDER BY e.created_at ASC, e.id ASC""",
                    (word_id,),
                ).fetchall()
            ]
        for e in word["encounters"]:
            e["contains_word"] = sentence_contains(e["surface_form"] or word["headword"], e["sentence"], word["language"])
        return word

    def update_word(self, word_id: int, headword=None, phonetic=None) -> dict:
        with self.connect() as db:
            row = self._word_row(db, word_id)
            fields = {}
            if headword is not None:
                hw = self._text(headword, "word", MAX_WORD, required=True, word=True)
                key = word_key(hw)
                other = db.execute(
                    "SELECT id, headword FROM words WHERE language=? AND key=? AND id<>?", (row["language"], key, word_id)
                ).fetchone()
                if other:
                    raise Conflict(
                        f"You already saved “{other['headword']}”. Merge the two instead.",
                        word_id=other["id"],
                        headword=other["headword"],
                    )
                if hw != row["headword"]:
                    db.execute("UPDATE encounters SET surface_form=? WHERE word_id=? AND surface_form=''",
                               (row["headword"], word_id))
                fields.update(headword=hw, key=key, fold_key=fold_key(hw, row["language"]))
            if phonetic is not None:
                fields["phonetic"] = self._text(phonetic, "pronunciation", MAX_FIELD)
            if fields:
                fields["updated_at"] = now()
                db.execute(
                    f"UPDATE words SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), row["id"])
                )
        return self.get_word(word_id)

    def merge_words(self, word_id: int, into_id: int) -> dict:
        """Move every encounter and meaning of ``word_id`` onto ``into_id``, then delete it."""
        if word_id == into_id:
            raise Invalid("A word cannot be merged into itself.")
        with self.connect() as db:
            src = self._word_row(db, word_id)
            target = self._word_row(db, into_id)
            if src["language"] != target["language"]:
                raise Invalid("Choose a word in the same language.", "word")
            for sense in db.execute("SELECT * FROM senses WHERE word_id=?", (word_id,)).fetchall():
                same = db.execute(
                    "SELECT id FROM senses WHERE word_id=? AND definition=? AND part_of_speech=?",
                    (into_id, sense["definition"], sense["part_of_speech"]),
                ).fetchone()
                if same:
                    db.execute("UPDATE encounters SET sense_id=? WHERE sense_id=?", (same["id"], sense["id"]))
                    db.execute("DELETE FROM senses WHERE id=?", (sense["id"],))
                else:
                    db.execute("UPDATE senses SET word_id=? WHERE id=?", (into_id, sense["id"]))
            db.execute(
                "UPDATE encounters SET word_id=?, surface_form=CASE WHEN surface_form='' THEN ? ELSE surface_form END WHERE word_id=?",
                (into_id, src["headword"], word_id),
            )
            db.execute("UPDATE guesses SET word_id=? WHERE word_id=?", (into_id, word_id))
            db.execute("DELETE FROM words WHERE id=?", (word_id,))
            db.execute("UPDATE words SET updated_at=? WHERE id=?", (now(), into_id))
        return self.get_word(into_id)

    def review_mode(self, mode: str | None = None) -> str:
        with self.connect() as db:
            if mode is not None:
                db.execute("INSERT INTO settings(key,value) VALUES('review_mode',?) "
                           "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (mode,))
            return self._get_setting(db, "review_mode") or "meaning"

    def previous_card(self, term: str, language: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("""SELECT e.id FROM encounters e JOIN words w ON w.id=e.word_id
                                WHERE w.language=? AND w.key=? ORDER BY e.id DESC LIMIT 1""",
                             (language, word_key(term))).fetchone()
            return self._review_card(db, row["id"]) if row else None

    def review_cards(self, today: date) -> list[dict]:
        with self.connect() as db:
            db.execute("BEGIN")
            rows = db.execute(
                """SELECT e.id FROM words w JOIN encounters e ON e.id=(
                       SELECT ex.id FROM encounters ex WHERE ex.word_id=w.id
                       ORDER BY (ex.sense_id IS NOT NULL) DESC, ex.id DESC LIMIT 1)
                   WHERE w.review_due IS NULL OR w.review_due<=?
                   ORDER BY (w.review_due IS NULL), w.review_due, w.id LIMIT 10""",
                (today.isoformat(),),
            ).fetchall()
            return [self._review_card(db, row["id"]) for row in rows]

    def _review_card(self, db, encounter_id: int) -> dict:
        row = db.execute(
            """SELECT w.id, w.headword, w.language, w.review_revision, e.id AS encounter_id,
                      e.surface_form, e.sentence, e.page, src.title, s.definition, e.created_at
               FROM encounters e JOIN words w ON e.word_id=w.id JOIN sources src ON src.id=e.source_id
               LEFT JOIN senses s ON e.sense_id=s.id WHERE e.id=?""", (encounter_id,)
        ).fetchone()
        if not row:
            raise NotFound("This encounter was deleted.")
        card = dict(row)
        content = {k: v for k, v in card.items() if k != "review_revision"}
        card["context"] = hashlib.sha256(json.dumps(content).encode()).hexdigest()
        card["accepted"] = recall_forms([card["headword"], card["surface_form"]], card["language"])
        return card

    def review_card(self, encounter_id: int) -> dict:
        with self.connect() as db:
            return self._review_card(db, encounter_id)

    def record_guess(self, word_id, encounter_id, mode, guess, unknown, client_id, revision, context):
        guess = self._text(guess, "guess", MAX_SENTENCE, required=not unknown)
        if unknown and guess:
            raise Invalid("Choose a guess or I don't know.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM guesses WHERE client_id=?", (client_id,)).fetchone()
            if old:
                if (old["encounter_id"], old["mode"], old["guess"], old["word_id"], old["context"], old["revision"]) != (
                    encounter_id, mode, guess, word_id, context, revision
                ):
                    raise Conflict("This guess was already recorded with different details.")
                return {"correct": old["correct"]}
            card = self._review_card(db, encounter_id)
            if (card["id"], card["review_revision"], card["context"]) != (word_id, revision, context):
                raise Conflict("This review has changed. Reload the word.")
            correct = None
            if mode == "cloze":
                lang = card["language"]
                typed = fold_key(guess, lang)
                correct = typed in card["accepted"]
            db.execute(
                """INSERT INTO guesses(word_id, encounter_id, mode, guess, correct, client_id, revision, context, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""", (word_id, encounter_id, mode, guess, correct, client_id, revision, context, now())
            )
            return {"correct": correct}

    def grade_review(self, word_id: int, today: date, revision: int, remembered: bool, client_id: str) -> dict:
        intervals = (1, 3, 7, 14, 30)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            word = self._word_row(db, word_id)
            guess = db.execute("SELECT * FROM guesses WHERE client_id=? AND word_id=?", (client_id, word_id)).fetchone()
            if not guess:
                raise Invalid("Save your guess first.")
            if guess["revision"] != revision:
                raise Conflict("This guess belongs to a different review.")
            if guess["self_grade"] is not None:
                if guess["self_grade"] != remembered:
                    raise Conflict("This guess has already been graded.")
                return {"review_revision": revision + 1, "review_due": guess["review_due"]}
            if self._review_card(db, guess["encounter_id"])["context"] != guess["context"]:
                raise Conflict("This encounter changed. Reload the word.")
            if word["review_revision"] != revision:
                raise Conflict("This review was already updated. Reload the review set.")
            if guess["mode"] != "re-encounter" and word["review_due"] and word["review_due"] > today.isoformat():
                raise Invalid("This word is scheduled for a later day.")
            stage = min(word["review_stage"] + 1, len(intervals)) if remembered else 0
            days = intervals[stage - 1] if stage else 0
            if (date.max - today).days < days:
                raise Invalid("Review date is out of range.")
            due = today + timedelta(days=days)
            db.execute("UPDATE guesses SET self_grade=?, review_due=? WHERE id=?", (remembered, due.isoformat(), guess["id"]))
            db.execute("UPDATE words SET review_stage=?, review_due=?, review_revision=? WHERE id=?",
                       (stage, due.isoformat(), revision + 1, word_id))
            return {"review_revision": revision + 1, "review_due": due.isoformat()}

    def delete_word(self, word_id: int) -> dict:
        with self.connect() as db:
            self._word_row(db, word_id)
            n = db.execute("SELECT COUNT(*) FROM encounters WHERE word_id=?", (word_id,)).fetchone()[0]
            db.execute("DELETE FROM words WHERE id=?", (word_id,))
        return {"deleted_encounters": n}

    # -- senses (meanings) ------------------------------------------------------------------

    def _sense_from_input(self, db, word_id: int, sense: dict | None) -> int | None:
        """Return the sense id for an encounter: an existing one, or a new copy."""
        if not sense:
            return None
        if sense.get("sense_id") is not None:
            row = db.execute("SELECT id FROM senses WHERE id=? AND word_id=?", (sense["sense_id"], word_id)).fetchone()
            if not row:
                raise Invalid("That meaning belongs to another word or no longer exists.", "sense")
            return row["id"]
        definition = self._text(sense.get("definition"), "meaning", MAX_SENTENCE, required=True)
        pos = self._text(sense.get("part_of_speech"), "part of speech", 40)
        example = self._text(sense.get("example"), "example", MAX_SENTENCE)
        origin = sense.get("origin") if sense.get("origin") in ("user", "ai") else "dictionary"
        same = db.execute(
            "SELECT id FROM senses WHERE word_id=? AND definition=? AND part_of_speech=?", (word_id, definition, pos)
        ).fetchone()
        if same:
            return same["id"]
        return db.execute(
            "INSERT INTO senses(word_id,part_of_speech,definition,example,origin,created_at) VALUES (?,?,?,?,?,?)",
            (word_id, pos, definition, example, origin, now()),
        ).lastrowid

    def add_sense(self, word_id: int, sense: dict) -> dict:
        with self.connect() as db:
            self._word_row(db, word_id)
            sid = self._sense_from_input(db, word_id, {**sense, "sense_id": None})
            return dict(db.execute("SELECT * FROM senses WHERE id=?", (sid,)).fetchone())

    def update_sense(self, sense_id: int, definition=None, part_of_speech=None, example=None) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT * FROM senses WHERE id=?", (sense_id,)).fetchone()
            if not row:
                raise NotFound("That meaning no longer exists.")
            d = self._text(definition, "meaning", MAX_SENTENCE, required=True) if definition is not None else row["definition"]
            p = self._text(part_of_speech, "part of speech", 40) if part_of_speech is not None else row["part_of_speech"]
            x = self._text(example, "example", MAX_SENTENCE) if example is not None else row["example"]
            origin = "user" if (d != row["definition"]) else row["origin"]
            db.execute(
                "UPDATE senses SET definition=?, part_of_speech=?, example=?, origin=? WHERE id=?", (d, p, x, origin, sense_id)
            )
            return dict(db.execute("SELECT * FROM senses WHERE id=?", (sense_id,)).fetchone())

    def delete_sense(self, sense_id: int) -> None:
        with self.connect() as db:
            if not db.execute("DELETE FROM senses WHERE id=?", (sense_id,)).rowcount:
                raise NotFound("That meaning no longer exists.")

    # -- encounters (capture) -----------------------------------------------------------------

    def save_encounter(
        self,
        *,
        word: str,
        source_id: int,
        sentence: str,
        page: str = "",
        sense: dict | None = None,
        word_id: int | None = None,
        headword: str | None = None,
        phonetic: str = "",
        audio_url: str = "",
        client_id: str | None = None,
    ) -> dict:
        """Save one meeting with a word. Creates the word the first time it is met.

        ``word`` is the form as met in the text. ``word_id`` attaches the encounter to a
        word already saved (the user accepted "same as *ameliorate*?"). ``headword``
        saves a new word under a base form (the dictionary matched "ameliorate").
        ``client_id`` makes a repeated submission (double tap, offline re-sync) return
        the first save instead of saving twice.
        """
        surface = self._text(word, "word", MAX_WORD, required=True, word=True)
        sentence = self._text(sentence, "sentence", MAX_SENTENCE, required=True)
        page = self._text(page, "page", 20)
        client_id = (client_id or "").strip()[:64] or None
        ts = now()
        with self.connect() as db:
            # Take the write lock before reading: two saves of the same new word (or the
            # same client_id) arriving together must not both try to create it.
            db.execute("BEGIN IMMEDIATE")
            if client_id:
                dup = db.execute("SELECT id, word_id FROM encounters WHERE client_id=?", (client_id,)).fetchone()
                if dup:
                    return self._capture_result(db, dup["id"], created_word=False, repeated=True)
            language = self._source_row(db, source_id)["language"]
            created = False
            if word_id is not None:
                if self._word_row(db, word_id)["language"] != language:
                    raise Invalid("Choose a word in the book's language.", "word")
            else:
                hw = self._text(headword, "word", MAX_WORD, required=True, word=True) if headword else surface
                key = word_key(hw)
                row = db.execute("SELECT id FROM words WHERE language=? AND key=?", (language, key)).fetchone()
                if row:
                    word_id = row["id"]
                else:
                    word_id = db.execute(
                        "INSERT INTO words(language,key,fold_key,headword,phonetic,audio_url,created_at,updated_at)"
                        " VALUES (?,?,?,?,?,?,?,?)",
                        (language, key, fold_key(hw, language), hw, self._text(phonetic, "pronunciation", MAX_FIELD), str(audio_url or "")[:500], ts, ts),
                    ).lastrowid
                    created = True
            if not created and (phonetic or audio_url):
                db.execute(
                    "UPDATE words SET phonetic=CASE WHEN phonetic='' THEN ? ELSE phonetic END, "
                    "audio_url=CASE WHEN audio_url='' THEN ? ELSE audio_url END WHERE id=?",
                    (clean_text(phonetic)[:MAX_FIELD], str(audio_url or "")[:500], word_id),
                )
            sense_id = self._sense_from_input(db, word_id, sense)
            headword_now = db.execute("SELECT headword FROM words WHERE id=?", (word_id,)).fetchone()["headword"]
            surface_store = "" if word_key(surface) == word_key(headword_now) and surface == headword_now else surface
            enc_id = db.execute(
                """INSERT INTO encounters(word_id,source_id,page,sentence,surface_form,sense_id,client_id,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (word_id, source_id, page, sentence, surface_store, sense_id, client_id, ts, ts),
            ).lastrowid
            db.execute("UPDATE words SET updated_at=? WHERE id=?", (ts, word_id))
            return self._capture_result(db, enc_id, created_word=created, repeated=False)

    def _capture_result(self, db, encounter_id: int, created_word: bool, repeated: bool) -> dict:
        enc = dict(db.execute("SELECT * FROM encounters WHERE id=?", (encounter_id,)).fetchone())
        word = dict(db.execute("SELECT * FROM words WHERE id=?", (enc["word_id"],)).fetchone())
        previous = [
            dict(r)
            for r in db.execute(
                """SELECT e.id, e.page, e.sentence, e.created_at, s.title AS source_title
                   FROM encounters e JOIN sources s ON s.id=e.source_id
                   WHERE e.word_id=? AND e.id<>? ORDER BY e.created_at ASC, e.id ASC""",
                (enc["word_id"], encounter_id),
            ).fetchall()
        ]
        return {
            "encounter": enc,
            "word": word,
            "created_word": created_word,
            "repeated": repeated,
            "previous_encounters": previous,
            "contains_word": sentence_contains(enc["surface_form"] or word["headword"], enc["sentence"], word["language"]),
        }

    def update_encounter(self, encounter_id: int, **changes) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT * FROM encounters WHERE id=?", (encounter_id,)).fetchone()
            if not row:
                raise NotFound("That entry no longer exists.")
            fields = {}
            if changes.get("sentence") is not None:
                fields["sentence"] = self._text(changes["sentence"], "sentence", MAX_SENTENCE, required=True)
            if changes.get("page") is not None:
                fields["page"] = self._text(changes["page"], "page", 20)
            if changes.get("surface_form") is not None:
                fields["surface_form"] = self._text(changes["surface_form"], "word", MAX_WORD, word=True)
            if changes.get("source_id") is not None:
                self._source_row(db, changes["source_id"])
                fields["source_id"] = changes["source_id"]
            if "sense" in changes:
                fields["sense_id"] = self._sense_from_input(db, row["word_id"], changes["sense"])
            if fields:
                fields["updated_at"] = now()
                db.execute(
                    f"UPDATE encounters SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), encounter_id)
                )
            return dict(db.execute("SELECT * FROM encounters WHERE id=?", (encounter_id,)).fetchone())

    def delete_encounter(self, encounter_id: int) -> dict:
        """Delete one encounter. The last encounter takes its word with it: a word
        without any sentence it was met in has no place in this app."""
        with self.connect() as db:
            row = db.execute("SELECT word_id FROM encounters WHERE id=?", (encounter_id,)).fetchone()
            if not row:
                raise NotFound("That entry no longer exists.")
            db.execute("DELETE FROM encounters WHERE id=?", (encounter_id,))
            gone = db.execute(
                "DELETE FROM words WHERE id=? AND NOT EXISTS (SELECT 1 FROM encounters WHERE word_id=?)",
                (row["word_id"], row["word_id"]),
            ).rowcount
        return {"word_deleted": bool(gone), "word_id": row["word_id"]}

    def recent_encounters(self, source_id: int | None = None, limit: int = 5) -> list[dict]:
        with self.connect() as db:
            rows = db.execute(
                f"""SELECT e.id, e.page, e.sentence, e.created_at, w.id AS word_id, w.headword, s.definition
                    FROM encounters e JOIN words w ON w.id=e.word_id LEFT JOIN senses s ON s.id=e.sense_id
                    {"WHERE e.source_id=?" if source_id else ""}
                    ORDER BY e.created_at DESC, e.id DESC LIMIT ?""",
                ((source_id, limit) if source_id else (limit,)),
            ).fetchall()
        return [dict(r) for r in rows]

    # -- export ---------------------------------------------------------------------------

    def export_rows(self) -> list[dict]:
        """One row per encounter, oldest first: everything needed to rebuild the data."""
        with self.connect() as db:
            rows = db.execute(
                """SELECT w.headword AS word, e.surface_form AS form_in_text, w.phonetic AS pronunciation,
                          COALESCE(s.part_of_speech,'') AS part_of_speech, COALESCE(s.definition,'') AS meaning,
                          COALESCE(s.origin,'') AS meaning_source, e.sentence, src.title AS book,
                          src.author AS author, e.page, e.created_at AS saved_at, w.language AS language,
                          w.review_stage, w.review_revision, w.review_due,
                          (SELECT json_group_array(json_object('mode', g.mode, 'guess', g.guess,
                              'self_grade', g.self_grade, 'correct', g.correct, 'created_at', g.created_at))
                           FROM guesses g WHERE g.encounter_id=e.id) AS guesses
                   FROM encounters e JOIN words w ON w.id=e.word_id JOIN sources src ON src.id=e.source_id
                   LEFT JOIN senses s ON s.id=e.sense_id ORDER BY e.created_at ASC, e.id ASC"""
            ).fetchall()
        return [dict(r) for r in rows]

    def export_all(self) -> dict:
        with self.connect() as db:
            db.execute("BEGIN")  # Keep all exported tables in one read snapshot.
            dump = {t: [dict(r) for r in db.execute(f"SELECT * FROM {t} ORDER BY id")] for t in ("sources", "words", "senses", "encounters", "guesses")}
            dump["schema_version"] = db.execute("PRAGMA user_version").fetchone()[0]
        return dump

    def counts(self) -> dict:
        with self.connect() as db:
            return {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("sources", "words", "encounters")}


def new_client_id() -> str:
    return uuid.uuid4().hex
