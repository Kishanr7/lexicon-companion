# Plan: Hindi and Urdu books

Status: agreed with kish on 2026-11-24. v0.1.9 (Hindi) built on 2026-11-26. v0.1.10 went
to scanning book covers (2026-12-03), so Urdu is now v0.1.11, still before Step 2 (v0.2).

## Decisions

- **Meanings are in English.** A Hindi or Urdu word is saved with its English meaning.
- **Hindi first, then Urdu.** Hindi works with the free on-device reader; Urdu's
  Nastaliq script mostly needs the AI reader, and right-to-left layout.
- **Product scope widens.** CLAUDE.md §1 says "personal English companion"; update it to
  cover the words met in Hindi and Urdu books too, and record the change in
  `docs/decisions.md`. The product rules (sentence, book and page for every word; one word,
  many encounters; free mode without AI) stay the same for every language.

## Releases

### v0.1.9: Hindi

1. **A language for each book** (`en`, `hi`, later `ur`). Chosen when adding a book,
   editable later; existing books become `en`. A word belongs to one language, and
   words are matched only within their language (the word key includes it).
2. **Matching Devanagari words.** Unicode NFC; treat a letter with a nukta and its
   precomposed form as the same (क़ / क़); drop zero-width joiners; keep the existing
   trimming of punctuation, including the danda (। ॥). Same word, different form
   (लड़का / लड़के, किताब / किताबें) is offered as "Same word in another form?" through a
   few suffix rules for common Hindi endings; never merged without the reader's OK.
3. **Meanings in free mode** from Wiktionary (the Hindi section of an entry, with
   English glosses), cached like the English dictionary. When Wiktionary has nothing,
   the reader writes their own meaning, as today.
4. **Meanings in AI mode** (only with the admin's Anthropic key): Claude Haiku 5.5 gives
   the English meaning that fits the saved sentence. Minimum cost, as for the page
   reader: no extended thinking, low effort, short output.
5. **Reading photos.** Bundle Tesseract's Hindi model (`hin`) and pick it from the
   book's language; the AI reader already reads Devanagari. Split sentences at । and ?.
6. **Display.** Bundle a Devanagari font (Noto Sans Devanagari, subset) so pages look
   the same on every phone. Highlighting the word in its sentence must work with
   Devanagari's combining vowel signs.
7. **Export** gains a `language` column.

### v0.1.11: Urdu

1. Language `ur`; words matched after removing the optional short-vowel marks
   (zabar, zer, pesh, tashdeed…) and unifying letter variants (ي/ی, ك/ک, ه/ہ).
2. Free meanings from Wiktionary's Urdu sections; AI meanings as for Hindi.
3. Photos: the AI reader is recommended (Tesseract reads Nastaliq poorly); offer the
   on-device Urdu model (`urd`) only as a fallback.
4. Right-to-left display (`dir="rtl"`) for Urdu words, sentences and the tap-a-word
   picker; bundle a Nastaliq font (Noto Nastaliq Urdu, about 1 MB, cached offline).
   Split sentences at ۔ and ؟.

### Later, if wanted

- Romanised spelling next to each word (*saral*), useful for search.
- Linking the same word across Hindi and Urdu scripts (one spoken language, two scripts).

## Tests to add (CLAUDE.md §5.2 applies to every language)

- The same Hindi word typed, pasted from an e-book and photographed (nukta,
  zero-width joiner and NFC variants) is one word.
- Hindi and English words with the same letters never merge; a word with the same
  spelling in two languages stays two words.
- Wiktionary unknown word, slow reply and network failure; AI meaning off and failing.
- Sentence splitting at । ॥ ۔ ؟; highlighting with combining marks.
- Urdu: right-to-left layout at phone width; matching with and without short-vowel marks.
- CSV export with Devanagari and Urdu text opens correctly in a spreadsheet.
- Upgrading an existing database: every old book becomes English, nothing lost.
