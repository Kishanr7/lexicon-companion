# lexicon-companion

**A self-hosted English companion built on the words you meet in your own books.**

Most vocabulary apps hand you someone else's word list. This one starts from *your*
reading. When you meet a word you don't know, you save it with **the exact sentence,
book and page** where you met it, and keep **the meaning that fits that sentence**.
Meet it again in another chapter or another book, and it becomes a new encounter of the
same word, so you can see every place it has turned up.

What makes it different:

- **Every word keeps its sentences.** Not just a definition: each time you met it, in
  which book, on which page, and what it meant there.
- **Guess before you look.** When you meet a saved word again, the app asks
  what you think it means *before* showing the meaning. That one step of trying to
  recall is what makes words stick.
- **From reading to speaking.** The same words then move on to writing your own
  sentences, saying them aloud, and using them in conversation (see the
  [roadmap](#roadmap)).
- **Yours.** Runs on your own computer or server. Invite your readers, keep separate libraries, and export
  everything at any time. Free; AI features are optional and use your own key.

<p>
  <img src="docs/media/shelves.png" width="240" alt="Your shelves: a Continue reading card with a Save a word button, then Reading now, Want to read and Finished shelves with book covers">
  <img src="docs/media/book.png" width="240" alt="A book's page: its cover and shelf, a Save a word button, and every word saved from it with the sentence">
  <img src="docs/media/save.png" width="240" alt="Saving a word: the word found in a scanned page, the sentence filled in, and the meanings to pick from">
</p>

## What it does

- **Shelves:** books you're reading, want to read and have finished, with their covers.
  Each book has its own page with every word you saved from it.
- Save a word in about ten seconds, one-handed: word, page, and the sentence (typed or
  pasted). The page is remembered for the next word.
- **Or scan the page** with the camera, right inside the app, and tap the word you
  looked up: the sentence is filled in for you. The text is read on your phone itself;
  the photo never leaves it.
- **Add a book by scanning its cover:** the title and author are filled in from the
  cover for you to check, and the cover itself is fetched online.
- **Hindi books too.** Give a book its language (English or Hindi) and save Hindi words
  the same way, with English meanings. Devanagari typed, pasted from an e-book or read
  from a photo matches as one word (nukta letters, hidden joiners, dandas), and other
  forms are suggested (*किताबें* → *किताब*, *लड़के* → *लड़का*). For Urdu books, type or paste the word, sentence and English meaning. Urdu review cards support right-to-left text.
- Choose how it reads: Paper, Sepia or Night page, three fonts, three sizes.
- See dictionary meanings with part of speech and pronunciation, and tap the one that
  fits your sentence. Not in the dictionary, or no connection? Write your own meaning,
  or save now and add it later.
- Save a word you already have and it's added as a new encounter: the app shows where
  you met it before. Different forms count as the same word (*Obdurate*, *obdurate*,
  *"obdurate,"*), and other forms are suggested (*ameliorated* → *ameliorate*).
- Open a word to see every sentence and book where you met it; open a book to see all
  its words. Search and sort your words.
- Edit or delete any word, sentence, meaning or book; merge two forms of one word.
- Export everything as CSV (opens cleanly in Excel, Numbers or Google Sheets) or JSON.
- Works on a phone browser and installs to the home screen. If the connection drops
  while you save, the word waits on the phone and syncs by itself.

## Daily recall

Open **Review** for up to ten due words. In **Meaning**, read the highlighted word in its original sentence and guess what it meant there. In **Fill the blank**, type the missing word. Choose **Show answer** or **I don't know** to record your attempt and compare it with what you saved. When you capture a familiar word again, the app asks for a guess using its earlier book and page before showing meanings.

Choose **Practice again** to put a missed word at the end of the set. It stays due if you leave. **Remembered** schedules the word after 1, 3, 7, 14, then 30 days. Both modes share that schedule, and you can override a suggested spelling match.

Open Review while connected to cache a set. You can finish it offline or return to an unfinished card after a refresh. Guesses and grades sync when this reader reconnects. If the word changed on another device, Review explains the conflict. CSV and JSON exports include the recorded attempts and schedule.

<img src="docs/media/review.png" width="240" alt="Meaning review on a phone with a word highlighted in the sentence, the original book and page, and a field for the reader's guess">

## Run it

You need **Python 3.10+** *or* **Docker**.

**With Python** (one command after cloning):

```sh
git clone https://github.com/Kishanr7/lexicon-companion.git
cd lexicon-companion
pip install . && lexicon-companion
```

Open <http://localhost:8000>. Create the first admin account there. Accounts live in `./data/accounts.sqlite` and each reader’s library lives in `./data/users/<id>/`.

**With Docker:**

```sh
docker compose up -d
```

Open <http://localhost:8000>. Data is kept in the `lexicon-data` Docker volume.

### Use it on your phone

The app listens only on your own computer by default. To reach it from your phone on
the same Wi-Fi, copy `.env.example` to `.env` and set `LEXICON_HOST=0.0.0.0` (Docker
already does this), restart, and open the `phone:` address it prints, e.g.
`http://192.168.1.20:8000`.

That works for saving words, including offline saving. To **add it to your home
screen** and open it with no connection, browsers require HTTPS. Two easy ways:

- **Tailscale** (free for personal use, also lets you use it away from home): install
  it on the computer and the phone, then run `tailscale serve 8000` and open the
  `https://…ts.net` address on your phone.
- **Caddy** on a server with a domain: `caddy reverse-proxy --from words.example.com --to localhost:8000`.

**Accounts.** The first person to open the app creates the admin account; others join
through an invite link from **More → People** (each link works once, for 7 days). Every
reader has their own shelves and words. **Before putting it anywhere public, set
`LEXICON_PASSWORD`**: it becomes the setup code needed to create the admin account, so a
stranger can't claim your server first. Forgotten passwords are reset with a link the
admin creates; no email service is involved.

### Host it online

The app is a small always-on server with a database file, so it needs a host with a
persistent disk. Static hosts such as Netlify or GitHub Pages can't run it. Good fits:

| Host | Rough cost | Notes |
|---|---|---|
| [Fly.io](https://fly.io) with a volume | a few dollars a month | Deploys from the Dockerfile; HTTPS included |
| [Railway](https://railway.app) with a volume | about $5 a month | Deploys from GitHub on every push |
| Any small VPS (Hetzner, DigitalOcean...) | $4-6 a month | `docker compose up -d` plus Caddy for HTTPS |
| Oracle Cloud Always Free VM | free | Same as a VPS |
| Your own PC or a Raspberry Pi + Tailscale | free | Works while that machine is on |

Prices change; check each provider. Whatever you choose, set `LEXICON_PASSWORD`.

**Free, step by step:** [docs/deploy.md](docs/deploy.md) sets it up on an Oracle Cloud
Always Free server (or any Ubuntu server) with HTTPS, automatic updates on each release
and daily backups, from one setup script.

### Settings

All optional, in `.env` or as environment variables (see `.env.example`):

| Setting | Default | Meaning |
|---|---|---|
| `LEXICON_HOST` | `127.0.0.1` | `0.0.0.0` to allow your phone on the same network |
| `LEXICON_PORT` | `8000` | Port |
| `LEXICON_DATA_DIR` | `data` | Where the database is kept |
| `LEXICON_DICTIONARY` | `free` | `free` = Free Dictionary API, `off` = no lookups |
| `LEXICON_HINDI_DICTIONARY` | `wiktionary` | Meanings for Hindi books; `off` = no lookups |
| `LEXICON_AI_DAILY_LIMIT` | `50` | AI requests per reader per UTC day, shared by page scans, cover scans and meanings. Failed attempts count. Set to 0 to block requests. |
| `LEXICON_COVERS` | `openlibrary` | `off` = no cover lookups (covers are drawn from the title) |
| `LEXICON_PASSWORD` | *(none)* | Setup code for the admin account (set it on any public host) |

## Free mode and AI mode

Out of the box everything is **free mode**: no AI, no API keys, no paid services. Meanings
come from the free, open [Free Dictionary API](https://dictionaryapi.dev) (Wiktionary
data), meanings of Hindi words from [Wiktionary](https://en.wiktionary.org)'s Hindi
sections (in English), and page photos are read on your phone (English and Hindi models
are bundled).

**AI mode is optional** and switches on only when the admin pastes an Anthropic API key
under More → Reading page photos (or sets `LEXICON_ANTHROPIC_KEY` on the server). For page recognition, "Scan the page" sends the photo to Claude, which reads curved, shadowed
book pages far better than the on-device reader. To keep the cost down it uses Claude
Haiku 5.5 with no extended thinking, on a photo shrunk to 1568 px: about **$0.0005 a page**
(roughly 2,000 scans for a dollar). If the AI reader is off, offline or fails, the phone
reads the page itself. `LEXICON_PAGE_READER_MODEL` picks another model if you want one.
For Hindi books it can also give **the English meaning that fits your sentence** ("Ask AI
what it means in this sentence"), with the same cheapest settings and a one-line answer.
Later steps (feedback on your sentences, conversation practice) will use the same key.

## Privacy

- Each account has its own SQLite library on your server.
- Dictionary lookup sends the word to the free dictionary (Wiktionary for Hindi words).
  Your browser fetches pronunciation audio when you tap Listen.
  Set `LEXICON_DICTIONARY=off` to disable dictionary requests.
- Photos of pages are read **on your device** (Tesseract, bundled with the app). The
  photo is never uploaded, not even to your own server; only the sentence you save is.
  **In AI mode** (only if the admin added an Anthropic key) the photo goes through your
  server to Anthropic to be read, and so do a Hindi word and its sentence when you ask
  AI for the meaning; nothing else about you or your words is sent.
- Fonts are bundled too, so no font service sees your visits.
- Book covers are looked up by **your server**, sending only the book's title and
  author: on Google Books if you've added a free API key under More → Book covers (best
  coverage), then on Open Library (the Internet Archive's free catalogue). Scanning a
  cover sends only the words read off it, the same way. Your phone never contacts
  either. `LEXICON_COVERS=off` turns this off.
- The first account is the admin. Other readers join by invitation.
- The production timer saves SQLite snapshots and a matching `lexicon-YYYY-MM-DD-files.zip` under `/data/backups`. The ZIP contains covers and any file-based API keys in plaintext. Keep backups private and encrypted off-server. To restore, stop the app, restore the matching databases to their original locations, and unpack the ZIP into the data directory as the app user. Keep deployment environment secrets separately.
- For a full backup, stop the app and copy the entire data directory or Docker data volume, including account records, libraries and covers. **More → Download JSON** exports the signed-in reader’s books, words, meanings and encounters.

## Roadmap

Each step works on the same words and sentences, and each is a tagged release.

| Step | Ability | What you do | Release |
|---|---|---|---|
| 1 | Recognise | Save a word with the exact sentence, book and page | v0.1 |
| 2 | Recall | Guess the meaning before it's revealed on re-encounters; daily spaced reviews | **v0.2 (this)** |
| 3 | Write | Use a word in your own sentence and get feedback | v0.3 |
| 4 | Speak | Say a sentence aloud; it's transcribed and checked | v0.4 |
| 5 | Converse | A short daily AI conversation that uses your words | v0.5 |
| 6 | Notice | Paste an email or meeting transcript; spot words worth learning | v0.6 |

Follow the plan in the [roadmap issues](https://github.com/Kishanr7/lexicon-companion/issues?q=label%3Aroadmap).

## Development

```sh
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[test]"
python -m playwright install chromium webkit firefox
pytest
```

`pytest` runs everything: unit, integration, performance (1,000 words) and end-to-end
tests that drive the real UI as iPhone Safari, Android Chrome, desktop Chrome, Mac
Safari and Firefox, including real text recognition from a page image. The tests never
touch the network. CI runs them on Linux, Windows and macOS. See
[docs/testing.md](docs/testing.md), including the checklist for real phones.

Design choices and their reasons are in [docs/decisions.md](docs/decisions.md). See
[CONTRIBUTING.md](CONTRIBUTING.md) to help.

## Licence

[MIT](LICENSE)
