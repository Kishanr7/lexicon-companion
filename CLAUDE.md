# CLAUDE.md — Project guide for Claude Code

Read this file at the start of every session. It defines **what** we are building, the
rules the product must follow, how we test and release, and how we commit.
**How** to build it (architecture, language, frameworks, libraries, data model) is your
call. Choose what you judge best, and record each significant decision with its reasoning
in `docs/decisions.md` so the choices are visible in the repo.

---

## 1. What this is

An open-source, self-hostable **personal English companion** built around the words a
person meets in their own life: first in the physical books they read, later in their
conversations, meetings and emails. It helps them recognise, recall, write and finally
**speak** those words.

It also covers the words a person meets in **Hindi and Urdu books**: those words are
saved the same way (sentence, book, page) with their meanings in English. The product
rules below apply to every language.

It is not a generic English course. Every feature works on the user's own words and the
real sentences where they met them. That is the product's backbone; never build a
feature that doesn't use it.

The first user is me (Kishan), and I'll use it every day. It will be public on GitHub
(MIT licence). The repo starts private and goes public later.

### The problem it solves
I read a lot of physical books. When I meet a word I don't know, I look it up and write
the meaning in the margin, but I forget it within days. I often meet the same word
several times in one book and still don't remember it, because each time I either look
it up again or skim past it using context. I never actually try to recall it. The app
must fix that.

## 2. The roadmap

Each step builds on the same data. Ship them in order; each step is a tagged release.

| Step | Ability   | What the user does                                                          | Release |
|------|-----------|------------------------------------------------------------------------------|---------|
| 1    | Recognise | Saves a word with the exact sentence, book and page where they met it        | v0.1    |
| 2    | Recall    | Guesses before the meaning is revealed on re-encounters; daily spaced reviews | v0.2    |
| 3    | Write     | Uses a word in their own sentence and gets feedback                          | v0.3    |
| 4    | Speak     | Says a sentence aloud; it's transcribed and checked for usage and clarity    | v0.4    |
| 5    | Converse  | Short daily AI conversation that steers them to use words they're learning   | v0.5    |
| 6    | Notice    | Pastes an email or meeting transcript; the app spots words worth learning and better word choices | v0.6 |

**Current scope: Step 1 (v0.1) only.** Design the data and structure so steps 2–6 can be
added later without painful rewrites, but don't build their features until I ask.

## 3. Product rules (non-negotiable)

1. **Every word is tied to its context**: the exact sentence it appeared in, plus its
   source (book and page, or another source type later).
2. **One word, many encounters**: a word can be met many times, in different sentences
   and books. Every encounter is kept.
3. **Guess before reveal** (built in step 2, but design for it now): when the user logs a
   word they already saved, the meaning is never shown first. The app asks
   *"You saved this on p.X of <book>. What do you think it means here?"*, records the
   guess, then reveals the meaning with the guess beside it.
4. **The meaning that fits the sentence**: dictionaries list several meanings; the user
   keeps the one that matches the sentence they read.
5. **Free mode works without AI or paid services.** Any AI feature is optional and only
   switches on when the user supplies their own API key.
6. **Private and self-hosted**: all data stays on the user's own machine or server. No
   telemetry, no third-party accounts required.
7. **Mobile-first**: it's used one-handed while holding a book. It must work well on a
   phone browser and be installable to the home screen. Capturing a word must be fast,
   ideally about 10 seconds.
8. **Easy to self-host**: someone cloning the repo should get it running with one command
   and a short README.

## 4. Step 1 (v0.1): Recognise — what to build

User stories:
- As a reader, I can set the book I'm currently reading (title, author) and switch between
  books.
- As a reader, I can quickly save a word with the page number and the sentence it appeared
  in (typed or pasted).
- When I save a word, I see its dictionary meanings (with part of speech and pronunciation
  where available) and pick the one that fits my sentence. If no dictionary result
  exists, I can write my own meaning.
- If I save a word I've already saved, it's added as a new encounter of that word, not a
  duplicate. (The guessing step comes in v0.2; for now, show that I've met it before and
  where.)
- I can open a word and see every sentence and book where I met it, and the meaning I
  chose.
- I can open a book and see all the words I saved from it.
- I can edit or delete a word, an encounter, or a book.
- I can export all my data (at least CSV) so I'm never locked in.
- I can use it on my phone, add it to my home screen, and saving a word feels quick.

## 5. Testing, bug fixing and the release gate (mandatory before every release)

A release is not done when the features exist. It's done when it has been thoroughly
tested, every bug found has been fixed, and the checks below pass. Do not tag a release
until all of them do.

### 5.1 Automated tests
- Unit tests for all core logic.
- Integration tests for every user story in the release, covering the full flow from input
  to stored data.
- End-to-end tests that drive the real UI, including at a mobile screen size.
- Tests for failure paths, not just the happy path.
- The full test suite runs with a single command and passes from a clean clone.
- Set up CI (e.g. GitHub Actions) so tests run on every push and PR.

### 5.2 Edge cases that must be handled and tested (at minimum)
- The same word saved twice in different forms: capitalisation (*Obdurate* / *obdurate*),
  inflections (*obdurately*, *ameliorated*), stray punctuation or whitespace.
- A word the dictionary doesn't know, or a dictionary/network failure or slow response.
  The user must still be able to save the word with their own meaning.
- Words with many meanings, phrases (*ad hoc*, *raison d'être*), hyphenated words,
  accented characters, curly quotes and dashes copied from e-books or photos.
- Empty or missing fields, very long sentences, the sentence not containing the word.
- Same word met in different books; deleting a book that has words; deleting the last
  encounter of a word.
- Rapid repeated submissions (double taps), going back mid-flow, refreshing the page.
- Losing connection on the phone while saving (no silent data loss; either save offline
  and sync, or tell the user clearly).
- Export with special characters (commas, quotes, line breaks, non-English text) opens
  correctly in a spreadsheet.
- A fresh install with no data (empty states make sense).

### 5.3 Bug bash before release
1. Run the full suite and fix every failure.
2. Manually walk through every user story at desktop and mobile screen sizes, as a real
   reader would: set up a book, save ~20 realistic words from a real-looking page,
   re-save some, edit, delete, export.
3. Log every bug found (as a GitHub issue if it can't be fixed right away), fix it, and add
   a regression test for each fix.
4. Repeat until a full pass finds no new bugs.
5. Check performance: saving a word and opening pages should feel instant with ~1,000
   saved words.
6. Clone the repo into a fresh directory and follow the README exactly, to confirm a new
   user can get it running.

### 5.4 Release checklist
- [ ] All user stories for the release work.
- [ ] All automated tests pass locally and in CI.
- [ ] Edge cases in 5.2 covered by tests.
- [ ] Bug bash complete; no known bugs left open (or each is a deliberately deferred,
      documented issue).
- [ ] Fresh-clone setup verified.
- [ ] README updated (what it does, screenshots or GIF, setup, free vs AI mode, privacy,
      roadmap).
- [ ] `docs/decisions.md` updated.
- [ ] CHANGELOG updated; version tagged; GitHub release created.

After the release, give me a short report: what was built, how it was tested, bugs found
and fixed, anything deferred, and how to run it.

## 6. Git and commit rules (visibility matters; follow strictly)

The commit history is part of the product. People will read it.

- **Commit early and often.** One logical change per commit. Never batch a day's work
  into one commit.
- **Conventional Commits**: `feat:`, `fix:`, `test:`, `refactor:`, `docs:`, `chore:`,
  `build:`, `ci:`. Imperative mood, subject ≤ 72 characters, with a body explaining *why*
  when it isn't obvious.
  - Good: `fix(capture): treat "Obdurate" and "obdurate" as the same word`
  - Bad: `updates`, `wip`, `fix stuff`
- Bug fixes found in the bug bash are separate `fix:` commits, each with its regression
  test, so the testing work is visible in the history.
- **Every commit leaves the app runnable and the tests passing.**
- **Push after every working step** so progress is visible on GitHub.
- **Never commit secrets or user data**: `.env`, API keys, databases. Keep `.gitignore`
  correct from the first commit, and commit an `.env.example` instead.
- **Branches**: a short-lived branch per feature or release (e.g. `feat/v0.1-recognise`),
  merged to `main` via a PR so the story is readable. Tiny fixes may go straight to `main`.
- **Releases**: update `CHANGELOG.md` (Keep a Changelog format), tag `v0.1.0`, `v0.2.0`
  and so on, and create a GitHub release with the changelog section as its notes.
- Use the `gh` CLI (already set up on my machine) for repos, PRs, issues and releases.
- Git author email must be one linked to my GitHub account so commits count on my profile.
- Keep the repo private until I say "make it public".
