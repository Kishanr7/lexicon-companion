# Testing

## Automated (every push and pull request)

`pytest` runs everything; CI runs it on **Linux, Windows and macOS** with Python 3.10
and 3.13, and boots the Docker image.

| Layer | What it covers |
|---|---|
| Unit | Word cleaning and matching, inflections, dictionary parsing and failures, password checks |
| Integration | Every user story through the HTTP API into SQLite; failure paths; CLAUDE.md §5.2 edge cases; CSV/JSON export |
| Performance | 1,000 words: every page and a save within 250 ms (actual 3–12 ms) |
| End-to-end | The real UI driven in real browser engines, on every platform below |

Every end-to-end test runs on each of these platforms:

| Platform | Engine | Profile |
|---|---|---|
| Android, Chrome | Chromium | Pixel 7: 412×915, touch, mobile user agent |
| iPhone, Safari | WebKit | iPhone 14: 390×664, touch, mobile user agent |
| Windows / Linux, Chrome or Edge | Chromium | 1280×800 desktop |
| Mac, Safari | WebKit | Desktop Safari |
| Any desktop, Firefox | Gecko | 1280×800 desktop |

That includes real text recognition from a page image, offline saving and syncing,
sign-in, double taps, refreshes and deleting.

**What emulation does not prove.** These are the real browser engines with device
screen sizes, touch and user agents, but not physical phones. They can't check the
on-screen keyboard covering the page, the real camera, "Add to Home Screen", or how
fast text recognition is on an older phone. Those are in the checklist below.

## On real devices (before each release)

Run the app where your phone can reach it over HTTPS (see the README: Tailscale or a
host), then on **an iPhone (Safari)** and **an Android phone (Chrome)**:

- [ ] Open the address; add a book; the page looks right in light and dark mode.
- [ ] Save a word one-handed: type the word, page and sentence, tap a meaning, tap
      Save. The keyboard doesn't hide the Save button or the meanings for long.
- [ ] **Camera:** on a book's save screen tap "Scan the page". The camera opens
      *inside the app* (allow it the first time). Shoot a real page in normal room light,
      tap a word: the sentence is right (fix small OCR slips by hand). Note how long the
      first and the second scan take. Deny the camera once: "Choose a photo" still works.
- [ ] **Shelves:** add a book to each shelf, move one from Want to read to Reading now,
      check its cover (real or drawn), photograph a cover from "Manage this book".
- [ ] **Appearance:** More → switch Paper, Sepia, Night and the fonts and sizes; close and
      reopen the app: your choice is kept.
- [ ] Save a word you already have. Enter a guess before the meaning appears, then finish the save.
- [ ] Open Review, try both modes, miss a word and recall it again. Confirm that the keyboard leaves the guess and grading controls reachable. Download a set, finish offline and reconnect.
- [ ] Turn on aeroplane mode, save a word: it says it's waiting; turn it off: it syncs.
- [ ] Add to Home Screen (iPhone: Share → Add to Home Screen; Android: ⋮ → Install
      app). Open it from the icon; it opens full screen with the Lexicon icon.
- [ ] With aeroplane mode on, open it from the icon: the app opens.
- [ ] If a password is set: sign in once; close and reopen; still signed in.
- [ ] Export CSV from More and open it in the phone's spreadsheet app.

On **Windows and Mac** desktops, open the same address in Chrome or Edge, Safari and
Firefox, and save, edit and export a word.

Log anything that goes wrong as a GitHub issue with the device, browser and steps.
