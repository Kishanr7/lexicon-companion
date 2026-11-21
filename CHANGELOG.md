# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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

[Unreleased]: https://github.com/Kishanr7/lexicon-companion/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Kishanr7/lexicon-companion/releases/tag/v0.1.0
