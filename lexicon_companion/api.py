"""HTTP API and static app. ``create_app`` is the single entry point."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .covers import Covers
from .auth import COOKIE, COOKIE_AGE, OPEN_PATHS, Auth
from .dictionary import Lookup, Provider, lookup_with_inflections, make_provider
from .store import Conflict, Invalid, NotFound, Store
from .text import clean_word, sentence_contains, word_key

STATIC = Path(__file__).parent / "static"


class SourceIn(BaseModel):
    title: str | None = None
    author: str | None = None
    kind: str = "book"
    shelf: str | None = None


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


class LoginIn(BaseModel):
    password: str | None = None


class MergeIn(BaseModel):
    into_word_id: int


_FORMULA_START = ("=", "+", "@", "\t", "\r")


def _csv_safe(value) -> str:
    """Stop spreadsheet apps from running a cell as a formula (CSV injection)."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_START) else text


def create_app(store: Store, dictionary: Provider | str = "free", auth: Auth | None = None,
               covers: Covers | None = None) -> FastAPI:
    provider = make_provider(dictionary) if isinstance(dictionary, str) else dictionary
    app = FastAPI(title="lexicon-companion", version=__version__, docs_url="/api/docs", redoc_url=None)
    app.state.store = store
    app.state.dictionary = provider
    auth = auth or Auth(None)
    covers = covers or Covers(Path(store.path).parent / "covers", "off")
    app.state.covers = covers

    def find_cover(src: dict) -> None:
        if src.get("cover") != "upload":
            covers.fetch_later(src["id"], src["title"], src["author"], lambda sid: store.set_cover(sid, "openlibrary"))

    @app.middleware("http")
    async def require_sign_in(request: Request, call_next):
        path = request.url.path
        if auth.required and path.startswith("/api/") and path not in OPEN_PATHS:
            if not auth.valid(request.cookies.get(COOKIE)):
                return JSONResponse({"error": "Please sign in.", "sign_in": True}, status_code=401)
        return await call_next(request)

    # -- sign in (only when a password is set) ----------------------------------------

    @app.get("/api/ping")
    def ping():
        return {"ok": True}

    @app.get("/api/session")
    def session(request: Request):
        return {"password_required": auth.required, "signed_in": auth.valid(request.cookies.get(COOKIE))}

    @app.post("/api/login")
    def login(body: LoginIn, request: Request):
        if not auth.required:
            return {"signed_in": True}
        ip = request.client.host if request.client else "?"
        if auth.locked(ip):
            return JSONResponse({"error": "Too many wrong passwords. Wait 15 minutes and try again."}, status_code=429)
        if not auth.check_password(body.password or ""):
            auth.failed(ip)
            return JSONResponse({"error": "That password isn't right."}, status_code=401)
        auth.succeeded(ip)
        response = JSONResponse({"signed_in": True})
        response.set_cookie(COOKIE, auth.token(), max_age=COOKIE_AGE, httponly=True, samesite="lax",
                            secure=request.url.scheme == "https", path="/")
        return response

    @app.post("/api/logout")
    def logout():
        response = JSONResponse({"signed_in": False})
        response.delete_cookie(COOKIE, path="/")
        return response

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
        return {"ok": True, "version": __version__, "dictionary": provider.name, **store.counts()}

    # -- books ------------------------------------------------------------------------

    @app.get("/api/sources")
    def list_sources(shelf: str | None = None):
        return store.list_sources(shelf)

    @app.post("/api/sources", status_code=201)
    def create_source(body: SourceIn):
        src = store.create_source(body.title, body.author or "", body.kind, body.shelf or "reading")
        find_cover(src)
        return src

    @app.get("/api/sources/{source_id}")
    def get_source(source_id: int):
        return store.get_source(source_id)

    @app.patch("/api/sources/{source_id}")
    def update_source(source_id: int, body: SourceIn):
        before = store.get_source(source_id)
        src = store.update_source(source_id, body.title, body.author, body.shelf)
        if (src["title"], src["author"]) != (before["title"], before["author"]):
            find_cover(src)
        return src

    @app.get("/api/sources/{source_id}/cover")
    def get_cover(source_id: int):
        store.get_source(source_id)
        path = covers.path(source_id)
        if not path:
            raise NotFound("This book has no cover picture.")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=604800"})

    @app.put("/api/sources/{source_id}/cover")
    async def put_cover(source_id: int, request: Request):
        store.get_source(source_id)
        try:
            covers.save(source_id, await request.body())
        except ValueError as exc:
            raise Invalid(str(exc), "cover")
        store.set_cover(source_id, "upload")
        return store.get_source(source_id)

    @app.delete("/api/sources/{source_id}/cover")
    def delete_cover(source_id: int):
        store.get_source(source_id)
        covers.remove(source_id)
        store.set_cover(source_id, "")
        return store.get_source(source_id)

    @app.get("/api/sources/{source_id}/delete-preview")
    def delete_preview(source_id: int):
        return store.source_delete_preview(source_id)

    @app.delete("/api/sources/{source_id}")
    def delete_source(source_id: int):
        result = store.delete_source(source_id)
        covers.remove(source_id)
        return result

    @app.get("/api/current-source")
    def get_current():
        return {"source": store.get_current_source()}

    @app.put("/api/current-source")
    def set_current(body: CurrentIn):
        return {"source": store.set_current_source(body.source_id)}

    # -- lookup (the first step of saving a word) ------------------------------------------

    @app.get("/api/lookup")
    def lookup(word: str = Query(""), sentence: str = Query("")):
        shown = clean_word(word)
        key = word_key(word)
        if not key:
            raise Invalid("Please enter the word.", "word")
        if len(key) > 100:
            raise Invalid("The word is too long (at most 100 characters).", "word")
        cached = store.cache_get(key, provider.name)
        if cached is not None:
            result = Lookup.from_dict(cached)
        else:
            result = lookup_with_inflections(provider, shown)
            store.cache_put(key, provider.name, result.to_dict())
        # Save new words the way the dictionary spells them: "Ameliorated" at the start
        # of a sentence is stored as "ameliorated", while "Byzantine" keeps its capital.
        headword = shown
        if result.status == "ok":
            headword = next((e.headword for e in result.entries if word_key(e.headword) == key), shown)
        return {
            "word": shown,
            "key": key,
            "headword": headword,
            "existing": store.find_word(shown),
            "similar": store.similar_words(shown),
            "dictionary": result.to_dict(),
            "contains_word": sentence_contains(shown, sentence) if sentence.strip() else None,
        }

    # -- encounters -------------------------------------------------------------------------

    @app.post("/api/encounters")
    def save_encounter(body: EncounterIn, response: Response):
        if body.source_id is None:
            raise Invalid("Choose the book you are reading first.", "source_id")
        result = store.save_encounter(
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
        return store.update_encounter(encounter_id, **changes)

    @app.delete("/api/encounters/{encounter_id}")
    def delete_encounter(encounter_id: int):
        return store.delete_encounter(encounter_id)

    @app.get("/api/recent")
    def recent(source_id: int | None = None, limit: int = Query(5, ge=1, le=50)):
        return store.recent_encounters(source_id, limit)

    # -- words and meanings --------------------------------------------------------------------

    @app.get("/api/words")
    def list_words(q: str = "", source_id: int | None = None, sort: str = "recent"):
        return store.list_words(q.strip(), source_id, sort)

    @app.get("/api/words/{word_id}")
    def get_word(word_id: int):
        return store.get_word(word_id)

    @app.patch("/api/words/{word_id}")
    def update_word(word_id: int, body: WordPatch):
        return store.update_word(word_id, body.headword, body.phonetic)

    @app.post("/api/words/{word_id}/merge")
    def merge_word(word_id: int, body: MergeIn):
        return store.merge_words(word_id, body.into_word_id)

    @app.delete("/api/words/{word_id}")
    def delete_word(word_id: int):
        return store.delete_word(word_id)

    @app.post("/api/words/{word_id}/senses", status_code=201)
    def add_sense(word_id: int, body: SenseIn):
        return store.add_sense(word_id, body.model_dump())

    @app.patch("/api/senses/{sense_id}")
    def update_sense(sense_id: int, body: SenseIn):
        return store.update_sense(sense_id, body.definition, body.part_of_speech, body.example)

    @app.delete("/api/senses/{sense_id}", status_code=204)
    def delete_sense(sense_id: int):
        store.delete_sense(sense_id)
        return Response(status_code=204)

    # -- export -----------------------------------------------------------------------------

    def _stamp() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    @app.get("/api/export.csv")
    def export_csv():
        rows = store.export_rows()
        columns = ["word", "form_in_text", "pronunciation", "part_of_speech", "meaning", "meaning_source",
                   "sentence", "book", "author", "page", "saved_at"]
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
            json.dumps(store.export_all(), ensure_ascii=False, indent=2),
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
