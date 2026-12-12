"""HTTP API and static app. ``create_app`` is the single entry point."""

from __future__ import annotations

import csv
import os
import io
import json
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from typing import Literal
from pydantic import BaseModel, Field

from . import __version__
from .covers import Covers, MAX_BYTES as COVER_LIMIT
import contextvars
import shutil
import sqlite3

from .accounts import COOKIE, SESSION_DAYS, Accounts
from .dictionary import Lookup, Provider, lookup_with_inflections, make_hindi_provider, make_provider
from .pagereader import PageReader, PageReaderError, MAX_BYTES as SCAN_LIMIT
from .store import Conflict, Invalid, NotFound, Store
from .text import LANGUAGES, clean_text, clean_word, sentence_contains, word_key

STATIC = Path(__file__).parent / "static"


class LookupIn(BaseModel):
    word: str = ""
    sentence: str = ""
    language: str = "en"


class BookLookupIn(BaseModel):
    text: str = ""


class SourceIn(BaseModel):
    title: str | None = None
    author: str | None = None
    kind: str = "book"
    shelf: str | None = None
    language: str | None = None


class CurrentIn(BaseModel):
    source_id: int | None = None


class SenseIn(BaseModel):
    sense_id: int | None = None
    part_of_speech: str | None = ""
    definition: str | None = None
    example: str | None = ""
    origin: str | None = "dictionary"


class EncounterIn(BaseModel):
    word: str | None = None
    source_id: int | None = None
    sentence: str | None = None
    page: str | int | None = ""
    sense: SenseIn | None = None
    word_id: int | None = None
    headword: str | None = None
    phonetic: str | None = ""
    audio_url: str | None = ""
    client_id: str | None = None


class EncounterPatch(BaseModel):
    sentence: str | None = None
    page: str | int | None = None
    surface_form: str | None = None
    source_id: int | None = None
    sense: SenseIn | None = None
    clear_sense: bool = False


class WordPatch(BaseModel):
    headword: str | None = None
    phonetic: str | None = None


class AIMeaningIn(BaseModel):
    word: str | None = None
    sentence: str | None = None
    language: str = "hi"


class GuessIn(BaseModel):
    encounter_id: int
    client_id: str = Field(min_length=1, max_length=64)
    context: str
    revision: int
    mode: Literal["meaning", "cloze", "re-encounter"]
    guess: str
    unknown: bool = False


class ReviewPreference(BaseModel):
    mode: Literal["meaning", "cloze"]


class ReviewIn(BaseModel):
    client_id: str = Field(min_length=1, max_length=64)
    day: date
    revision: int
    remembered: bool


class MergeIn(BaseModel):
    into_word_id: int


_FORMULA_START = ("=", "+", "@", "\t", "\r")


def _csv_safe(value) -> str:
    """Stop spreadsheet apps from running a cell as a formula (CSV injection)."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_START) else text


class LoginIn(BaseModel):
    username: str | None = None
    password: str | None = None
    code: str | None = None


class PasswordIn(BaseModel):
    current: str | None = None
    new: str | None = None


class CoverSettingsIn(BaseModel):
    google_books_key: str | None = None


class ReaderSettingsIn(BaseModel):
    anthropic_key: str | None = None


class InviteIn(BaseModel):
    kind: str = "join"
    user_id: int | None = None


OPEN_PATHS = ("/api/ping", "/api/session", "/api/login", "/api/logout", "/api/setup", "/api/join",
              "/api/reset", "/api/invite-check")


def create_app(store: Store | None = None, dictionary: Provider | str = "free",
               accounts: Accounts | None = None, covers: Covers | None = None,
               page_reader: PageReader | None = None, hindi_dictionary: Provider | str | None = None) -> FastAPI:
    """One user (``store``, no sign-in: local use and tests) or many (``accounts``).

    ``hindi_dictionary`` defaults to Wiktionary when ``dictionary`` is the free one, and
    to off otherwise, so tests and offline setups never reach the network by surprise."""
    provider = make_provider(dictionary) if isinstance(dictionary, str) else dictionary
    if hindi_dictionary is None:
        hindi_dictionary = "wiktionary" if dictionary == "free" else "off"
    hindi = make_hindi_provider(hindi_dictionary) if isinstance(hindi_dictionary, str) else hindi_dictionary
    providers = {"en": provider, "hi": hindi, "ur": make_provider("off")}
    app = FastAPI(title="lexicon-companion", version=__version__, docs_url="/api/docs", redoc_url=None)
    app.state.dictionary = provider
    app.state.accounts = accounts
    template = covers or Covers(Path(store.path).parent / "covers" if store else Path("."), "off")
    key_dir = accounts.path.parent if accounts else Path(store.path).parent
    key_file = key_dir / "google-books.key"
    reader = page_reader or PageReader(key_dir / "anthropic.key")
    app.state.page_reader = reader

    def google_key():
        """Set by the admin under More, or LEXICON_GOOGLE_BOOKS_KEY on the server."""
        try:
            return key_file.read_text().strip() or None
        except OSError:
            return os.environ.get("LEXICON_GOOGLE_BOOKS_KEY") or None

    template.google_key = google_key
    if store is not None:
        app.state.store = store
        app.state.covers = covers or Covers(Path(store.path).parent / "covers", "off")

    # The signed-in person's own database and covers, set for each request.
    current_store: contextvars.ContextVar[Store] = contextvars.ContextVar("store")
    current_covers: contextvars.ContextVar[Covers] = contextvars.ContextVar("covers")
    stores: dict[int, tuple[Store, Covers]] = {}

    def S() -> Store:
        return current_store.get()

    def C() -> Covers:
        return current_covers.get()

    def user_space(user_id: int) -> tuple[Store, Covers]:
        if user_id not in stores:
            folder = accounts.user_dir(user_id)
            stores[user_id] = (Store(folder / "lexicon.sqlite"),
                               Covers(folder / "covers", template.provider, template.client, google_key))
        return stores[user_id]

    def find_cover(src: dict) -> None:
        if src.get("cover") != "upload":
            st = S()
            C().fetch_later(src["id"], src["title"], src["author"], lambda sid: st.set_cover(sid, "openlibrary"))

    def ip_of(request: Request) -> str:
        return request.client.host if request.client else "?"

    @app.middleware("http")
    async def resolve_user(request: Request, call_next):
        path = request.url.path
        if accounts is None:
            current_store.set(app.state.store)
            current_covers.set(app.state.covers)
        elif path.startswith("/api/") and not path.startswith(OPEN_PATHS):
            user = accounts.user_for(request.cookies.get(COOKIE))
            if not user:
                return JSONResponse({"error": "Please sign in.", "sign_in": True}, status_code=401)
            reader = request.headers.get("X-Lexicon-Reader")
            if reader and unquote(reader) != user["reader_key"]:
                return JSONResponse({"error": "Sign in as the reader who saved this.", "sign_in": True}, status_code=401)
            request.state.user = user
            st, cv = user_space(user["id"])
            current_store.set(st)
            current_covers.set(cv)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'; base-uri 'self'; object-src 'none'"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    # -- accounts -------------------------------------------------------------------------

    def signed_in(request: Request, user: dict) -> JSONResponse:
        response = JSONResponse({"user": user})
        response.set_cookie(COOKIE, accounts.new_session(user["id"]), max_age=SESSION_DAYS * 86400, httponly=True,
                            samesite="lax", secure=request.url.scheme == "https", path="/")
        return response

    def admin(request: Request) -> dict:
        user = request.state.user
        if not user["is_admin"]:
            raise NotFound("Only the admin can do that.")
        return user

    def adopt_single_user_data(user_id: int) -> None:
        """Move a pre-accounts database (data/lexicon.sqlite) to the first admin."""
        legacy = accounts.path.parent / "lexicon.sqlite"
        target = accounts.user_dir(user_id)
        if not legacy.exists() or (target / "lexicon.sqlite").exists():
            return
        target.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(legacy)
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.close()
        shutil.move(str(legacy), target / "lexicon.sqlite")
        for extra in ("-wal", "-shm"):
            (legacy.parent / f"lexicon.sqlite{extra}").unlink(missing_ok=True)
        if (legacy.parent / "covers").exists():
            shutil.move(str(legacy.parent / "covers"), target / "covers")

    @app.get("/api/ping")
    def ping():
        return {"ok": True}

    @app.get("/api/session")
    def session(request: Request):
        if accounts is None:
            return {"accounts": False, "user": None, "setup_needed": False, "page_reader": app.state.page_reader.enabled}
        return {"accounts": True, "user": accounts.user_for(request.cookies.get(COOKIE)),
                "setup_needed": accounts.count() == 0, "setup_code_required": bool(accounts.setup_code),
                "page_reader": app.state.page_reader.enabled}

    if accounts is not None:
        @app.post("/api/setup")
        def setup(body: LoginIn, request: Request):
            user = accounts.setup(body.username, body.password, body.code, ip_of(request))
            adopt_single_user_data(user["id"])
            return signed_in(request, user)

        @app.post("/api/login")
        def login(body: LoginIn, request: Request):
            return signed_in(request, accounts.sign_in(body.username, body.password, ip_of(request)))

        @app.post("/api/logout")
        def logout(request: Request):
            accounts.end_session(request.cookies.get(COOKIE))
            response = JSONResponse({"user": None})
            response.delete_cookie(COOKIE, path="/")
            return response

        @app.get("/api/invite-check")
        def invite_check(code: str = "", kind: str = "join"):
            return accounts.check_invite(code, kind)

        @app.post("/api/join")
        def join(body: LoginIn, request: Request):
            return signed_in(request, accounts.join(body.code, body.username, body.password))

        @app.post("/api/reset")
        def reset(body: LoginIn, request: Request):
            return signed_in(request, accounts.reset(body.code, body.password))

        @app.post("/api/account/password")
        def change_password(body: PasswordIn, request: Request):
            user = request.state.user
            accounts.change_password(user["id"], body.current, body.new)
            return signed_in(request, user)  # other devices are signed out; this one stays in

        @app.get("/api/users")
        def users(request: Request):
            admin(request)
            return accounts.list()

        @app.post("/api/invites", status_code=201)
        def invite(body: InviteIn, request: Request):
            me = admin(request)
            return {"code": accounts.new_invite(me["id"], body.kind, body.user_id), "kind": body.kind}

        @app.delete("/api/users/{user_id}")
        def remove_user(user_id: int, request: Request):
            me = admin(request)
            if user_id == me["id"]:
                raise Invalid("You can't remove your own admin account.")
            accounts.delete(user_id)
            stores.pop(user_id, None)
            shutil.rmtree(accounts.user_dir(user_id), ignore_errors=True)
            return {"deleted": True}

    @app.exception_handler(NotFound)
    async def _nf(_: Request, exc: NotFound):
        return JSONResponse({"error": str(exc)}, status_code=404)

    @app.exception_handler(Invalid)
    async def _inv(_: Request, exc: Invalid):
        return JSONResponse({"error": str(exc), "field": exc.field}, status_code=422)

    @app.exception_handler(Conflict)
    async def _conf(_: Request, exc: Conflict):
        return JSONResponse({"error": str(exc), **exc.details}, status_code=409)

    # -- health -----------------------------------------------------------------------

    @app.get("/api/health")
    def health():
        return {"ok": True, "version": __version__, "dictionary": provider.name, **S().counts()}

    # -- books ------------------------------------------------------------------------

    @app.get("/api/sources")
    def list_sources(shelf: str | None = None):
        return S().list_sources(shelf)

    @app.post("/api/sources", status_code=201)
    def create_source(body: SourceIn):
        src = S().create_source(body.title, body.author or "", body.kind, body.shelf or "reading", body.language or "en")
        find_cover(src)
        return src

    @app.get("/api/sources/{source_id}")
    def get_source(source_id: int):
        return S().get_source(source_id)

    @app.patch("/api/sources/{source_id}")
    def update_source(source_id: int, body: SourceIn):
        before = S().get_source(source_id)
        src = S().update_source(source_id, body.title, body.author, body.shelf, body.language)
        if (src["title"], src["author"]) != (before["title"], before["author"]):
            find_cover(src)
        return src

    @app.post("/api/sources/{source_id}/cover/find")
    def find_cover_now(source_id: int):
        src = S().get_source(source_id)
        data = C().find(src["title"], src["author"]) if C().enabled else None
        if not data:
            return {"found": False, "source": src}
        C().save(source_id, data)
        S().set_cover(source_id, "online")
        return {"found": True, "source": S().get_source(source_id)}

    @app.post("/api/book-lookup")
    def book_lookup(body: BookLookupIn):
        """Find the real title and author for the text read off a cover. Nothing is saved:
        the reader checks the filled-in form first."""
        if not C().enabled:
            return {"enabled": False, "matches": []}
        return {"enabled": True, "matches": C().lookup(body.text[:2000])}

    @app.get("/api/cover-settings")
    def cover_settings(request: Request):
        if accounts is not None and not request.state.user["is_admin"]:
            raise NotFound("Only the admin can do that.")
        return {"enabled": template.enabled, "google_books_key_set": bool(google_key())}

    @app.put("/api/cover-settings")
    def set_cover_settings(body: CoverSettingsIn, request: Request):
        if accounts is not None and not request.state.user["is_admin"]:
            raise NotFound("Only the admin can do that.")
        key = (body.google_books_key or "").strip()
        if key and (len(key) > 100 or not key.replace("-", "").replace("_", "").isalnum()):
            raise Invalid("That doesn't look like a Google API key.", "google_books_key")
        if key:
            key_file.write_text(key)
            key_file.chmod(0o600)
        else:
            key_file.unlink(missing_ok=True)
        return {"enabled": template.enabled, "google_books_key_set": bool(google_key())}

    # -- optional AI page reader (photo of a page -> text) ----------------------------------

    @app.get("/api/reader-settings")
    def reader_settings(request: Request):
        if accounts is not None and not request.state.user["is_admin"]:
            raise NotFound("Only the admin can do that.")
        return {"anthropic_key_set": app.state.page_reader.enabled, "model": app.state.page_reader.model}

    @app.put("/api/reader-settings")
    def set_reader_settings(body: ReaderSettingsIn, request: Request):
        if accounts is not None and not request.state.user["is_admin"]:
            raise NotFound("Only the admin can do that.")
        try:
            app.state.page_reader.save_key(body.anthropic_key or "")
        except ValueError as exc:
            raise Invalid(str(exc), "anthropic_key")
        return {"anthropic_key_set": app.state.page_reader.enabled, "model": app.state.page_reader.model}

    async def image_body(request: Request, limit: int) -> bytes | JSONResponse:
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > limit:
                return JSONResponse({"error": "Choose an image no larger than 5 MiB."}, status_code=413)
            data.extend(chunk)
        return bytes(data)

    def ai_limit():
        limit = int(os.environ.get("LEXICON_AI_DAILY_LIMIT", "50"))
        if not S().reserve_ai_call(datetime.now(timezone.utc).date(), limit):
            return JSONResponse({"error": "Daily AI limit reached. Try again after midnight UTC."}, status_code=429)

    async def scan_body(request: Request):
        image = await image_body(request, SCAN_LIMIT)
        if isinstance(image, JSONResponse):
            return image
        return await run_in_threadpool(ai_limit) or image

    @app.post("/api/read-page")
    async def read_page(request: Request):
        if not app.state.page_reader.enabled:
            return JSONResponse({"error": "The AI page reader is off.", "reader": "off"}, status_code=409)
        image = await scan_body(request)
        if isinstance(image, JSONResponse):
            return image
        media_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        try:
            # The Claude call takes seconds: run it in a worker thread so the server
            # keeps answering everyone else meanwhile.
            read = await run_in_threadpool(app.state.page_reader.read_page, image, media_type)
        except PageReaderError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)
        return {**read, "model": app.state.page_reader.model}

    @app.post("/api/read-cover")
    async def read_cover(request: Request):
        if not app.state.page_reader.enabled:
            return JSONResponse({"error": "The AI page reader is off.", "reader": "off"}, status_code=409)
        image = await scan_body(request)
        if isinstance(image, JSONResponse):
            return image
        try:
            return await run_in_threadpool(app.state.page_reader.read_cover, image)
        except PageReaderError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)

    @app.get("/api/sources/{source_id}/cover")
    def get_cover(source_id: int):
        S().get_source(source_id)
        path = C().path(source_id)
        if not path:
            raise NotFound("This book has no cover picture.")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=604800"})

    @app.put("/api/sources/{source_id}/cover")
    async def put_cover(source_id: int, request: Request):
        S().get_source(source_id)
        image = await image_body(request, COVER_LIMIT)
        if isinstance(image, JSONResponse):
            return image
        try:
            C().save(source_id, image)
        except ValueError as exc:
            raise Invalid(str(exc), "cover")
        S().set_cover(source_id, "upload")
        return S().get_source(source_id)

    @app.delete("/api/sources/{source_id}/cover")
    def delete_cover(source_id: int):
        S().get_source(source_id)
        C().remove(source_id)
        S().set_cover(source_id, "")
        return S().get_source(source_id)

    @app.get("/api/sources/{source_id}/delete-preview")
    def delete_preview(source_id: int):
        return S().source_delete_preview(source_id)

    @app.delete("/api/sources/{source_id}")
    def delete_source(source_id: int):
        result = S().delete_source(source_id)
        C().remove(source_id)
        return result

    @app.get("/api/current-source")
    def get_current():
        return {"source": S().get_current_source()}

    @app.put("/api/current-source")
    def set_current(body: CurrentIn):
        return {"source": S().set_current_source(body.source_id)}

    # -- lookup (the first step of saving a word) ------------------------------------------

    @app.post("/api/lookup")
    def lookup_sentence(body: LookupIn):
        return lookup(body.word, body.sentence, body.language)

    @app.get("/api/lookup")
    def lookup(word: str = Query(""), sentence: str = Query(""), language: str = Query("en")):
        shown = clean_word(word)
        key = word_key(word)
        if not key:
            raise Invalid("Please enter the word.", "word")
        if len(key) > 100:
            raise Invalid("The word is too long (at most 100 characters).", "word")
        if language not in LANGUAGES:
            raise Invalid("Unknown language.", "language")
        source = providers[language]
        term = key if language == "en" else f"{language}:{key}"  # one cache, keyed by language
        cached = S().cache_get(term, source.name)
        if cached is not None:
            result = Lookup.from_dict(cached)
        else:
            result = lookup_with_inflections(source, shown, language)
            S().cache_put(term, source.name, result.to_dict())
        # Save new words the way the dictionary spells them: "Ameliorated" at the start
        # of a sentence is stored as "ameliorated", while "Byzantine" keeps its capital.
        headword = shown
        if result.status == "ok":
            headword = next((e.headword for e in result.entries if word_key(e.headword) == key), shown)
        similar = S().similar_words(shown, language=language)
        if result.matched and word_key(result.matched) != key:
            matched = S().previous_card(result.matched, language)
            if matched:
                similar = [{"id": matched["id"], "headword": matched["headword"]},
                           *(item for item in similar if item["id"] != matched["id"])]
        return {
            "word": shown,
            "key": key,
            "headword": headword,
            "language": language,
            "existing": S().find_word(shown, language),
            "previous": S().previous_card(shown, language),
            "similar": similar,
            "similar_previous": S().previous_card(similar[0]["headword"], language) if similar else None,
            "dictionary": result.to_dict(),
            "contains_word": sentence_contains(shown, sentence, language) if sentence.strip() else None,
        }

    @app.post("/api/ai-meaning")
    def ai_meaning(body: AIMeaningIn):
        """The English meaning that fits the sentence, from Claude (AI mode only)."""
        if not app.state.page_reader.enabled:
            return JSONResponse({"error": "AI meanings are off.", "reader": "off"}, status_code=409)
        word, sentence = clean_word(body.word), clean_text(body.sentence)
        if not word or len(word) > 100:
            raise Invalid("Please enter the word.", "word")
        if not sentence:
            raise Invalid("Add the sentence first: the meaning depends on it.", "sentence")
        if body.language not in LANGUAGES:
            raise Invalid("Unknown language.", "language")
        if limited := ai_limit():
            return limited
        try:
            sense = app.state.page_reader.meaning(word, sentence[:2000], body.language)
        except PageReaderError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)
        return {"sense": {**sense, "origin": "ai"}, "model": app.state.page_reader.model}

    # -- encounters -------------------------------------------------------------------------

    @app.post("/api/encounters")
    def save_encounter(body: EncounterIn, response: Response):
        if body.source_id is None:
            raise Invalid("Choose the book you are reading first.", "source_id")
        result = S().save_encounter(
            word=body.word or "",
            source_id=body.source_id,
            sentence=body.sentence or "",
            page=str(body.page if body.page is not None else ""),
            sense=body.sense.model_dump() if body.sense and (body.sense.sense_id or body.sense.definition) else None,
            word_id=body.word_id,
            headword=body.headword,
            phonetic=body.phonetic or "",
            audio_url=body.audio_url or "",
            client_id=body.client_id,
        )
        result["review_card"] = S().review_card(result["encounter"]["id"])
        response.status_code = 200 if result["repeated"] else 201
        return result

    @app.patch("/api/encounters/{encounter_id}")
    def update_encounter(encounter_id: int, body: EncounterPatch):
        changes = body.model_dump(exclude={"sense", "clear_sense"}, exclude_none=True)
        if "page" in changes:
            changes["page"] = str(changes["page"])
        if body.clear_sense:
            changes["sense"] = None
        elif body.sense is not None:
            changes["sense"] = body.sense.model_dump()
        return S().update_encounter(encounter_id, **changes)

    @app.delete("/api/encounters/{encounter_id}")
    def delete_encounter(encounter_id: int):
        return S().delete_encounter(encounter_id)

    @app.get("/api/recent")
    def recent(source_id: int | None = None, limit: int = Query(5, ge=1, le=50)):
        return S().recent_encounters(source_id, limit)

    # -- words and meanings --------------------------------------------------------------------

    @app.get("/api/review")
    def review(day: date):
        return S().review_cards(day)

    @app.get("/api/review/preference")
    def get_review_mode():
        return {"mode": S().review_mode()}

    @app.put("/api/review/preference")
    def set_review_mode(body: ReviewPreference):
        return {"mode": S().review_mode(body.mode)}

    @app.get("/api/review/previous")
    def previous_review(word: str, language: str = "en"):
        return S().previous_card(word, language)

    @app.get("/api/review/encounters/{encounter_id}")
    def review_context(encounter_id: int):
        return S().review_card(encounter_id)

    @app.post("/api/review/{word_id}/guesses")
    def record_guess(word_id: int, body: GuessIn):
        return S().record_guess(word_id, **body.model_dump())

    @app.post("/api/review/{word_id}")
    def grade_review(word_id: int, body: ReviewIn):
        return S().grade_review(word_id, body.day, body.revision, body.remembered, body.client_id)

    @app.get("/api/words")
    def list_words(q: str = "", source_id: int | None = None, sort: str = "recent"):
        return S().list_words(q.strip(), source_id, sort)

    @app.get("/api/words/{word_id}")
    def get_word(word_id: int):
        return S().get_word(word_id)

    @app.patch("/api/words/{word_id}")
    def update_word(word_id: int, body: WordPatch):
        return S().update_word(word_id, body.headword, body.phonetic)

    @app.post("/api/words/{word_id}/merge")
    def merge_word(word_id: int, body: MergeIn):
        return S().merge_words(word_id, body.into_word_id)

    @app.delete("/api/words/{word_id}")
    def delete_word(word_id: int):
        return S().delete_word(word_id)

    @app.post("/api/words/{word_id}/senses", status_code=201)
    def add_sense(word_id: int, body: SenseIn):
        return S().add_sense(word_id, body.model_dump())

    @app.patch("/api/senses/{sense_id}")
    def update_sense(sense_id: int, body: SenseIn):
        return S().update_sense(sense_id, body.definition, body.part_of_speech, body.example)

    @app.delete("/api/senses/{sense_id}", status_code=204)
    def delete_sense(sense_id: int):
        S().delete_sense(sense_id)
        return Response(status_code=204)

    # -- export -----------------------------------------------------------------------------

    def _stamp() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    @app.get("/api/export.csv")
    def export_csv():
        rows = S().export_rows()
        columns = ["word", "form_in_text", "pronunciation", "part_of_speech", "meaning", "meaning_source",
                   "sentence", "book", "author", "page", "saved_at", "review_stage", "review_revision", "review_due", "guesses", "language"]
        buf = io.StringIO()
        writer = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
        writer.writerow(columns)
        for r in rows:
            writer.writerow([_csv_safe(r[c]) for c in columns])
        # UTF-8 with a byte-order mark so Excel shows accents and curly quotes correctly.
        return Response(
            "﻿" + buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="lexicon-export-{_stamp()}.csv"'},
        )

    @app.get("/api/export.json")
    def export_json():
        return Response(
            json.dumps(S().export_all(), ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="lexicon-export-{_stamp()}.json"'},
        )

    # -- the app itself ---------------------------------------------------------------------

    no_cache = {"Cache-Control": "no-cache"}

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html", headers=no_cache)

    @app.get("/sw.js", include_in_schema=False)
    def service_worker():
        return FileResponse(STATIC / "sw.js", media_type="text/javascript", headers=no_cache)

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest():
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json", headers=no_cache)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
