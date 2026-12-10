# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0] - 2026-12-10

### Added

- Daily recall with Meaning and Fill the blank modes, using a reader's original sentence, book, page and chosen meaning. Re-encounters prompt for a guess before showing definitions.
- Ten-word review sets, immediate repeat practice for misses and a shared spaced schedule for remembered words.
- Reader-specific review preferences, offline sets, resumable attempts and synchronization with duplicate and conflict checks.
- Urdu word capture and right-to-left review, alongside English and Hindi. CSV and JSON exports include guesses and review state. Existing libraries upgrade in place.

### Fixed

- Offline storage failures preserve the capture form. Signing out clears the reader's sync banner and preserves their queued saves.
- Renames preserve the original word form. Duplicate book edits and cross-language word merges are rejected.
- The Save button stays in place during a tap if a dictionary response arrives.

## [0.1.10.1] - 2026-12-03: Covers come from online only

### Changed
- **Scanning a cover only reads the title and author.** The book's cover always comes
  from the online search (Google Books, then Open Library); "Use my photo as the cover"
  is gone, since a phone photo taken in dim light makes a poor cover. You can still
  photograph a cover yourself from the book's page.

## [0.1.10] - 2026-12-03: Scan a book's cover

### Added
- **Scan the cover to add a book.** "Scan the cover" in the add-book form opens the
  camera; the title and author are read off the cover and looked up on Google Books (if
  the admin added a key) or Open Library, so the form is filled with the book's real
  title and author. Check or correct them, then add the book: nothing is saved until you
  do. If the lookup finds another edition, pick it from "Not this one?".
- With the AI page reader on, the cover is read by Claude (a small photo and a two-line
  answer, so it costs a fraction of a page); otherwise it is read on the device, in the
  book's language. A Hindi title switches the book to Hindi.
- No match, offline, or lookups turned off: the form gets what the photo shows, and
  "Use my photo as the cover" keeps your photo as the book's cover. A photo with no
  readable title says so.

### Fixed
- **"Last signed in" stayed at the first sign-in.** Sign-ins last a year and the date was
  written only when signing in, so the People list never moved for readers who stay
  signed in. It now records use (at most every five minutes) and shows "Last used" with
  the time.
- A cover photo uploaded right after adding a book is no longer replaced by the cover
  the server finds online a moment later.

## [0.1.9.1] - 2026-11-27: Page scans that reach the AI reader

### Fixed
- **Scanning a page with the AI reader failed on phones** with "The AI page reader
  failed (400)" and always fell back to reading on the device. The server trusted the
  photo's label; it now checks what the picture really is (JPEG, PNG or WebP) before
  sending it, and the browser labels the photo with the type it really made.
- A failed AI read now says why (the API's own reason), not only a number.
- Reading a page with the AI reader no longer holds up the server for everyone else
  while Claude answers.

### Added
- **The page number comes from the photo.** Scanning a page fills in Page with the
  number printed on it: the AI reader reports it, and reading on the device looks for a
  lone number or a running header or footer ending in one.

## [0.1.9] - 2026-11-26: Hindi books

### Added
- **A language for each book**, English or Hindi, chosen when you add it and editable
  later. Existing books and words become English. A word belongs to its language, so the
  same letters in two languages stay two words. Meanings are always in English.
- **Hindi words match however they arrive.** Typed, pasted from an e-book or read from a
  photo, a Devanagari word is one word: nukta letters written either way (क़ / क़),
  zero-width joiners and dandas (। ॥) don't matter, vowel signs are kept. Other forms are
  offered, never merged without your OK (*किताबें* → *किताब*, *लड़के* → *लड़का*).
- **Hindi meanings in free mode** from Wiktionary's Hindi sections, cached like English
  ones. Not there, slow or offline? Write your own meaning, as before.
- **Hindi meanings in AI mode:** with the admin's Anthropic key, "Ask AI what it means in
  this sentence" gives one English meaning that fits (Claude Haiku 5.5, thinking off, low
  effort, a one-line answer). Saved with "From AI" beside it.
- **Hindi page photos** are read with Tesseract's Hindi model, bundled with the app (the
  AI reader already read Devanagari). Sentences split at । ॥ ? and the Urdu ۔ ؟.
- **Noto Sans Devanagari** bundled, so Hindi looks the same on every phone; it downloads
  only when a page shows Devanagari.
- The CSV export has a `language` column.

### Fixed
- Devanagari vowel signs were cut off the end of a word (*किताबें* became *किताब*) when
  tapping a word in a photo or tidying a typed one, and highlighting stopped mid-word.

### Changed
- CLAUDE.md and decision 21: the companion covers words met in Hindi and Urdu books.

## [0.1.8] - 2026-11-23: Read page photos with AI (optional)

### Added
- **Optional AI page reader.** The on-device reader garbles many real phone photos of
  books (curved pages, shadows, tilt). When the admin pastes an Anthropic API key under
  More → Reading page photos, "Scan the page" sends the photo to Claude instead and gets
  back clean, whole sentences. Built for minimum cost: Claude Haiku 5.5, no extended
  thinking, a photo shrunk to 1568 px, about $0.0005 a page. Without a key, offline, or
  if the AI reader fails, the phone reads the page itself as before.

### Changed
- The privacy note and README say that, in AI mode only, page photos go to Anthropic.

## [0.1.7] - 2026-11-23: The new icon, for real

### Fixed
- Browsers kept showing the old icon after v0.1.6, because they cache a favicon by its
  address and the address hadn't changed. The icon links now carry the version, so a new
  icon shows as soon as the app updates.

## [0.1.6] - 2026-11-22: New icon and polish

### Added
- **New app icon**: a ribbon bookmark with a spark, on the Night page colour. It stays
  legible as a 16px browser-tab icon, and Android gets a full-bleed "maskable" version
  so its circle crop doesn't clip the bookmark.

### Changed
- **Save stays on screen.** On the save screen the Save button now sits just above the
  tab bar, so after tapping a meaning in a long list you no longer scroll to find it.
- The setup, sign-in, join and password-reset screens no longer show the tabs, which
  led nowhere before signing in.

### Fixed
- Inflected forms the dictionary lists on their own, such as *mollified* ("past tense
  of mollify") or *obdurately* ("in an obdurate manner"), are now offered under their
  base word instead of being saved as separate words. Words with meanings of their own
  (*building*) and irregular forms (*found*) are left alone (#9).
- More → About showed version 0.1.3; it now shows the server's version. Its privacy
  note mentioned "no accounts" and left out that a book's title and author are sent to
  Open Library or Google Books to find its cover.
- The book page listed its sentences under "Words from this book"; it now says
  "Saved sentences".

## [0.1.5] - 2026-11-22: Better covers

### Added
- Covers from **Google Books** first, in the largest size it has, then Open Library.
  Needs a free Google Books API key, which the admin pastes under More → Book covers
  (the key stays on the server and is never shown again). Finds far more books,
  including Indian editions, and still matches when the author is misspelt.
- **Find cover online** on every book (Manage this book), for books added before.

## [0.1.4] - 2026-11-22: Accounts

### Added
- **Accounts, invite only.** The first account is the admin (on a server, creating it
  needs the setup code, `LEXICON_PASSWORD`). The admin invites readers with a link that
  works once for 7 days, and can create password-reset links or remove a reader. Each
  reader has their own shelves and words, kept in their own database.
- Change your password from More; other devices are signed out.
- Daily server backups cover every reader's database.

### Changed
- `LEXICON_PASSWORD` is now the one-time setup code for the admin account, instead of a
  password shared by everyone. Existing books and words move to the admin account.

## [0.1.3] - 2026-11-22: Shelves, covers, in-app camera, reading themes

### Added
- **Shelves:** home is now your shelves (Reading now, Want to read, Finished), with a
  "Continue reading" card one tap from saving a word. Each book has its own page with
  its cover, its shelf, and every word saved from it with the sentence.
- **Book covers:** found once by the server on Open Library (only the title and author
  are sent; `LEXICON_COVERS=off` turns it off), or photographed from your own copy.
  Books without one get a cover drawn from the title.
- **In-app camera:** "Scan the page" opens the camera inside the app; shoot, then tap
  the word. Falls back to the phone's own picker when there's no camera or permission.
- **Reading appearance:** Paper, Sepia or Night page (Auto follows the phone); Literata,
  Atkinson Hyperlegible or the device's own font; three text sizes.

### Changed
- New ribbon-red accent and white Paper theme by default, replacing the cream and sage
  palette.

## [0.1.2] - 2026-11-22: Free hosting

### Added
- One-script setup for a free Oracle Cloud server (or any Ubuntu server): HTTPS at
  `<ip>.sslip.io` with no domain to buy, the password on, automatic deployment of each
  new release, and a daily database backup kept 14 days. Step-by-step guide in
  `docs/deploy.md`.

### Fixed
- Two saves of the same new word arriving at the same moment could collide, and one
  failed until the phone retried it.

## [0.1.1] - 2026-11-22: Photos, calmer colours, password

### Added
- **Photo of the page:** take or pick a photo, tap the word you looked up, and the word
  and its sentence are filled in. If you typed the word first, its sentence is found in
  the photo. Text recognition runs on the device; the photo is never uploaded.
- Optional password (`LEXICON_PASSWORD`) for hosting the app outside a trusted network.
  Each device signs in once. Saves made while signed out wait and sync after sign-in.
- End-to-end tests now run as iPhone Safari, Android Chrome, desktop Chrome, Mac Safari
  and Firefox, on Linux, Windows and macOS. A checklist for real phones is in
  `docs/testing.md`.

### Changed
- Calm "Paper" colours: warm cream page and soft brown-black ink by day, warm charcoal
  at night, following the system setting.
- Fonts: Literata for words and sentences, Atkinson Hyperlegible for the interface,
  bundled with the app.

### Fixed
- The Save button read "Save without a meaning" until a meaning was tapped, which made
  it look as if meanings couldn't be saved. It now always says "Save word", with a hint
  pointing to the meanings.
- Typing the next word straight after a save could be wiped on a slow connection.

## [0.1.0] - 2026-11-22: Recognise

### Added
- Set the book you're reading (title, author) and switch between books.
- Save a word with its page and the exact sentence where you met it. The current book
  and last page are remembered, so a save takes a few seconds.
- Dictionary meanings with part of speech, pronunciation and audio from the free
  Free Dictionary API; pick the meaning that fits your sentence, or write your own.
  Lookups are cached locally; `LEXICON_DICTIONARY=off` disables them.
- Saving a word you already have adds a new encounter and shows where you met it
  before. Capitals, surrounding punctuation, curly quotes, e-book hyphens and invisible
  characters don't create duplicates; other forms (*ameliorated*, *obdurately*) are
  suggested so you can add them to the word you saved.
- Word page with every sentence, book and page, and the meaning chosen for each; book
  page with all its words; search and sort.
- Edit or delete words, sentences, meanings and books; merge two forms of a word. A
  word goes when its last sentence goes; deleting a book says exactly what will be
  removed.
- Export everything as CSV (UTF-8, opens correctly in Excel) or a full JSON backup.
- Phone-first, installable web app. Saves made with no connection wait on the phone and
  sync automatically; a save is never lost silently, and double taps never save twice.
- One-command setup with `pip install . && lexicon-companion` or `docker compose up`.
- Test suite (unit, integration, performance, end-to-end at phone and desktop sizes)
  and CI on Linux, Windows and macOS.

### Fixed (found while testing, before release)
- Tapping Save straight after typing the word did nothing.
- When the dictionary didn't know a word, the cursor jumped out of the sentence box.
- A word capitalised only because it began the sentence was saved with the capital.
- Some pronunciations showed a suffix fragment such as `/-ət/`.

[Unreleased]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.10.1...HEAD
[0.1.10.1]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.10...v0.1.10.1
[0.1.10]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.9.1...v0.1.10
[0.1.9.1]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.9...v0.1.9.1
[0.1.9]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.8...v0.1.9
[0.1.8]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.7...v0.1.8
[0.1.7]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.6...v0.1.7
[0.1.6]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.5...v0.1.6
[0.1.5]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Kishanr7/lexicon-companion/releases/tag/v0.1.0
