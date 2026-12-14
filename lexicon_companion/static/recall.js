// The deck and pending changes share one reader-scoped record so a refresh
// cannot separate a self-grade from its corresponding queue entry.
export function createRecall({ h, api, uid, load, store, OfflineError, where, pending, reader }) {
  const key = () => "lc.recall.v1:" + JSON.stringify(reader());
  const state = (k) => load(k, { mode: "meaning", queue: [], notices: [], known: {}, deck: null });
  function write(k, s) {
    if (key() !== k) throw Error("Reader changed. Reopen this screen.");
    if (!store(k, s)) throw Error("This device couldn't store the review. Keep this screen open and retry.");
  }
  function day() {
    const d = new Date();
    return [
      d.getFullYear(),
      String(d.getMonth() + 1).padStart(2, "0"),
      String(d.getDate()).padStart(2, "0"),
    ].join("-");
  }
  function normal(text) {
    return text
      .normalize("NFC")
      .trim()
      .toLowerCase()
      .replace(/[‘’ʼ]/g, "'")
      .replace(/[‐‑–—]/g, "-")
      .replace(/[\u200b-\u200d\ufeff]/g, "")
      .replace(/\s+/g, " ")
      .replace(/^[^\p{L}\p{N}\p{M}]+|[^\p{L}\p{N}\p{M}]+$/gu, "");
  }
  function folded(text, lang) {
    const s = normal(text);
    return lang === "hi"
      ? s.replace(/\u093c/g, "").replace(/\u0901/g, "\u0902")
      : s.normalize("NFKD").replace(/\p{M}/gu, "").replace(/ß/g, "ss");
  }
  const lookupKey = (word, lang) => JSON.stringify([lang, normal(word)]);
  function cached(word, language) {
    const known = state(key()).known[lookupKey(word, language)];
    if (known) return known;
    const item = pending().find(({ payload, language: lang, error }) =>
      !error && lang === language && normal(payload.word) === normal(word));
    if (!item) return null;
    const p = item.payload;
    return { pendingId: p.client_id, context: "pending:" + p.client_id, language,
      headword: p.word, sentence: p.sentence, title: item.title, page: p.page,
      definition: p.sense?.definition };
  }
  function cacheCard(k, card, clientId) {
    if (!card || k !== key()) return;
    const s = state(k);
    // Resolve guesses only against the original save, before removing it from the outbox.
    if (clientId) {
      s.queue = s.queue.map(x => x.pendingId === clientId ? operation(card, x.attempt) : x);
    }
    const index = lookupKey(card.headword, card.language);
    const old = s.known[index];
    if (old?.id === card.id && old.review_revision > card.review_revision)
      card = { ...card, review_revision: old.review_revision };
    s.known[index] = { ...card, clientId };
    if (clientId) write(k, s);
    else store(k, s);
  }
  async function previous(word, language) {
    const k = key();
    try {
      const card = await api("GET", "/api/review/previous?" + new URLSearchParams({ word, language }));
      cacheCard(k, card);
      return card;
    } catch (e) {
      if (!(e instanceof OfflineError) && e.status !== 401) throw e;
      return cached(word, language);
    }
  }
  const syncing = new Map();
  async function drain(k) {
    while (navigator.onLine && key() === k) {
      const first = state(k).queue.find(x => !x.pendingId);
      if (!first) return;
      try {
        await api(first.method || "POST", first.path, first.body, { reader: reader() });
      } catch (e) {
        if (e instanceof OfflineError || e.status === 401) return;
        if (![404, 409, 422].includes(e.status)) throw e;
        const s = state(k);
        s.notices.push(first.word + " — " + e.message + (first.guess ? " Your guess: " + first.guess : ""));
        s.queue = s.queue.filter((x) => x.body?.client_id !== first.body.client_id || x.wordId !== first.wordId);
        s.deck = null;
        write(k, s);
        continue;
      }
      const s = state(k);
      s.queue = s.queue.filter((x) => x.id !== first.id);
      write(k, s);
      if (!s.queue.length) document.querySelector("[data-review-pending]")?.remove();
    }
  }
  function sync(k = key()) {
    if (!syncing.has(k))
      syncing.set(
        k,
        drain(k).finally(() => syncing.delete(k)),
      );
    return syncing.get(k);
  }
  function operation(card, attempt, grade) {
    const grading = grade !== undefined;
    const common = { client_id: attempt.id, revision: card.review_revision };
    return {
      id: attempt.id + (grading ? "-grade" : "-guess"),
      word: card.headword,
      wordId: card.id,
      guess: attempt.text,
      path: "/api/review/" + card.id + (grading ? "" : "/guesses"),
      body: grading
        ? { ...common, remembered: grade, day: day() }
        : {
            ...common,
            encounter_id: card.encounter_id,
            mode: attempt.mode,
            guess: attempt.text,
            unknown: attempt.unknown,
            context: card.context,
          },
    };
  }
  function prompt(card, mode) {
    const literal = (card.surface_form || card.headword)
      .replace(/[.*+?^$(){}|[\]\\]/g, "\\$&")
      .replace(/['’]/g, "['’‘ʼ]")
      .replace(/-/g, "[-‐‑]");
    const pattern = new RegExp("(^|[^\\p{L}\\p{N}\\p{M}])(" + literal + ")(?![\\p{L}\\p{N}\\p{M}])", "giu");
    const sentence = h("p", {
      class: "sentence",
      dir: card.language === "ur" ? "rtl" : "auto",
      lang: card.language,
    });
    let end = 0;
    for (const match of card.sentence.matchAll(pattern)) {
      sentence.append(
        card.sentence.slice(end, match.index + match[1].length),
        mode === "cloze" ? "_____" : h("mark", {}, match[2]),
      );
      end = match.index + match[0].length;
    }
    sentence.append(card.sentence.slice(end));
    const place = where(card.page, card.title);
    const question =
      mode === "cloze"
        ? end
          ? "Which word fills the blank?"
          : "Which saved word goes with this sentence?"
        : "You saved this " + (card.page ? "on " : "in ") + place + ". What do you think it means here?";
    return h(
      "div",
      {},
      mode === "cloze" ? h("p", { class: "muted" }, place) : h("strong", { class: "review-word", dir: "auto" }, card.headword),
      h("h2", {}, question),
      sentence,
    );
  }
  function guessForm(card, mode, value, onInput, onGuess) {
    const input = h("textarea", {
      id: "recall-guess",
      maxlength: "2000",
      rows: "2",
      dir: mode === "cloze" && card.language === "ur" ? "rtl" : "auto",
    });
    input.value = value || "";
    const error = h("p", { class: "field-error", role: "alert" });
    input.oninput = () => {
      try {
        onInput(input.value);
      } catch (e) {
        error.textContent = e.message;
      }
    };
    const reveal = h("button", { type: "button", class: "primary" }, "Show answer");
    const unknown = h("button", { type: "button" }, "I don't know");
    function submit(skip) {
      const text = skip ? "" : input.value.trim();
      if (!skip && !text) {
        error.textContent = "Enter a guess or choose I don't know.";
        input.focus();
        return;
      }
      if (text.length > 2000) {
        error.textContent = "Use at most 2000 characters.";
        return;
      }
      reveal.disabled = unknown.disabled = true;
      try {
        onGuess({ id: uid(), mode, text, unknown: skip });
      } catch (e) {
        error.textContent = e.message;
        reveal.disabled = unknown.disabled = false;
      }
    }
    reveal.onclick = () => submit(false);
    unknown.onclick = () => submit(true);
    return h(
      "div",
      {},
      prompt(card, mode),
      h("label", { for: "recall-guess" }, "Your guess"),
      input,
      h("div", { class: "actions" }, reveal, unknown),
      error,
    );
  }
  function answer(card, a) {
    return h(
      "div",
      { class: "review-answer" },
      h("p", {}, "Your guess", h("br"), h("strong", { dir: "auto" }, a.text || "I don't know")),
      h(
        "p",
        {},
        h("strong", { class: "review-word", dir: "auto" }, card.headword),
        " — ",
        card.definition || "No meaning saved for this sentence.",
      ),
      h("p", { class: "sentence", dir: "auto" }, card.sentence),
    );
  }
  function encounter(card, value, saveInput, done) {
    const k = key();
    return guessForm(card, "re-encounter", value, saveInput, (a) => {
      const s = state(k);
      const resolved = card.pendingId && Object.values(s.known).find(c => c.clientId === card.pendingId);
      s.queue.push(card.pendingId && !resolved
        ? { pendingId: card.pendingId, attempt: a, id: a.id }
        : operation(resolved || card, a));
      write(k, s);
      done(a);
      sync(k).catch(() => {});
    });
  }
  async function view() {
    const k = key();
    await sync(k);
    let s = state(k);
    if (navigator.onLine && !s.queue.length) {
      try {
        const pref = await api("GET", "/api/review/preference", null, { reader: reader() });
        s = state(k);
        if (!s.deck?.attempt) {
          s.mode = pref.mode;
          write(k, s);
        }
      } catch (e) {
        if (!(e instanceof OfflineError)) throw e;
      }
    }
    async function download() {
      const cards = await api("GET", "/api/review?day=" + day());
      const next = state(k);
      next.deck = { day: day(), cards, total: cards.length, attempt: null, input: "" };
      for (const c of cards) next.known[lookupKey(c.headword, c.language)] = c;
      write(k, next);
    }
    if (!s.deck || !s.deck.cards.length || (s.deck.day !== day() && !s.deck.attempt)) {
      try {
        await download();
      } catch (e) {
        if (!(e instanceof OfflineError)) throw e;
        if (!s.deck)
          return h(
            "div",
            {},
            h("h1", {}, "Daily review"),
            h("p", {}, "Connect once to download a review set for this device."),
          );
      }
    }
    const panel = h("section", { class: "card review-panel", "aria-live": "polite" });
    const mode = h(
      "select",
      { id: "review-mode" },
      h("option", { value: "meaning" }, "Meaning"),
      h("option", { value: "cloze" }, "Fill the blank"),
    );
    function draw() {
      if (key() !== k) return;
      const s = state(k),
        d = s.deck,
        card = d?.cards[0];
      mode.value = s.mode;
      mode.disabled = !!d?.attempt;
      if (!card) {
        const refresh = h("button", { type: "button" }, "Check for more words");
        refresh.onclick = async () => {
          refresh.disabled = true;
          try {
            await sync(k);
            await download();
            draw();
          } catch (e) {
            refresh.disabled = false;
            panel.append(h("p", {}, e.message));
          }
        };
        panel.replaceChildren(h("h2", {}, d?.total ? "Set complete" : "Nothing due today"), refresh);
      } else if (d.attempt) {
        const a = d.attempt;
        function grade(remembered) {
          const n = state(k);
          if (n.deck?.attempt?.id !== a.id) return;
          n.queue.push(operation(card, a, remembered));
          // Advance the local revision atomically with the queued grade, even offline.
          for (const known of Object.values(n.known)) {
            if (known.id === card.id) known.review_revision = card.review_revision + 1;
          }
          n.deck.cards.shift();
          if (!remembered) n.deck.cards.push({ ...card, review_revision: card.review_revision + 1 });
          n.deck.attempt = null;
          n.deck.input = "";
          try {
            write(k, n);
            draw();
            sync(k)
              .then(() => {
                if (panel.isConnected && !state(k).deck?.cards.length) draw();
              })
              .catch(() => {});
          } catch (e) {
            panel.append(h("p", { role: "alert" }, e.message));
          }
        }
        const correct = a.mode === "cloze" && card.accepted.includes(folded(a.text, card.language));
        panel.replaceChildren(
          answer(card, a),
          ...(a.mode === "cloze" ? [h("p", {}, correct ? "Correct match" : "No match")] : []),
          h(
            "div",
            { class: "actions" },
            h("button", { class: correct ? "primary" : "", onclick: () => grade(true) }, "Remembered"),
            h("button", { onclick: () => grade(false) }, "Practice again"),
          ),
        );
      } else {
        function update(fn) {
          const n = state(k);
          if (n.deck?.cards[0]?.context !== card.context || n.deck.attempt)
            throw Error("Reopen the review set.");
          fn(n);
          write(k, n);
        }
        panel.replaceChildren(
          h("div", { class: "review-progress muted" },
            h("span", {}, d.total - d.cards.length + " of " + d.total + " recalled"),
            h("progress", { max: d.total, value: d.total - d.cards.length, "aria-label": "Words recalled" })),
          guessForm(
            card,
            s.mode,
            d.input,
            (text) =>
              update((n) => {
                n.deck.input = text;
              }),
            (a) => {
              update((n) => {
                n.deck.attempt = a;
                n.queue.push(operation(card, a));
              });
              draw();
              sync(k)
                .then(() => {
                  if (panel.isConnected && !state(k).deck) draw();
                })
                .catch(() => {});
            },
          ),
        );
      }
      if (s.notices.length)
        panel.append(
          h("p", { role: "alert" }, s.notices.join(" ")),
          h(
            "button",
            {
              onclick: () => {
                const n = state(k);
                n.notices = [];
                write(k, n);
                draw();
              },
            },
            "Dismiss",
          ),
        );
      if (s.queue.length)
        panel.append(
          h(
            "p",
            { class: "muted", "data-review-pending": true },
            "Review changes saved on this device, waiting to sync.",
          ),
        );
    }
    mode.onchange = () => {
      const n = state(k);
      n.mode = mode.value;
      n.queue.push({ id: uid(), method: "PUT", path: "/api/review/preference", body: { mode: n.mode } });
      if (n.deck) n.deck.input = "";
      write(k, n);
      draw();
      sync(k).catch(() => {});
    };
    draw();
    return h(
      "div",
      { class: "daily" },
      h("h1", {}, "Daily review"),
      h("label", { for: "review-mode" }, "Review mode"),
      mode,
      panel,
    );
  }
  return {
    view,
    previous,
    encounter,
    answer,
    sync,
    key,
    cacheCard,
    cached,
  };
}
