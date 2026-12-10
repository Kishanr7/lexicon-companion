# Decisions

Significant technical choices and the reasons for them. Newest last. Each entry says
what was decided, why, and what was given up.

---

## 1. Python + FastAPI + SQLite on the server (v0.1)

**Decision.** A small Python web app (FastAPI, served by uvicorn) storing everything in
one SQLite file.

**Why.**
- *Easy to self-host* (rule 8): one process, one data file, no database server. `pip
  install .` or `docker compose up` and it runs. Back up by copying one file.
- SQLite is in Python's standard library: no native build step on Windows, macOS or a
  Raspberry Pi. It is far faster than this app will ever need (see the 1,000-word
  performance test: every page answers in a few milliseconds).
- Python is the natural home for later steps: speech-to-text (v0.4), language
  processing and AI APIs (v0.3–v0.6) all have first-class Python libraries.
- FastAPI validates request bodies and comes with a test client, which keeps the API
  layer thin and the integration tests fast.

**Given up.** A single-language JavaScript stack. Multi-user hosting at scale (SQLite
handles one person or a household easily, which is the target).

## 2. Plain JavaScript front end, no build step

**Decision.** The UI is one HTML page, one CSS file and one ES-module JavaScript file,
served as static files. No framework, no bundler, no `node_modules`.

**Why.** Self-hosters and contributors need only Python. Nothing to compile, nothing
to keep up to date. The UI has five screens; a framework would add more weight than it
saves. All user and dictionary text is inserted with `textContent` (via a tiny `h()`
helper), never `innerHTML`, so pasted text can't run as code (tested).

**Given up.** Component reuse and type checking a framework/TypeScript would give.
Revisit if the UI grows a lot in v0.3+.

## 3. Data model: sources, words, senses, encounters

```
sources ──< encounters >── words ──< senses
                 └──────────(sense_id)───┘
```

- **sources**: where a word was met. `kind` is `book` today; conversations, emails and
  meetings (v0.5, v0.6) become new kinds, not new tables.
- **words**: one row per word, identified by `key` (cleaned and casefolded, accents
  kept). `headword` is how it's shown. Pronunciation lives here.
- **senses**: meanings the user has kept for a word, copied from the dictionary or
  written by them (`origin`). Copied, so they survive the dictionary changing or going
  offline.
- **encounters**: one meeting with a word: the exact sentence, the page, the form met in
  the text (`ameliorated` for the word *ameliorate*), and the sense that fits *that*
  sentence (rule 4). A word met three times keeps three encounters (rule 2).

**Why meanings sit on encounters.** The same word can mean different things in
different books. Keeping the chosen sense per encounter is what rule 4 asks for, and it
is what the v0.2 "guess before reveal" needs: the guess will be stored against an
encounter and compared with that encounter's sense.

**Designed for later steps without rewrites.** Each future step adds tables that point
at what exists: `guesses (encounter_id, guess, …)` and `reviews (word_id, due_at, …)`
for v0.2; `attempts (word_id, kind = written|spoken, text, feedback, …)` for v0.3–v0.4;
new `sources.kind` values for v0.5–v0.6. The schema is built by numbered migrations
(`PRAGMA user_version`), so an existing database upgrades in place.

**Deleting.** A word exists only because it was met somewhere (rule 1), so deleting the
last encounter of a word deletes the word, and deleting a book deletes its encounters
and any word only met in that book. The UI says exactly what will go before it goes.

## 4. "Same word" = same cleaned key; inflections are *suggested*, never merged silently

**Decision.** `Obdurate`, `obdurate`, `"obdurate,"` and ` obdurate ` are one word:
the key strips surrounding punctuation and whitespace, straightens curly quotes and
odd hyphens, removes soft hyphens and zero-width characters, and casefolds. Accents
count (*résumé* ≠ *resume*), but an accent-free match is offered as a suggestion.

Inflections (*ameliorated*, *obdurately*) are found by simple English suffix rules and
offered to the user: "You saved *ameliorate*. Same word in another form? Yes, add it."
When a new word isn't in the dictionary, its base form is tried and the user can save
under it. Wrongly merged words can be fixed with **Merge**.

**Why.** Automatic lemmatising is wrong often enough (*number* → *numb*) that it would
corrupt the user's list without them noticing. A one-tap suggestion is fast and always
right. No language-model or NLP dependency is needed in free mode (rule 5).

## 5. Dictionary: Free Dictionary API, cached, always optional

**Decision.** Default provider is <https://dictionaryapi.dev> (no key, no account). It
returns part of speech, every sense with examples, phonetics and an audio link.
Successful lookups are cached forever in the local database; "not found" for three
days; errors never. `LEXICON_DICTIONARY=off` disables lookups completely.

**Privacy.** Only the looked-up word is sent: no sentence, book, user or identifier.
Pronunciation audio is fetched by the browser from the dictionary's audio host only
when the user taps Listen. This is stated in the app and the README.

**Failure handling.** Timeouts (3 s connect, 6 s read), network errors and malformed
replies all become an `error` status. The save screen then says so and opens "write
your own meaning"; a word can also be saved with no meaning and given one later.

**Given up.** A bundled offline dictionary (e.g. WordNet): tens of megabytes and less
useful definitions. Could be added later as another provider.

## 6. Offline saving: a client-side outbox with idempotent saves

**Decision.** Every save is first written to an outbox in the browser's `localStorage`,
then sent. If the phone is offline the save waits and is retried when the connection
returns (and every 20 s). A banner shows what is waiting. Each save carries a random
`client_id`; the server stores it with a unique constraint and returns the first save
for a repeat, so double taps, retries and re-syncs never create duplicates. If the
server refuses a queued save (e.g. its book was deleted meanwhile), it stays in the
outbox and is shown under **More** to retry or discard. Nothing is ever dropped
silently.

The half-typed form is also kept in `localStorage`, so going back, switching tabs or
refreshing doesn't lose it.

**Why localStorage, not IndexedDB.** The outbox is small (a few saves), synchronous
access is simpler and well supported, and it works even where service workers don't
(plain-HTTP LAN addresses, see 7).

## 7. Installable PWA; HTTPS is the self-hoster's choice

**Decision.** Web app manifest, icons and a network-first service worker that caches
only the app shell (never data). Browsers allow service workers and home-screen install
only on HTTPS or `localhost`. The app itself serves plain HTTP; the README documents
two simple ways to get HTTPS on a phone (Tailscale `serve`, or Caddy).

**Why.** Bundling certificate management would make setup harder for everyone. Over
plain HTTP on a LAN the app still works fully, including offline saving (decision 6);
only home-screen install and opening with no connection need HTTPS.

## 8. Testing: pytest for everything, Playwright for the real UI

- **Unit**: text cleaning and matching, dictionary parsing and failure modes.
- **Integration**: every v0.1 user story through the HTTP API into SQLite, plus failure
  paths and the edge cases in CLAUDE.md §5.2.
- **End-to-end**: Playwright drives Chromium against a real server, every test at a
  Pixel 7 profile and at desktop size, including offline/online and double taps.
- **Performance**: 1,000 words, each page and a save within 250 ms (actual: 3–12 ms).
- Tests use a fixture dictionary file, so they never touch the network.
- One command: `pytest`. CI runs it on Linux, Windows and macOS with Python 3.10 and
  3.13, and boots the Docker image.

## 9. No sign-in in v0.1 (superseded by 13)

**Decision.** The app has no accounts or password. It listens on `127.0.0.1` by
default; `LEXICON_HOST=0.0.0.0` exposes it to the local network.

**Why.** It is a single-user, self-hosted tool and rule 6 forbids required accounts.
Anyone who can reach the port can read and change the data, so the README says to
expose it only on a trusted network or through a private network such as Tailscale.
An optional access password for servers on the open internet is tracked as an issue.

## 10. Colours and fonts (v0.1.1)

**Decision.** A warm "Paper" palette: cream page (`#F5EFE3`) and soft brown-black ink
(`#2F2A24`) by day, warm charcoal (`#1F1C19`) and warm off-white by night, switching with
the system setting. Literata for words and sentences, Atkinson Hyperlegible for the
interface, both bundled as Latin-subset WOFF2 files (about 98 KB).

**Why.** Studies summarised by Nielsen Norman Group find dark-on-light text reads faster
and more accurately in normal light, with dark mode helping mainly in dim rooms, so both
are kept. Neither uses pure white or black; text contrast is about 12:1 (well above
WCAG AA's 4.5:1) without the glare of 21:1. Literata was designed for long reading on
screens; Atkinson Hyperlegible (Braille Institute) keeps easily confused letters apart.
Bundling, instead of a font service, keeps rule 6: no third party sees the user's visits.

## 11. Photo of the page: on-device text recognition (v0.1.1)

**Decision.** Tesseract.js (Tesseract OCR compiled to WebAssembly, Apache 2.0) bundled in
`static/vendor/tesseract/` and loaded only the first time a photo is used. Only the
SIMD build is included (supported by every current browser, including Safari 16.4+);
older browsers get a clear "type or paste instead" message. Big photos are scaled to
2,000 px before reading. Words hyphenated across a line break are rejoined before
sentences are matched, and the user taps the word in the recognised text.

**Why.** Rules 5 and 6: free, no key, and the photo never leaves the phone. Accuracy on
a flat, well-lit book page is good; curved or dim pages can need a small correction,
which the editable sentence box allows.

**Given up.** About 7 MB in the repository and a one-time download per device. An
optional AI-vision reader (more accurate, needs the user's key and sends the photo to
that provider) can be added later as a second reader behind the same interface.

## 12. Testing on every platform (v0.1.1)

Every end-to-end test runs on Chromium (Android Chrome profile and desktop), WebKit
(iPhone 14 profile and desktop Safari) and Gecko (Firefox), on Linux, Windows and macOS
in CI. Emulation can't stand in for physical phones, so `docs/testing.md` has a short
checklist to run on a real iPhone and Android phone before each release.

## 13. Optional password (v0.1.1, closes #8; replaced by 17)

**Decision.** `LEXICON_PASSWORD` switches on a sign-in for every `/api/` route; the app
shell (no data) stays public so it can show the sign-in screen and work offline. The
session cookie is an HMAC-SHA256 of the password's hash made with a random secret
stored as `secret.key` in the data folder; it is HttpOnly, SameSite=Lax, Secure over
HTTPS, and lasts a year. Five wrong passwords from one address, or thirty overall,
pause sign-in for 15 minutes.

**Why.** Single user, so no accounts or user table (rule 6 forbids required accounts).
Changing the password, or deleting `secret.key`, signs every device out. Without a
password the app behaves exactly as in v0.1.0.

## 14. Shelves and covers (v0.1.3)

**Decision.** Home is the reader's shelves: *Reading now*, *Want to read*, *Finished*
(migration 2 adds `shelf`, `started_at`, `finished_at` and `cover` to `sources`). Words
live inside each book's page, with their sentences. Covers are looked up once, in the
background, by the server on Open Library and stored in `data/covers/`; the phone only
ever loads them from your own server. Uploads are accepted only if their bytes are a
JPEG, PNG or WebP (no SVG, so a cover can't carry script). Without a cover, the app
draws one from the title, with a muted cloth colour picked from a hash of the title.

**Why.** A reader thinks in books first, words second; shelves also give v0.2's reviews a
natural place ("words from books you're reading"). Server-side lookup keeps rule 6: no
third party sees the reader's device.

## 15. The camera inside the app (v0.1.3)

**Decision.** "Scan the page" opens a viewfinder in the page with `getUserMedia` (back
camera) and a shutter; the frame goes straight to text recognition. Without camera
support or permission, it falls back to `<input type=file accept=image/* capture=environment>`,
which on Android and iPhone opens the system camera and returns to the app.

**Why.** Saving a word must not mean leaving the app for the camera app and coming back;
at that point a notes app is quicker (rule 7).

**Testing.** Chromium's fake camera plays a video made from a page image, so the whole
path (permission, viewfinder, shutter, recognition) runs in CI; the fallbacks are tested
on all engines. The real camera on real phones is in the device checklist.

## 16. Reading themes and fonts, chosen by the reader (v0.1.3, replaces 10)

**Decision.** Paper (white), Sepia and Night page themes plus Auto (Paper by day, Night in
the phone's dark mode); Literata (default), Atkinson Hyperlegible or the device's own
font; three text sizes. Stored per device and applied before the first paint. Accent:
a bookmark-ribbon red.

**Why.** Studies don't find one best reading font: in a systematic review of serif vs sans
legibility, 102 readers preferred serif and 98 sans, with no difference in reading time.
What reading apps converge on is *choice*: Kindle offers white, sepia and black pages
and several fonts with a serif default (Bookerly, which isn't licensed for reuse;
Literata is the open equivalent used by Google Play Books). Opinions on sepia are split,
so it's an option, not the default. The earlier cream-and-sage palette was too close to
another of the author's projects.

## 17. Accounts: one database per reader (v0.1.4)

**Decision.** Invite-only accounts. `accounts.sqlite` holds users (scrypt password
hashes), sessions (random tokens stored as SHA-256) and invite/reset links. Each reader's
books, words and covers live in their own `data/users/<id>/` folder with its own SQLite
database, exactly the v0.1 schema. A request's signed-in reader decides which database
the unchanged word and book code talks to.

**Why one database per reader.** No query had to learn about users, so nothing in the
word, book or export code could start leaking between readers; deleting a reader is
deleting a folder; each reader's export and backup stand alone. With a handful of
readers, SQLite files are cheap.

**Why invite-only.** On a small free server, open sign-up invites bots and strangers.
The first account is the admin; on a public server creating it needs the setup code
(`LEXICON_PASSWORD`), so nobody can claim the server first. Password resets use a link
the admin creates, so there's no email service or third party (rule 6).

**Without accounts** (local use, tests) the app is a single reader with no sign-in.

## 18. Google Books for covers, with the admin's own key (v0.1.5)

**Decision.** Covers come from Google Books first (the largest size listed for the book),
then Open Library. Google Books no longer answers anonymous requests, so it needs a free
API key; the admin pastes it under More (stored in `data/google-books.key`, never sent
back to any browser) or sets `LEXICON_GOOGLE_BOOKS_KEY`. Without a key nothing is sent
to Google. Google's tiny "no cover" placeholder images are ignored, and a search with a
misspelt author is retried on the title alone.

**Why.** Open Library misses many books, especially Indian editions; Google Books has
them. Using the admin's own key keeps it optional (rule 5) and the request comes from
the server, never the reader's phone (rule 6).

## 19. Inflections with their own dictionary entry go under the base word (v0.1.6)

Wiktionary, behind the Free Dictionary API, gives many inflected forms an entry whose
only meaning points at the base word ("simple past tense and past participle of
mollify", "In an obdurate manner."). The lookup now follows such an entry to the base
word, but only when **every** meaning points at the same base and the suffix rules
already link the two words. That keeps real words apart: *building* also has a noun
meaning, and *found* points at *find*, which no suffix rule reaches. As before, the
base form is only a suggestion; the reader can untick it and keep the form they met.

The front end no longer carries its own version for About; it shows the version the
server reports, and a test keeps the asset cache-busting strings in step with it.

## 20. An optional AI page reader, built for minimum cost (v0.1.8)

Real phone photos of books defeated Tesseract: pages curve into the spine, light falls
unevenly, lines tilt. Image clean-up helps a little; a vision model reads such pages
almost perfectly. Following rule 5 (free mode needs no AI), the AI reader is off until
the admin saves an Anthropic API key, and the phone falls back to Tesseract whenever the
reader is off, offline or fails, so scanning never depends on it.

- **Server-side, one key.** The key lives on the server like the Google Books key
  (`anthropic.key`, mode 600, never sent back). Every reader on the server can scan with
  it; only the admin can set it. A browser-side key would leak to every reader.
- **Cheapest model that reads print well:** Claude Haiku 5.5 with thinking off and low
  effort, and the browser shrinks the photo to 1568 px JPEG first (the model's working
  size, so nothing useful is lost). About $0.0005 a page. `LEXICON_PAGE_READER_MODEL`
  lets an admin choose a stronger model.
- **Official Anthropic Python SDK** (`anthropic`), not hand-rolled HTTP, for its retries,
  timeouts and typed errors. Each error maps to a plain sentence for the reader.
- **Privacy:** in AI mode the page photo goes to Anthropic; the About note, README and
  this file say so. Nothing else leaves the server.

## 21. Hindi and Urdu books, with English meanings (v0.1.9, scope change)

**Decision.** The product widens from "English words" to the words a reader meets in
their books in English, Hindi (v0.1.9) and Urdu (v0.1.10). Meanings stay in English.
CLAUDE.md §1 says so. Agreed with kish on 2026-11-24.

- **Why.** kish reads Hindi and Urdu books too and meets the same problem there: a word
  looked up, written in the margin, forgotten. The backbone (the word in the sentence
  where it was met) works in any language.
- **The rules don't change.** Every word keeps its sentence, book and page; one word,
  many encounters; free mode works without AI; nothing leaves the server except what
  free mode already sends (the word to a dictionary).
- **A language belongs to the book**, and a word belongs to the language of the book
  where it was first saved. Words are matched only within a language, so the same
  letters in two languages stay two words. Existing books and words become English.
- **Hindi first** because the free on-device reader reads Devanagari; Urdu's Nastaliq
  needs the AI reader and right-to-left layout, so it follows in v0.1.10.
- **Given up:** linking the same spoken word across Hindi and Urdu scripts, and
  romanised spellings. Both are possible later on the same data.


## 22. How Hindi is built (v0.1.9)

- **Uniqueness is `(language, key)`.** SQLite can't change a constraint in place, so
  upgrade 3 rebuilds `words` (foreign keys off while it runs, checked afterwards). The
  alternative, a language prefix inside `key`, would have leaked into search and sorting.
- **The key stays the same function for every script:** NFC (which writes every nukta
  letter one way: U+0958 becomes क + ़), invisible joiners removed, punctuation and dandas
  trimmed, casefold. Word edges are found by Unicode category (letters, digits, marks),
  because Devanagari vowel signs are combining marks, not `\w`.
- **Other forms are suggestions only**, from a short list of Hindi endings (ें, ों, े, ी,
  ियाँ, ता/ती/ते…). The loose suggestion key drops the nukta and reads chandrabindu as
  anusvara; vowel signs stay because they change the word.
- **Wiktionary's REST `page/definition` endpoint** for free Hindi meanings: one request,
  sections keyed by language code, English glosses; HTML is reduced to text. "Plural of X"
  entries lead to the base word, as for English.
- **AI meanings reuse the page reader's key and settings** (Claude Haiku 5.5, thinking off,
  low effort, 120 output tokens) and only on request, so a reader pays only when they ask.
- **Tesseract `hin`** (`4.0.0_best_int`, 1.4 MB, the same source as `eng`) is bundled and
  loaded only when a Hindi book's photo is read. **Noto Sans Devanagari** comes from
  Fontsource's Devanagari subset (about 50 KB a weight) with a `unicode-range`, so English
  readers never download it.

## 23. Scanning a cover fills the form; the reader saves (v0.1.10)

Requested by kish: add a book by photographing its cover.

- **Read, then look up, then let the reader check.** The cover is read (AI reader when the
  admin turned it on, else Tesseract in the book's language), its words are searched on
  Google Books (with the admin's key) then Open Library, and the best match fills the
  title and author fields. Product rule: nothing is saved silently, so the reader always
  taps the button themselves, and other matches are one tap away.
- **A match must share at least half its title words with the cover text.** Catalogue
  search on noisy OCR returns something for almost anything; without this check a blurry
  photo would fill the form with an unrelated book. Words are split by Unicode category
  so Devanagari titles compare correctly.
- **The AI reads only the title and author**, not a transcription: a 1000 px photo and a
  two-line answer (max 200 output tokens), same model and settings as the page reader.
  Cheaper, and catalogue lookups work better on a clean title than on every word on a
  cover.
- **The cover image comes from the existing cover search.** Once the book is added with
  its real title and author, the server's background search (decision on covers) finds
  the cover as for any book. When there's no match, the reader's own photo is offered as
  the cover (ticked by default) and uploaded after the book is created; the background
  search now never replaces a photo that is already there.
- **Two endpoints, no new state:** `POST /api/read-cover` (image in, `{title, author}`
  out; 409 when the AI reader is off) and `POST /api/book-lookup` (`{text}` in, matches
  out; `enabled: false` when `LEXICON_COVERS=off`).
- **Version:** shipped as v0.1.10 at kish's request; Urdu, planned as v0.1.10, moves to
  v0.1.11 (see `docs/plans/multilingual.md`).

## 24. "Last signed in" records use, throttled (v0.1.10)

Sessions last a year, so a sign-in timestamp says almost nothing. `last_seen_at` is now
updated whenever a session cookie is accepted, at most every five minutes, so it costs
one small write per reader per five minutes rather than one per request. Shown as
"Last used" with the time.

## 25. A scanned cover gives only the title and author (v0.1.10.1)

kish: the point of scanning is the title and author; the cover picture should come only
from the online search, because a phone photo in dim light makes a poor cover. So the
"Use my photo as the cover" option from v0.1.10 is removed. With no online match the
book gets the drawn cover (and the background search still tries the title and author);
photographing a cover on purpose stays available on the book's page.


## 26. One recall schedule per word (v0.2.0)

Meaning and Fill the blank practice the same word in a saved encounter. Both modes advance the same schedule so switching modes does not double the workload. New words are immediately due. Sets contain up to ten words, with scheduled words first. Successful recalls advance through 1, 3, 7, 14 and 30 days on the reader's calendar. This fixed sequence is predictable, works without AI and needs little stored state. A miss resets the interval and goes to the back of the current set.

Each guess belongs to an encounter and records the mode, text, time and any subsequent self-grade. Saving the guess before reveal lets the reader compare their own answer with the meaning they chose for that sentence. Attempts and schedule state travel with exports.

The installed app caches the deck and writes each guess or grade to a reader-specific local queue before advancing the card. A client identifier makes retries safe. The server compares the schedule revision and encounter content before applying an attempt, so a stale phone cannot grade an edited card or advance a word twice.
