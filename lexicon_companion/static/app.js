// lexicon-companion front end. Plain JavaScript modules, no build step.
// All text from the user or the dictionary goes into the page with textContent (via h()),
// never innerHTML, so nothing pasted from a book can run as code.

import { findSentences, guessTitle, readCoverWithAI, readPhoto, readPhotoWithAI, splitSentences, tokens } from "./pagetext.js?v=0.2.0";
import { createRecall } from "./recall.js?v=0.2.0";
import { takePhoto } from "./camera.js?v=0.2.0";

const VERSION = "0.2.0"; // fallback only: About shows the server's own version
const OUTBOX_KEY = "lc.outbox.v1";
const DRAFT_KEY = "lc.draft.v1";

// ---------------------------------------------------------------------------------
// Small helpers

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

const $view = () => document.getElementById("view");

function uid() {
  if (crypto.randomUUID) return crypto.randomUUID().replace(/-/g, "");
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}

// Keep this tab bound to its reader until it reloads after a change in another tab.
let activeReader = load("lc.user", null);
window.addEventListener("storage", e => {
  if (e.key === "lc.user" && activeReader !== load("lc.user", null)) location.reload();
});
const readerCacheKeys = [DRAFT_KEY, "lc.current", "lc.books"];
function cacheKey(key) {
  if (key === "lc.user" || !readerCacheKeys.includes(key)) return key;
  const user = activeReader;
  return user ? `${key}:user:${user}` : key;
}

function store(key, value) {
  try {
    if (value === undefined) localStorage.removeItem(cacheKey(key));
    else localStorage.setItem(cacheKey(key), JSON.stringify(value));
    return true;
  } catch (_) { return false; }
}
function load(key, fallback) {
  try {
    const v = localStorage.getItem(cacheKey(key));
    return v ? JSON.parse(v) : fallback;
  } catch (_) {
    return fallback;
  }
}

// Adopt unscoped caches from older versions for the reader using this browser.
if (activeReader) {
  for (const key of readerCacheKeys) {
    try {
      const legacy = localStorage.getItem(key);
      if (legacy === null) continue;
      if (localStorage.getItem(cacheKey(key)) === null) localStorage.setItem(cacheKey(key), legacy);
      localStorage.removeItem(key);
    } catch (_) { /* Storage may be unavailable. */ }
  }
}

document.querySelector(".skip").addEventListener("click", event => {
  event.preventDefault();
  $view().focus();
});
// Keep keyboard actions immediate, including tab changes and review reveals.
document.addEventListener("keydown", () => { document.body.dataset.keyboard = ""; });
document.addEventListener("pointerdown", () => { delete document.body.dataset.keyboard; });
let toastTimer;
function toast(message, ms = 3500) {
  const t = document.getElementById("toast");
  t.textContent = message;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), ms);
}

function fmtDateTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" });
}

function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

const LANGUAGES = { en: "English", hi: "Hindi", ur: "Urdu" };
const OCR_LANGS = { en: "eng", hi: "hin" };

function where(page, title) {
  return [page ? `p.${page}` : null, title ? `${title}` : null].filter(Boolean).join(" of ");
}

// Show the word inside its sentence. Tries the exact form, then a stem (ameliorat-).
function highlight(sentence, form) {
  const span = h("span", { class: "sentence" });
  const plain = (s) => s.replace(/[‘’ʼ]/g, "'").toLowerCase();
  const text = plain(sentence);
  let target = plain(form || "").trim();
  let idx = target ? text.indexOf(target) : -1;
  let len = target.length;
  if (idx < 0 && target.length >= 5 && !target.includes(" ")) {
    const stem = target.slice(0, Math.max(4, target.length - 3));
    const m = new RegExp(`(^|[^\\p{L}\\p{M}])(${stem.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}[\\p{L}\\p{M}]*)`, "u").exec(text);
    if (m) { idx = m.index + m[1].length; len = m[2].length; }
  }
  if (idx < 0) { span.textContent = sentence; return span; }
  span.append(sentence.slice(0, idx), h("mark", {}, sentence.slice(idx, idx + len)), sentence.slice(idx + len));
  return span;
}

// ---------------------------------------------------------------------------------
// Talking to the server

class ApiError extends Error {
  constructor(status, data) {
    super((data && data.error) || `Something went wrong (${status}).`);
    this.status = status;
    this.data = data || {};
  }
}
class OfflineError extends Error {
  constructor() { super("No connection to the app's server."); }
}

async function api(method, path, body, { timeout = 15000, reader = activeReader } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  let res;
  try {
    res = await fetch(path, {
      method,
      headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...(reader ? { "X-Lexicon-Reader": encodeURIComponent(reader) } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      signal: ctrl.signal,
    });
  } catch (e) {
    throw new OfflineError();
  } finally {
    clearTimeout(timer);
  }
  if (res.status === 204) return null;
  let data = null;
  try { data = await res.json(); } catch (_) { /* not JSON */ }
  if (!res.ok) {
    if (res.status === 422 && data && Array.isArray(data.detail)) {
      data = { error: "Some of the details are not valid. Please check and try again." };
    }
    if (res.status >= 500 || res.status === 502 || res.status === 503) throw new OfflineError();
    throw new ApiError(res.status, data);
  }
  return data;
}

// ---------------------------------------------------------------------------------
// Offline outbox: every save goes here first, so nothing is lost if the phone drops
// its connection mid-save. Each save carries a client_id, so sending it twice is safe.

const outbox = {
  items() { return load(OUTBOX_KEY, []); },
  mine() {
    const user = activeReader;
    return this.items().filter((i) => (i.user || null) === user);
  },
  put(items) {
    const saved = store(OUTBOX_KEY, items);
    updateBanner();
    return saved;
  },
  add(payload, book) {
    const items = this.items().filter((i) => i.payload.client_id !== payload.client_id);
    items.push({ payload, title: book.title, language: book.language || "en", user: activeReader, queued_at: new Date().toISOString(), error: null });
    return this.put(items);
  },
  remove(clientId) { this.put(this.items().filter((i) => i.payload.client_id !== clientId)); },
  markError(clientId, message) {
    this.put(this.items().map((i) => (i.payload.client_id === clientId ? { ...i, error: message } : i)));
  },
};

let flushing = null;
function flushOutbox() {
  if (!flushing) flushing = doFlush().finally(() => (flushing = null));
  return flushing;
}
async function doFlush() {
  const results = {};
  for (const item of outbox.items()) {
    if (item.error) continue; // needs the user's attention
    if ((item.user || null) !== activeReader) continue; // someone else's save on this phone
    try {
      const k = recall.key();
      results[item.payload.client_id] = await api("POST", "/api/encounters", item.payload, {reader:item.user});
      recall.cacheCard(k, results[item.payload.client_id].review_card, item.payload.client_id);
      outbox.remove(item.payload.client_id);
    } catch (e) {
      // Offline, or signed out: keep the save on the phone and try again later.
      if (e instanceof OfflineError || needsSignIn(e)) break;
      outbox.markError(item.payload.client_id, e.message);
      results[item.payload.client_id] = e;
    }
  }
  await recall.sync();
  updateBanner();
  return results;
}

function updateBanner() {
  const b = document.getElementById("sync-banner");
  if (!b) return;
  const items = outbox.mine();
  const failed = items.filter((i) => i.error).length;
  const waiting = items.length - failed;
  const parts = [];
  if (waiting) parts.push(`${waiting} ${waiting === 1 ? "save is" : "saves are"} on this phone, waiting to sync.`);
  if (failed) parts.push(`${failed} ${failed === 1 ? "save needs" : "saves need"} your attention.`);
  b.replaceChildren();
  if (!parts.length) { b.hidden = true; return; }
  b.append(parts.join(" "), " ", h("a", { href: "#/more" }, "Details"));
  b.hidden = false;
}

window.addEventListener("online", () => flushOutbox().then(() => route()));
setInterval(() => { if (outbox.mine().some((i) => !i.error)) flushOutbox(); }, 20000);

// ---------------------------------------------------------------------------------
// Router

const recall = createRecall({h, api, uid, load, store, OfflineError, where, reader: () => activeReader, pending: () => outbox.mine()});
const routes = [
  [/^#\/review$/, "review", recall.view],
  [/^#?\/?$/, "books", viewShelves],
  [/^#\/books$/, "books", viewShelves],
  [/^#\/books\/(\d+)$/, "books", viewBook],
  [/^#\/books\/(\d+)\/save$/, "capture", viewCapture],
  [/^#\/save$/, "capture", viewQuickSave],
  [/^#\/join\/([\w-]+)$/, "more", (code) => accountForm("join", code)],
  [/^#\/reset\/([\w-]+)$/, "more", (code) => accountForm("reset", code)],
  [/^#\/words$/, "words", viewWords],
  [/^#\/words\/(\d+)$/, "words", viewWord],
  [/^#\/more$/, "more", viewMore],
];

let renderSeq = 0;
async function route() {
  const hash = (location.hash || "#/").split("?")[0];
  const seq = ++renderSeq;
  for (const [re, tab, fn] of routes) {
    const m = re.exec(hash);
    if (!m) continue;
    document.querySelectorAll(".tabs a").forEach((a) =>
      a.dataset.tab === tab ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
    const view = $view();
    try {
      const node = await fn(...m.slice(1).map((x) => (/^\d+$/.test(x) ? Number(x) : x)));
      if (seq !== renderSeq) return; // a newer navigation won
      view.replaceChildren(node);
    } catch (e) {
      if (seq !== renderSeq) return;
      view.replaceChildren(errorView(e));
    }
    return;
  }
  location.hash = "#/";
}

function needsSignIn(e) {
  return e instanceof ApiError && e.status === 401 && e.data.sign_in;
}

// -- accounts: first-run setup, sign in, join by invite, reset by link ------------------

async function signInView() {
  let session = { setup_needed: false };
  try { session = await api("GET", "/api/session"); } catch (_) { /* offline: show sign in */ }
  return accountForm(session.setup_needed ? "setup" : "signin", null, session);
}

async function accountForm(mode, code = null, session = null) {
  const texts = {
    signin: ["Sign in", "Welcome back. You'll stay signed in on this device.", "Sign in"],
    setup: ["Set up Lexicon", "Create the admin account. You'll invite other readers from More.", "Create account"],
    join: ["Join Lexicon", "You've been invited. Choose a username and password.", "Create account"],
    reset: ["Choose a new password", "", "Save password"],
  }[mode];
  if (mode === "join" || mode === "reset") {
    try {
      const info = await api("GET", `/api/invite-check?code=${encodeURIComponent(code)}&kind=${mode}`);
      if (info.username) texts[1] = `For the account “${info.username}”. Other devices will be signed out.`;
    } catch (e) {
      return h("div", { class: "empty" }, h("p", {}, e.message), h("p", {}, h("a", { href: "#/" }, "Sign in instead")));
    }
  }
  const user = h("input", { id: "username", autocomplete: "username", autocapitalize: "none", autocorrect: "off",
    spellcheck: "false", maxlength: "30", enterkeyhint: "next" });
  const pw = h("input", { type: "password", id: "password", maxlength: "200", enterkeyhint: "go",
    autocomplete: mode === "signin" ? "current-password" : "new-password" });
  const setupCode = h("input", { type: "password", id: "setup-code", autocomplete: "off" });
  const err = h("div", { class: "field-error", role: "alert" });
  const btn = h("button", { type: "submit", class: "primary block", id: "sign-in" }, texts[2]);
  const fields = [];
  if (mode !== "reset") fields.push(h("label", { for: "username" }, "Username"), user);
  fields.push(h("label", { for: "password" }, mode === "signin" ? "Password" : "Password (at least 10 characters)"), pw);
  if (mode === "setup" && session?.setup_code_required) {
    fields.push(h("label", { for: "setup-code" }, "Setup code"), setupCode,
      h("p", { class: "muted small" }, "The LEXICON_PASSWORD set on the server, so a stranger can't claim it first."));
  }
  const form = h("form", { novalidate: true }, ...fields, err, btn);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    btn.disabled = true;
    err.textContent = "";
    const path = { signin: "/api/login", setup: "/api/setup", join: "/api/join", reset: "/api/reset" }[mode];
    try {
      const r = await api("POST", path, { username: user.value, password: pw.value, code: mode === "setup" ? setupCode.value : code });
      activeReader = r.user.reader_key;
      store("lc.user", activeReader);
      await flushOutbox();
      location.hash = "#/";
      route();
    } catch (e) {
      err.textContent = e.message;
      btn.disabled = false;
    }
  });
  setTimeout(() => (mode === "reset" ? pw : user).focus(), 0);
  return h("div", { class: "account-screen" }, h("h1", {}, texts[0]), texts[1] ? h("p", { class: "muted" }, texts[1]) : null, form);
}

function errorView(e) {
  if (needsSignIn(e)) {
    const box = h("div");
    signInView().then((v) => box.replaceWith(v));
    return box;
  }
  if (e instanceof OfflineError) {
    return h("div", { class: "empty" },
      h("p", {}, "You're offline, so this page can't load right now."),
      h("p", {}, "Saving words still works: they wait on this phone and sync when you're back online."),
      h("p", {}, h("a", { href: "#/" }, "Save a word")));
  }
  if (e instanceof ApiError && e.status === 404) {
    return h("div", { class: "empty" }, h("p", {}, e.message), h("p", {}, h("a", { href: "#/words" }, "Back to your words")));
  }
  return h("div", { class: "empty" }, h("p", {}, e.message || "Something went wrong."), h("button", { onclick: route }, "Try again"));
}

window.addEventListener("hashchange", () => { route(); window.scrollTo(0, 0); });

// ---------------------------------------------------------------------------------
// Save a word (the screen used most, one-handed, with a book in the other hand)

async function getCurrent() {
  try {
    const r = await api("GET", "/api/current-source");
    store("lc.current", r.source);
    return r.source;
  } catch (e) {
    if (e instanceof OfflineError) return load("lc.current", null);
    throw e;
  }
}

// The Save tab: straight to the book you saved from last, or your shelves.
async function viewQuickSave() {
  const current = await getCurrent();
  if (current) location.replace(`#/books/${current.id}/save`);
  else location.replace("#/");
  return h("div");
}

async function viewCapture(bookId) {
  let current;
  try {
    current = (await api("PUT", "/api/current-source", { source_id: bookId })).source;
    store("lc.current", current);
  } catch (e) {
    if (!(e instanceof OfflineError)) throw e;
    const cached = load("lc.current", null);
    current = cached && cached.id === bookId ? cached : load("lc.books", []).find((b) => b.id === bookId);
    if (!current) throw e;
  }

  const saved = load(DRAFT_KEY, null);
  const draft = saved && saved.source_id === current.id ? saved
    : { word: "", sentence: "", page: current.last_page || "", client_id: uid(), source_id: current.id };
  draft.client_id = draft.client_id || uid();
  // What the user picked for this word; reset whenever the word changes.
  let pick = draft.pick || null; // {kind:'existing', sense_id} | {kind:'dict', sense} | {kind:'own'}
  let linkTo = draft.link_to || null; // {id, headword} when "same word as ..." is accepted
  let baseForm = draft.base_form || null; // dictionary's base form, e.g. ameliorate
  let lastLookup = null;
  let prior = null;

  let pageText = draft.page_text || ""; // text read from a photo of the page
  let fromPhoto = !!draft.from_photo; // the sentence was filled in from that text
  const saveDraft = () => store(DRAFT_KEY, {
    ...draft, word: word.value, sentence: sentence.value, page: page.value, page_text: pageText, from_photo: fromPhoto,
    pick, link_to: linkTo, base_form: baseForm, own: own.value, own_pos: ownPos.value, ai_sense: aiSense,
  });

  const language = current.language || "en";
  const lang = language === "en" ? undefined : language;
  const word = h("input", { id: "word", name: "word", autocomplete: "off", autocapitalize: "none", autocorrect: "off",
    spellcheck: "false", enterkeyhint: "next", maxlength: "100", value: draft.word, lang,
    dir: language === "ur" ? "rtl" : "auto", placeholder: language === "hi" ? "e.g. ज़िद्दी" : language === "ur" ? "مثلاً کتاب" : "e.g. obdurate" });
  // AI meanings (Hindi books, only when the admin added an Anthropic key).
  let aiOn = false;
  let aiSense = draft.ai_sense || null;
  if (language !== "en") {
    api("GET", "/api/session").then((s) => { aiOn = !!s.page_reader; if (lastLookup) renderLookup(lastLookup); }, () => {});
  }
  const page = h("input", { id: "page", name: "page", inputmode: "numeric", autocomplete: "off", enterkeyhint: "next",
    maxlength: "20", value: draft.page });
  const sentence = h("textarea", { id: "sentence", name: "sentence", dir: language === "ur" ? "rtl" : "auto", maxlength: "2000", enterkeyhint: "done", lang,
    placeholder: "Type or paste the sentence where you met it" });
  sentence.value = draft.sentence;
  const own = h("textarea", { id: "own-meaning", name: "own", rows: "2", maxlength: "2000",
    placeholder: "What it means in this sentence" });
  own.value = draft.own || "";
  const ownPos = h("input", { id: "own-pos", name: "own_pos", maxlength: "40", placeholder: "noun, verb, adjective… (optional)",
    value: draft.own_pos || "" });
  const ownBox = h("div", { hidden: pick?.kind !== "own" }, h("label", { for: "own-meaning" }, "Your meaning"), own,
    h("label", { for: "own-pos" }, "Part of speech"), ownPos);
  const results = h("div", { id: "lookup" });

  // -- photo of the page: read on the device, then tap the word -------------------------
  const photoInput = h("input", { type: "file", accept: "image/*", id: "photo-input", hidden: true });
  const photoBtn = h("button", { type: "button", class: "link", id: "photo-btn" }, "Scan the page");
  const photoPanel = h("div", { id: "photo-panel", class: "card", hidden: true });
  photoBtn.addEventListener("click", async () => {
    const shot = await takePhoto({ title: "Hold the page flat and fill the frame" });
    if (shot) readImage(shot);
  });
  photoInput.addEventListener("change", () => {
    const file = photoInput.files[0];
    photoInput.value = "";
    if (file) readImage(file);
  });
  async function readImage(file) {
    photoPanel.hidden = false;
    const label = h("p", { class: "muted small", id: "photo-progress" }, "Getting the text reader ready…");
    const bar = h("progress", { max: "1", value: "0" });
    photoPanel.replaceChildren(label, bar);
    try {
      let read = null;
      // The AI reader (when the admin turned it on) reads real book photos far better;
      // if it is off, offline or fails, the phone reads the page itself as before.
      const ai = navigator.onLine && await api("GET", "/api/session").then((s) => s.page_reader, () => false);
      if (ai) {
        label.textContent = "Reading the page with AI…";
        bar.removeAttribute("value");
        try { read = await readPhotoWithAI(file); }
        catch (e) {
          photoPanel.replaceChildren(h("p", { class: "muted small", id: "ai-fallback" }, `${e.message} Reading it on this device instead.`), label, bar);
          bar.value = 0;
        }
      }
      if (read === null && !OCR_LANGS[language]) throw new Error("For Urdu, type or paste the sentence, or use the optional AI page reader.");
      if (read === null) read = await readPhoto(file, (f, l) => { bar.value = f; label.textContent = l; }, OCR_LANGS[language] || "eng");
      const text = read.text;
      // The photo shows which page they are on: fill it in, so they needn't type it.
      if (read.page) page.value = read.page;
      if (text.replace(/[^\p{L}]/gu, "").length < 3) throw new Error("No text found in that photo. Try again closer to the page, in good light.");
      pageText = text;
      saveDraft();
      renderPage({ autoPick: true });
    } catch (e) {
      photoPanel.replaceChildren(h("p", { class: "field-error", id: "photo-error" }, e.message || "Couldn't read that photo."));
    }
  }

  function useSentence(text) {
    sentence.value = text;
    fromPhoto = true;
    saveDraft();
    updateSaveLabel();
  }

  function renderPage({ autoPick = false } = {}) {
    if (!pageText) { photoPanel.hidden = true; photoPanel.replaceChildren(); return; }
    photoPanel.hidden = false;
    const w = word.value.trim();
    const matches = w ? findSentences(pageText, w) : [];
    let status;
    if (w && matches.length === 1) {
      if (autoPick && (!sentence.value.trim() || fromPhoto)) useSentence(matches[0]);
      status = `Found “${w}” in the photo; the sentence is filled in below.`;
    } else if (w && matches.length > 1) {
      status = `“${w}” is in ${matches.length} sentences. Tap the one you read:`;
    } else if (w) {
      status = `Couldn't find “${w}” in the photo. Tap the word in the text, or the sentence you read:`;
    } else {
      status = "Tap the word you looked up:";
    }
    const list = h("div", { class: "page-text", id: "page-text" });
    for (const text of w && matches.length > 1 ? matches : splitSentences(pageText)) {
      const p = h("p", { class: "page-sentence sentence" + (sentence.value.trim() === text ? " chosen" : "") });
      for (const t of tokens(text)) {
        if (!t.word) { p.append(t.text); continue; }
        const at = t.text.indexOf(t.word);
        const b = h("button", { type: "button", class: "page-word" }, t.word);
        b.addEventListener("click", () => {
          word.value = t.word;
          pick = null; linkTo = null; baseForm = null;
          useSentence(text);
          doLookup(true);
        });
        p.append(t.text.slice(0, at), b, t.text.slice(at + t.word.length));
      }
      p.addEventListener("click", (e) => { if (e.target === p) { useSentence(text); renderPage(); } });
      list.append(p);
    }
    const again = h("button", { type: "button", class: "link", id: "photo-again" }, "Another photo");
    again.addEventListener("click", () => photoBtn.click());
    const clear = h("button", { type: "button", class: "link", id: "photo-clear" }, "Remove");
    clear.addEventListener("click", () => { pageText = ""; saveDraft(); renderPage(); });
    photoPanel.replaceChildren(h("p", { id: "photo-status" }, status),
      h("details", { open: !(w && matches.length === 1) }, h("summary", {}, "Text from the photo"), list),
      h("div", { class: "actions" }, again, clear));
  }
  const error = h("div", { class: "field-error", role: "alert" });
  const saveBtn = h("button", { type: "submit", class: "primary block", id: "save" }, "Save word");

  // The button always says "Save word". A hint above it points to the meanings, which
  // can be hidden below the phone keyboard; saving without one is still allowed.
  const hint = h("p", { class: "hint", id: "meaning-hint", hidden: true });
  let busy = false;
  const updateSaveLabel = () => {
    if (!busy) saveBtn.textContent = "Save word";
    const chosen = pick && (pick.kind !== "own" || own.value.trim());
    const hasSenses = lastLookup && (lastLookup.dictionary.status === "ok" || lastLookup.existing?.senses.length);
    if (!word.value.trim() || chosen || !lastLookup) { hint.hidden = true; return; }
    hint.textContent = hasSenses
      ? "↑ Tap the meaning that fits your sentence, or save now and choose it later."
      : "No meaning yet: write your own above, or save now and add it later.";
    hint.hidden = false;
  };

  function choose(newPick, button, { focus = true } = {}) {
    pick = newPick;
    results.querySelectorAll(".sense").forEach((b) => b.setAttribute("aria-pressed", b === button ? "true" : "false"));
    ownBox.hidden = pick?.kind !== "own";
    if (pick?.kind === "own" && focus) own.focus();
    updateSaveLabel();
    saveDraft();
  }

  function senseButton(s, newPick, extra) {
    const selected = pick && JSON.stringify(pick) === JSON.stringify(newPick);
    const b = h("button", { type: "button", class: "sense", "aria-pressed": selected ? "true" : "false" },
      s.part_of_speech ? h("span", { class: "pos" }, s.part_of_speech) : null, s.definition,
      s.example ? h("span", { class: "example" }, `“${s.example}”`) : null, extra || null);
    b.addEventListener("click", () => choose(newPick, b));
    return b;
  }

  function needsGuess(card) {
    return card && draft.recallAnswer?.context !== card.context;
  }
  function showGuess(card) {
    recent.hidden = true;
    ownBox.hidden = hint.hidden = true;
    results.replaceChildren(h("p", {id:"met-before"}, `You've met “${card.headword}” before: ${where(card.page, card.title)}`),
      recall.encounter(card, draft.guessInput, text => { draft.guessInput = text; saveDraft(); }, attempt => {
        draft.recallAnswer = {context:card.context, attempt};
        draft.guessInput = "";
        saveDraft();
        renderLookup(lastLookup || {existing:null, similar:[], dictionary:{status:"off"}});
      }));
  }

  let pressingSave = false;
  let pendingRender = null;
  function renderLookup(r) {
    if (pressingSave) {
      pendingRender = r;
      return;
    }
    results.replaceChildren();
    if (!r) return;
    prior = r.previous || (linkTo && r.similar_previous) || prior;
    if (needsGuess(prior)) { showGuess(prior); return; }
    recent.hidden = false;
    if (prior && draft.recallAnswer) results.append(recall.answer(prior, draft.recallAnswer.attempt));
    const existing = r.existing;
    if (existing) {
      const encs = existing.encounters;
      const first = encs[0];
      results.append(h("div", { class: "notice", id: "met-before" },
        h("strong", {}, `You've met “${existing.headword}” before`), ": ",
        where(first.page, first.source_title),
        encs.length > 1 ? ` and ${encs.length - 1} more time${encs.length > 2 ? "s" : ""}` : "", ". ",
        h("a", { href: `#/words/${existing.id}` }, "See all")));
      if (existing.senses.length) {
        results.append(h("h2", {}, "Meanings you chose before"));
        const ul = h("div", { class: "senses" });
        for (const s of existing.senses) ul.append(senseButton(s, { kind: "existing", sense_id: s.id }));
        results.append(ul);
      }
    } else if (r.similar.length) {
      const sim = r.similar[0];
      const yes = h("button", { type: "button", class: "link", id: "link-similar" },
        linkTo ? `✓ Adding to “${sim.headword}”` : `Yes, add it to “${sim.headword}”`);
      yes.addEventListener("click", async () => {
        const term = word.value;
        const target = linkTo ? null : sim;
        const previous = target && (r.similar_previous || await recall.previous(target.headword, language));
        if (term !== word.value) return;
        linkTo = target;
        prior = previous;
        renderLookup(lastLookup);
        saveDraft();
      });
      results.append(h("div", { class: "notice", id: "similar" },
        "You saved ", h("a", { href: `#/words/${sim.id}` }, sim.headword), ". Same word in another form? ", yes));
      if (!linkTo && !draft.distinct) {
        recent.hidden = ownBox.hidden = hint.hidden = true;
        const separate = h("button", {type:"button", class:"link"}, "Save as a separate word");
        separate.onclick = () => {
          draft.distinct = true;
          baseForm = "";
          saveDraft();
          renderLookup(r);
        };
        results.append(separate);
        return;
      }
    }

    const d = r.dictionary;
    if (!existing && !linkTo && d.status === "ok" && d.matched && d.matched.toLowerCase() !== r.key) {
      const toggle = h("input", { type: "checkbox", id: "use-base", checked: baseForm === d.matched || baseForm === null });
      if (baseForm === null) baseForm = d.matched;
      toggle.addEventListener("change", () => { baseForm = toggle.checked ? d.matched : ""; saveDraft(); });
      results.append(h("label", { class: "notice", for: "use-base", style: "font-weight:400;display:flex;gap:8px;align-items:center" },
        toggle, h("span", {}, `Save as “${d.matched}” (the form in your book, “${r.word}”, is kept with the sentence)`)));
    }

    if (d.status === "ok") {
      const entry = d.entries[0];
      const all = d.entries.flatMap((e) => e.senses.map((s) => ({ ...s, _phonetic: e.phonetic, _audio: e.audio_url })));
      const phon = d.entries.map((e) => e.phonetic).find(Boolean);
      results.append(h("h2", {}, existing ? "Dictionary meanings" : "Which meaning fits your sentence?",
        phon ? h("span", { class: "phonetic" }, `  ${phon}`) : null));
      const ul = h("div", { class: "senses", id: "dict-senses" });
      const shown = 6;
      all.forEach((s, i) => {
        const b = senseButton(s, { kind: "dict", sense: { part_of_speech: s.part_of_speech, definition: s.definition, example: s.example } });
        if (i >= shown) b.hidden = true;
        ul.append(b);
      });
      results.append(ul);
      if (all.length > shown) {
        const more = h("button", { type: "button", class: "link" }, `Show all ${all.length} meanings`);
        more.addEventListener("click", () => { ul.querySelectorAll(".sense").forEach((b) => (b.hidden = false)); more.remove(); });
        results.append(more);
      }
      results.dataset.phonetic = phon || "";
      results.dataset.audio = d.entries.map((e) => e.audio_url).find(Boolean) || "";
      void entry;
    } else if (d.status === "not_found") {
      results.append(h("div", { class: "notice warn", id: "dict-status" },
        h("strong", {}, "Not in the dictionary. "), "Write the meaning in your own words below."));
    } else if (d.status === "off") {
      results.append(h("div", { class: "notice", id: "dict-status" }, "Dictionary lookups are off. Write the meaning in your own words."));
    } else {
      results.append(h("div", { class: "notice warn", id: "dict-status" },
        h("strong", {}, "Couldn't reach the dictionary. "),
        "You can still save: write your own meaning, or save now and add the meaning later."));
    }
    if (r.contains_word === false) {
      results.append(h("div", { class: "notice warn", id: "not-in-sentence" },
        h("strong", {}, "Check the sentence: "), `it doesn't seem to contain “${r.word}”.`));
    }
    if (aiSense) {
      results.append(h("div", { class: "senses", id: "ai-senses" },
        senseButton(aiSense, { kind: "ai", sense: aiSense }, h("span", { class: "example" }, "From AI, for this sentence"))));
    } else if (aiOn && language !== "en") {
      const aiBtn = h("button", { type: "button", class: "link", id: "ai-meaning" }, "✨ Ask AI what it means in this sentence");
      aiBtn.addEventListener("click", async () => {
        if (!sentence.value.trim()) { error.textContent = "Add the sentence first: the meaning depends on it."; sentence.focus(); return; }
        aiBtn.disabled = true;
        aiBtn.textContent = "Asking AI…";
        try {
          const res = await api("POST", "/api/ai-meaning", { word: word.value, sentence: sentence.value, language }, { timeout: 30000 });
          aiSense = { part_of_speech: res.sense.part_of_speech, definition: res.sense.definition, example: "" };
          pick = { kind: "ai", sense: aiSense };
          saveDraft();
          renderLookup(lastLookup);
        } catch (e) {
          aiBtn.replaceWith(h("div", { class: "notice warn", id: "ai-error" }, e.message, " Write your own meaning instead."));
        }
      });
      results.append(aiBtn);
    }
    const ownBtn = h("button", { type: "button", class: "sense", id: "write-own", "aria-pressed": pick?.kind === "own" ? "true" : "false" },
      "✎ Write my own meaning");
    ownBtn.addEventListener("click", () => choose({ kind: "own" }, ownBtn));
    results.append(ownBtn);
    // Open "your meaning" when there is nothing to pick, but never move the cursor:
    // the user may still be typing the sentence.
    if (d.status !== "ok" && !existing?.senses.length && !pick) choose({ kind: "own" }, ownBtn, { focus: false });
    updateSaveLabel();
  }

  let lookupSeq = 0;
  let lookedUp = "";
  async function doLookup(force = false) {
    const term = word.value.trim();
    if (!term || (term === lookedUp && !force)) return;
    lookedUp = term;
    if (pageText) renderPage({ autoPick: true });
    const seq = ++lookupSeq;
    results.replaceChildren(h("div", { class: "spinner" }, "Looking up meanings…"));
    lastLookup = null;
    updateSaveLabel();
    try {
      const r = await api("POST", "/api/lookup",
        { word: term, language, sentence: sentence.value.slice(0, 1500) }, { timeout: 9000 });
      if (seq !== lookupSeq) return;
      lastLookup = r;
      recall.cacheCard(recall.key(), r.previous);
      renderLookup(r);
    } catch (e) {
      if (seq !== lookupSeq) return;
      if (e instanceof OfflineError) prior = recall.cached(term, language);
      lastLookup = { word: term, key: term.toLowerCase(), existing: null, similar: [], contains_word: null,
        dictionary: { status: "error", entries: [] } };
      renderLookup(lastLookup);
      if (e instanceof ApiError) error.textContent = e.message;
    }
  }

  let debounce;
  word.addEventListener("input", () => {
    draft.distinct = false;
    lookupSeq++; lastLookup = null; prior = null; draft.recallAnswer = null; draft.guessInput = ""; recent.hidden = true; results.replaceChildren(); ownBox.hidden = true;
    pick = null; linkTo = null; baseForm = null; aiSense = null; error.textContent = "";
    clearTimeout(debounce);
    if (!word.value.trim()) { results.replaceChildren(); lookedUp = ""; }
    else debounce = setTimeout(() => doLookup(), 700);
    saveDraft();
  });
  // Tapping Save straight after typing the word must save, not start a lookup: the
  // lookup would push the button down mid-tap and the tap would be lost.
  saveBtn.addEventListener("pointerdown", () => {
    pressingSave = true;
    clearTimeout(debounce);
    function finishPress() {
      window.removeEventListener("pointerup", finishPress);
      window.removeEventListener("pointercancel", finishPress);
      pressingSave = false;
      const pending = pendingRender;
      pendingRender = null;
      // Deliver the click before a late dictionary result can move its target.
      requestAnimationFrame(() => {
        if (pending && pending === lastLookup && !busy && word.value.trim()) renderLookup(pending);
      });
    }
    window.addEventListener("pointerup", finishPress);
    window.addEventListener("pointercancel", finishPress);
  });
  word.addEventListener("change", () => { if (!pressingSave) doLookup(); });
  word.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); page.focus(); doLookup(); } });
  page.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); sentence.focus(); } });
  sentence.addEventListener("input", () => { fromPhoto = false; });
  for (const el of [page, sentence, own, ownPos]) el.addEventListener("input", () => { saveDraft(); updateSaveLabel(); });

  async function submit(ev) {
    ev.preventDefault();
    if (busy) return;
    clearTimeout(debounce);
    error.textContent = "";
    if (!word.value.trim()) { error.textContent = "Please enter the word."; word.focus(); return; }
    if (!sentence.value.trim()) { error.textContent = "Please add the sentence where you met it."; sentence.focus(); return; }
    if (lastLookup?.similar?.length && !lastLookup.existing && !linkTo && !draft.distinct) {
      error.textContent = "Choose the saved word or save this as a separate word.";
      return;
    }
    busy = true;
    saveBtn.disabled = true;
    saveBtn.textContent = "Saving…";
    try {
      const term = word.value.trim();
      const matched = lastLookup?.word === term && lastLookup?.dictionary?.status !== "error";
      if (!matched && !prior) prior = await recall.previous(linkTo?.headword || term, language);
      if (needsGuess(prior) || word.value.trim() !== term) {
        if (word.value.trim() === term) showGuess(prior);
        busy=false; saveBtn.disabled=false; updateSaveLabel(); return;
      }
    } catch (e) {
      busy=false; saveBtn.disabled=false; updateSaveLabel(); error.textContent=e.message; return;
    }
    let sense = null;
    if (pick?.kind === "existing") sense = { sense_id: pick.sense_id };
    else if (pick?.kind === "dict") sense = { ...pick.sense, origin: "dictionary" };
    else if (pick?.kind === "ai") sense = { ...pick.sense, origin: "ai" };
    else if (pick?.kind === "own" && own.value.trim()) sense = { definition: own.value, part_of_speech: ownPos.value, origin: "user" };
    const payload = {
      client_id: draft.client_id,
      source_id: current.id,
      word: word.value,
      page: page.value,
      sentence: sentence.value,
      sense,
      word_id: linkTo ? linkTo.id : null,
      headword: lastLookup?.existing || linkTo ? null : baseForm || lastLookup?.headword || null,
      phonetic: results.dataset.phonetic || "",
      audio_url: results.dataset.audio || "",
    };
    let r;
    if (!outbox.add(payload, current)) {
      try {
        r = await api("POST", "/api/encounters", payload);
      } catch (e) {
        busy = false;
        saveBtn.disabled = false;
        updateSaveLabel();
        error.textContent = e instanceof OfflineError
          ? "This phone couldn't store the save. Keep this form open and retry when connected."
          : e.message;
        return;
      }
    } else {
      if (flushing) await flushing; // a sync already running may have started before this save
      const res = await flushOutbox();
      r = res[payload.client_id];
    }
    busy = false;
    saveBtn.disabled = false;
    if (r instanceof Error) {
      outbox.remove(payload.client_id);
      error.textContent = r.message;
      updateSaveLabel();
      return;
    }
    // Clear the form in place, at once. Rebuilding the screen waited for the network,
    // and anything typed for the next word in the meantime was wiped.
    draft.client_id = uid();
    draft.distinct=false; prior=null; draft.recallAnswer=null; draft.guessInput=""; recent.hidden=false;
    word.value = ""; sentence.value = ""; own.value = ""; ownPos.value = "";
    pick = null; linkTo = null; baseForm = null; lastLookup = null; lookedUp = ""; fromPhoto = false;
    clearTimeout(debounce);
    lookupSeq++; // ignore a lookup still in flight for the saved word
    results.replaceChildren();
    ownBox.hidden = true;
    saveDraft();
    updateSaveLabel();
    if (pageText) renderPage();
    loadRecent(recent, current.id);
    word.focus();
    if (!r) {
      toast("No connection. Saved on this phone; it will sync by itself.", 5000);
    } else {
      const prev = r.previous_encounters;
      let msg = `Saved “${r.word.headword}”.`;
      if (prev.length) msg += ` Met before: ${where(prev[0].page, prev[0].source_title)}${prev.length > 1 ? ` (+${prev.length - 1})` : ""}.`;
      if (r.contains_word === false) msg += " The sentence doesn't seem to contain it — check for a typo.";
      toast(msg, prev.length || r.contains_word === false ? 6000 : 3500);
    }
  }

  const recent = h("div", { id: "recent" });
  loadRecent(recent, current.id);

  const form = h("form", { id: "capture", onsubmit: submit, novalidate: true },
    h("div", { class: "row" },
      h("div", { class: "grow" }, h("label", { for: "word" }, "Word or phrase"), word),
      h("div", { class: "page" }, h("label", { for: "page" }, "Page"), page)),
    h("div", { class: "label-row" }, h("label", { for: "sentence" }, "Sentence"), photoBtn), photoInput, photoPanel, sentence,
    results, ownBox, hint, error, saveBtn);

  const node = h("div", {}, bookBar(current), form, recent);
  if (pageText) renderPage();
  if (draft.word) setTimeout(() => doLookup(), 0);
  updateSaveLabel();
  if (!draft.word) setTimeout(() => word.focus({ preventScroll: true }), 0);
  return node;
}

async function loadRecent(box, sourceId) {
  const pending = outbox.mine().filter((i) => i.payload.source_id === sourceId);
  let rows = [];
  try { rows = await api("GET", `/api/recent?source_id=${sourceId}&limit=5`); } catch (_) { /* offline */ }
  if (!rows.length && !pending.length) return;
  const ul = h("ul", { class: "list card", style: "padding:0" });
  for (const p of pending) {
    ul.append(h("li", {}, h("a", { class: "item", href: "#/more" },
      h("div", { class: "head" }, p.payload.word),
      h("div", { class: "meta" }, p.error ? `Not saved: ${p.error}` : "Waiting to sync"))));
  }
  for (const r of rows) {
    ul.append(h("li", {}, h("a", { class: "item", href: `#/words/${r.word_id}` },
      h("div", { class: "head" }, r.headword, r.page ? h("span", { class: "muted" }, `  p.${r.page}`) : null),
      h("div", { class: "def" }, r.definition || h("span", { class: "muted" }, "No meaning chosen yet")))));
  }
  box.replaceChildren(h("h2", {}, "Saved from this book"), ul);
}

function bookBar(current) {
  const change = h("button", { type: "button", id: "change-book" }, "Change");
  change.addEventListener("click", () => openBookPicker(current));
  return h("div", { class: "card book-bar" },
    h("a", { href: `#/books/${current.id}`, class: "book-bar-link" }, coverEl(current, "thumb"),
      h("div", {}, h("div", { class: "muted small" }, "Saving words from"),
        h("div", { class: "title", id: "current-book" }, current.title),
        current.author ? h("div", { class: "muted small" }, current.author) : null)),
    change);
}

async function openBookPicker(current) {
  let books;
  try { books = await api("GET", "/api/sources"); } catch (e) { toast(e.message); return; }
  const dlg = h("dialog", { id: "book-picker" });
  const list = h("div", { class: "senses" });
  for (const b of books) {
    const btn = h("button", { type: "button", class: "sense", "aria-pressed": b.id === current?.id ? "true" : "false" },
      h("strong", {}, b.title), b.author ? h("span", { class: "example" }, b.author) : null);
    btn.addEventListener("click", async () => {
      try {
        store(DRAFT_KEY, undefined);
        dlg.close();
        location.hash = `#/books/${b.id}/save`;
      } catch (e) { toast(e.message); }
    });
    list.append(btn);
  }
  const cancel = h("button", { type: "button" }, "Cancel");
  cancel.addEventListener("click", () => dlg.close());
  dlg.append(h("h1", {}, "Which book are you reading?"), list,
    h("div", { class: "actions" }, h("a", { class: "button", href: "#/books?new", onclick: () => dlg.close() }, "＋ Add a book"), cancel));
  dlg.addEventListener("close", () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
}

// Scan a book's cover to fill in its title and author. Reads the cover with the AI
// reader when the admin turned it on (else on this device), then looks the words up
// online for the real title and author. Nothing is saved: the reader checks the form.
// Only the title and author come from the photo; the book's cover always comes from the
// online search once it's added (a phone photo in dim light makes a poor cover).
function coverScanner(t, a, l) {
  const input = h("input", { type: "file", accept: "image/*", id: "cover-input", hidden: true });
  const btn = h("button", { type: "button", class: "link", id: "scan-cover" }, "Scan the cover");
  const status = h("div", { id: "cover-scan", role: "status", "aria-live": "polite" });
  btn.addEventListener("click", async () => {
    const shot = await takePhoto({ title: "Fit the book's cover in the frame" });
    if (shot) scan(shot);
  });
  input.addEventListener("change", () => {
    const file = input.files[0];
    input.value = "";
    if (file) scan(file);
  });
  const fill = (book) => {
    t.value = book.title || "";
    a.value = book.author || "";
    if (/\p{Script=Devanagari}/u.test(t.value) && l.querySelector("option[value=hi]")) l.value = "hi";
  };
  async function scan(file) {
    btn.disabled = true;
    const label = h("p", { class: "muted small" }, "Reading the cover…");
    status.replaceChildren(label);
    try {
      let text = "", read = null;
      const online = navigator.onLine;
      const ai = online && await api("GET", "/api/session").then((s) => s.page_reader, () => false);
      if (ai) {
        try { read = await readCoverWithAI(file); text = `${read.title}\n${read.author}`; }
        catch (e) { read = null; label.textContent = `${e.message} Reading it on this device instead…`; }
      }
      if (!read) {
        const r = await readPhoto(file, (f) => { label.textContent = f ? `Reading the cover… ${Math.round(f * 100)}%` : "Getting the text reader ready…"; }, OCR_LANGS[l.value] || "eng");
        text = r.raw || r.text;
        read = { title: guessTitle(text), author: "" };
      }
      if (!read.title && text.replace(/[^\p{L}]/gu, "").length < 3) throw new Error("No title found in that photo. Try again closer to the cover, in good light, or type the title.");
      let matches = [], looked = false;
      if (online) {
        try {
          const r = await api("POST", "/api/book-lookup", { text }, { timeout: 20000 });
          matches = r.matches; looked = r.enabled;
        } catch { /* offline or slow: keep what was read */ }
      }
      if (matches.length) {
        fill(matches[0]);
        const others = matches.slice(1).map((m) => {
          const b = h("button", { type: "button", class: "chip cover-match" }, m.author ? `${m.title} · ${m.author}` : m.title);
          b.addEventListener("click", () => { fill(m); t.focus(); });
          return b;
        });
        status.replaceChildren(h("p", { class: "small", id: "cover-found" }, "Found it. Check the title and author, then add the book."),
          ...(others.length ? [h("p", { class: "muted small" }, "Not this one?"), h("div", { class: "chips" }, ...others)] : []));
      } else {
        fill(read);
        const why = !online ? "You're offline, so the book couldn't be looked up."
          : looked ? "No match found online." : "Looking books up online is turned off on this server.";
        status.replaceChildren(h("p", { class: "small", id: "cover-no-match" }, `${why} The title is what the photo shows: check it and the author.`));
      }
      t.focus();
    } catch (e) {
      status.replaceChildren(h("p", { class: "field-error", id: "cover-scan-error" }, e.message || "Couldn't read that photo."));
    } finally { btn.disabled = false; }
  }
  return h("div", { class: "cover-scanner" }, btn, input, status);
}

function bookForm({ title = "", author = "", language = "en", submitLabel, onSave, scan = false }) {
  const t = h("input", { id: "book-title", name: "title", maxlength: "300", value: title, autocomplete: "off", enterkeyhint: "next" });
  const a = h("input", { id: "book-author", name: "author", maxlength: "300", value: author, autocomplete: "off" });
  const l = h("select", { id: "book-language", name: "language" },
    ...Object.entries(LANGUAGES).map(([code, name]) => h("option", { value: code, selected: code === language }, name)));
  const err = h("div", { class: "field-error", role: "alert" });
  const btn = h("button", { type: "submit", class: "primary block" }, submitLabel);
  let busy = false;
  const scanner = scan ? coverScanner(t, a, l) : null;
  const form = h("form", { class: "book-form", novalidate: true }, ...(scanner ? [scanner] : []), h("label", { for: "book-title" }, "Title"), t,
    h("label", { for: "book-author" }, "Author"), a,
    h("label", { for: "book-language" }, "Language of the book"), l,
    h("p", { class: "muted small" }, "Meanings are always in English."), err, btn);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (busy) return;
    if (!t.value.trim()) { err.textContent = "Please enter the title."; t.focus(); return; }
    busy = true; btn.disabled = true;
    try { await onSave(t.value, a.value, l.value); } catch (ex) { err.textContent = ex.message; } finally { busy = false; btn.disabled = false; }
  });
  return form;
}

function firstBookView() {
  const form = bookForm({
    submitLabel: "Start reading",
    scan: true,
    onSave: async (title, author, language) => {
      const b = await createBook(title, author, "reading", language);
      location.hash = `#/books/${b.id}/save`;
    },
  });
  return h("section", { "aria-labelledby": "opening-title" },
    h("div", { class: "opening wrap" },
      h("div", { class: "frontispiece", "data-enter": "" },
        h("img", { src: "/static/library.webp", alt: "" }),
        h("h1", { id: "opening-title" }, "What are you reading?"),
        h("p", {}, "Every word you save stays with its sentence, book and page.")),
      h("div", { class: "first-form" },
        h("h2", {}, "Add your first book"),
        h("p", { id: "book-list", class: "muted" }, "No books yet. Start with the one you're reading."),
        form)));
}

async function createBook(title, author, shelf = "reading", language = "en") {
  try {
    return await api("POST", "/api/sources", { title, author, shelf, language });
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) {
      await api("PATCH", `/api/sources/${e.data.source_id}`, { shelf });
      return { id: e.data.source_id };
    }
    throw e;
  }
}

// ---------------------------------------------------------------------------------
// Covers: the real cover when the server found or was given one, otherwise one drawn
// from the title, so every book on the shelf has a face.

// Distinct, muted cloth-binding colours: brick, ochre, olive, forest, teal, navy, plum, wine, rust, slate.
const COVER_HUES = [6, 40, 75, 140, 178, 220, 270, 330, 22, 200];

function hashOf(text) {
  let x = 2166136261; // FNV-1a, then a final mix, so similar titles get different colours
  for (const c of text) x = Math.imul(x ^ c.codePointAt(0), 16777619);
  x = Math.imul(x ^ (x >>> 15), 2246822507);
  return (x ^ (x >>> 13)) >>> 0;
}

function drawnCover(b) {
  const hue = COVER_HUES[hashOf(b.title + "|" + (b.author || "")) % COVER_HUES.length];
  // A long single word ("Middlemarch") shrinks to fit instead of breaking mid-word.
  const longest = Math.max(...b.title.split(/\s+/).map((w) => w.length));
  const fit = Math.min(1, 8 / Math.max(longest, 1)).toFixed(2);
  return h("div", { class: "cover-art drawn", style: `--hue:${hue};--fit:${fit}` },
    h("span", { class: "drawn-title" }, b.title),
    b.author ? h("span", { class: "drawn-author" }, b.author) : null);
}

function coverEl(b, size = "") {
  const box = h("div", { class: `cover ${size}`.trim(), "aria-hidden": "true" });
  if (b.cover) {
    const img = h("img", { class: "cover-art", alt: "", loading: "lazy", decoding: "async",
      src: `/api/sources/${b.id}/cover?v=${encodeURIComponent(b.updated_at || "")}` });
    img.addEventListener("error", () => img.replaceWith(drawnCover(b)));
    box.append(img);
  } else {
    box.append(drawnCover(b));
  }
  return box;
}

const SHELF_NAMES = { reading: "Reading now", want: "Want to read", finished: "Finished" };
const SHELF_ORDER = ["reading", "want", "finished"];

function bookTile(b) {
  const words = b.word_count ? `${b.word_count} word${b.word_count === 1 ? "" : "s"}` : "No words yet";
  return h("a", { class: "book", href: `#/books/${b.id}`, "data-book": b.id },
    coverEl(b),
    h("span", { class: "book-name" }, b.title),
    h("span", { class: "book-meta" }, [b.author, words].filter(Boolean).join(" · ")));
}

function shelfPicker(value, onChange) {
  const group = h("div", { class: "segmented", role: "radiogroup", "aria-label": "Shelf" });
  for (const key of SHELF_ORDER) {
    const btn = h("button", { type: "button", role: "radio", "aria-checked": key === value ? "true" : "false",
      "data-shelf": key }, SHELF_NAMES[key]);
    btn.addEventListener("click", () => {
      group.querySelectorAll("button").forEach((x) => x.setAttribute("aria-checked", x === btn ? "true" : "false"));
      onChange(key);
    });
    group.append(btn);
  }
  return group;
}

// ---------------------------------------------------------------------------------
// Words

async function viewWords() {
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const q = h("input", { type: "search", id: "word-search", "aria-label": "Search your words", placeholder: "Search your words", value: params.get("q") || "",
    autocapitalize: "none", autocorrect: "off", spellcheck: "false" });
  const sort = h("select", { id: "word-sort", "aria-label": "Sort" },
    h("option", { value: "recent" }, "Recently met"), h("option", { value: "alpha" }, "A–Z"), h("option", { value: "count" }, "Most met"));
  sort.value = load("lc.sort", "recent");
  const list = h("ul", { class: "list", id: "word-list" });
  const count = h("p", { class: "muted", id: "word-count" });
  let seq = 0;
  async function refresh() {
    const my = ++seq;
    store("lc.sort", sort.value);
    try {
      const words = await api("GET", `/api/words?q=${encodeURIComponent(q.value.trim())}&sort=${sort.value}`);
      if (my !== seq) return;
      list.replaceChildren(...words.map(wordItem));
      count.textContent = q.value.trim() ? `${words.length} found` : `${words.length} word${words.length === 1 ? "" : "s"}`;
      if (!words.length) list.replaceChildren(h("li", { class: "empty" }, q.value.trim() ? "No saved word matches." :
        h("span", {}, "No words yet. ", h("a", { href: "#/" }, "Save your first word"), ".")));
    } catch (e) {
      if (my === seq) list.replaceChildren(errorView(e));
    }
  }
  let t;
  q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(refresh, 150); });
  sort.addEventListener("change", refresh);
  await refresh();
  return h("div", {}, h("h1", {}, "Your words"), h("div", { class: "row word-filters" }, h("div", { class: "grow" }, q), h("div", {}, sort)), count, list);
}

function wordItem(w) {
  return h("li", {}, h("a", { class: "item", href: `#/words/${w.id}` },
    h("div", { class: "head" }, w.headword),
    w.meaning ? h("div", { class: "def" }, w.meaning) : h("div", { class: "def muted" }, "No meaning chosen yet"),
    h("div", { class: "meta" }, `Met ${w.encounter_count}×` + (w.source_count > 1 ? ` in ${w.source_count} books` : ""))));
}

async function viewWord(id) {
  const w = await api("GET", `/api/words/${id}`);
  const box = h("div", { id: "word-page" });

  const play = w.audio_url ? h("button", { type: "button", class: "link", "aria-label": "Play pronunciation",
    onclick: () => new Audio(w.audio_url).play().catch(() => toast("Couldn't play the pronunciation.")) }, "▶ Listen") : null;
  const header = h("div", {}, h("h1", { id: "headword" }, w.headword),
    h("p", { class: "phonetic" }, w.phonetic || "", " ", play));

  const editBtn = h("button", { type: "button", id: "edit-word" }, "Edit word");
  editBtn.addEventListener("click", () => {
    const hw = h("input", { id: "edit-headword", value: w.headword, maxlength: "100", autocapitalize: "none" });
    const ph = h("input", { id: "edit-phonetic", value: w.phonetic, maxlength: "300", placeholder: "/ˈɒbdjʊrət/" });
    const err = h("div", { class: "field-error", role: "alert" });
    const form = h("form", { class: "card" }, h("label", { for: "edit-headword" }, "Word"), hw,
      h("label", { for: "edit-phonetic" }, "Pronunciation"), ph, err,
      h("div", { class: "actions" }, h("button", { type: "submit", class: "primary" }, "Save"),
        h("button", { type: "button", onclick: route }, "Cancel")));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await api("PATCH", `/api/words/${id}`, { headword: hw.value, phonetic: ph.value });
        route();
      } catch (ex) {
        err.replaceChildren(ex.message);
        if (ex instanceof ApiError && ex.status === 409 && ex.data.word_id) {
          const m = h("button", { type: "button", class: "link", id: "merge-now" }, `Merge into “${ex.data.headword}”`);
          m.addEventListener("click", () => mergeInto(id, ex.data.word_id));
          err.append(" ", m);
        }
      }
    });
    header.replaceWith(form);
    editBtn.hidden = true;
    hw.focus();
  });

  const delBtn = h("button", { type: "button", class: "danger", id: "delete-word" }, "Delete word");
  delBtn.addEventListener("click", async () => {
    const n = w.encounters.length;
    if (!confirm(`Delete “${w.headword}” and ${n === 1 ? "the 1 sentence" : `all ${n} sentences`} where you met it? This can't be undone.`)) return;
    try { await api("DELETE", `/api/words/${id}`); toast(`Deleted “${w.headword}”.`); location.hash = "#/words"; } catch (e) { toast(e.message); }
  });

  const mergeBtn = h("button", { type: "button", id: "merge-word" }, "Merge…");
  mergeBtn.addEventListener("click", async () => {
    const target = prompt(`Merge “${w.headword}” into which saved word? (e.g. the base form)`);
    if (!target) return;
    try {
      const r = await api("GET", `/api/lookup?word=${encodeURIComponent(target)}&language=${w.language || "en"}`);
      if (!r.existing) { toast(`You haven't saved “${target}”.`); return; }
      if (r.existing.id === id) { toast("That's this word."); return; }
      mergeInto(id, r.existing.id);
    } catch (e) { toast(e.message); }
  });

  // Meanings
  const meanings = h("div", { id: "meanings" });
  if (!w.senses.length) meanings.append(h("p", { class: "muted" }, "No meaning saved yet."));
  for (const s of w.senses) meanings.append(senseCard(s));
  const addMeaning = h("button", { type: "button", id: "add-meaning" }, "＋ Add a meaning");
  addMeaning.addEventListener("click", () => {
    addMeaning.replaceWith(senseForm({}, async (data) => { await api("POST", `/api/words/${id}/senses`, { ...data, origin: "user" }); route(); }));
  });

  // Encounters
  const encs = h("div", { id: "encounters" });
  for (const e of w.encounters) encs.append(encounterCard(e, w));

  box.append(header,
    h("div", { class: "actions" }, editBtn, mergeBtn, delBtn),
    h("h2", {}, `Where you met it (${w.encounters.length})`), encs,
    h("h2", {}, "Meanings"), meanings, addMeaning);
  return box;
}

async function mergeInto(id, intoId) {
  if (!confirm("Move every sentence and meaning onto the other word, and remove this one?")) return;
  try {
    await api("POST", `/api/words/${id}/merge`, { into_word_id: intoId });
    toast("Merged.");
    location.hash = `#/words/${intoId}`;
  } catch (e) { toast(e.message); }
}

function senseCard(s) {
  const card = h("div", { class: "card sense-card" },
    s.part_of_speech ? h("span", { class: "pos" }, s.part_of_speech) : null, s.definition,
    s.example ? h("span", { class: "example" }, `“${s.example}”`) : null,
    h("div", { class: "muted small" }, { user: "Your own meaning", ai: "From AI, for the sentence" }[s.origin] || "From the dictionary"));
  const edit = h("button", { type: "button", class: "link" }, "Edit");
  const del = h("button", { type: "button", class: "link danger" }, "Delete");
  edit.addEventListener("click", () => card.replaceWith(senseForm(s, async (data) => { await api("PATCH", `/api/senses/${s.id}`, data); route(); })));
  del.addEventListener("click", async () => {
    if (!confirm("Delete this meaning? Sentences that used it will have no meaning chosen.")) return;
    try { await api("DELETE", `/api/senses/${s.id}`); route(); } catch (e) { toast(e.message); }
  });
  card.append(h("div", { class: "actions" }, edit, del));
  return card;
}

function senseForm(s, onSave) {
  const d = h("textarea", { id: "sense-def", rows: "2", maxlength: "2000" }); d.value = s.definition || "";
  const p = h("input", { id: "sense-pos", maxlength: "40", value: s.part_of_speech || "", placeholder: "noun, verb…" });
  const x = h("input", { id: "sense-example", maxlength: "2000", value: s.example || "" });
  const err = h("div", { class: "field-error", role: "alert" });
  const form = h("form", { class: "card" }, h("label", { for: "sense-def" }, "Meaning"), d,
    h("label", { for: "sense-pos" }, "Part of speech"), p, h("label", { for: "sense-example" }, "Example (optional)"), x, err,
    h("div", { class: "actions" }, h("button", { type: "submit", class: "primary" }, "Save meaning"), h("button", { type: "button", onclick: route }, "Cancel")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!d.value.trim()) { err.textContent = "Please write the meaning."; return; }
    try { await onSave({ definition: d.value, part_of_speech: p.value, example: x.value }); } catch (ex) { err.textContent = ex.message; }
  });
  setTimeout(() => d.focus(), 0);
  return form;
}

function encounterCard(e, w) {
  const chosen = w.senses.find((s) => s.id === e.sense_id);
  const meaningSel = h("select", { "aria-label": "Meaning in this sentence", class: "meaning-select" },
    h("option", { value: "" }, "— No meaning chosen —"),
    ...w.senses.map((s) => h("option", { value: String(s.id) }, (s.part_of_speech ? `(${s.part_of_speech}) ` : "") + s.definition)));
  meaningSel.value = chosen ? String(chosen.id) : "";
  meaningSel.addEventListener("change", async () => {
    try {
      await api("PATCH", `/api/encounters/${e.id}`, meaningSel.value ? { sense: { sense_id: Number(meaningSel.value) } } : { clear_sense: true });
      toast("Meaning updated.");
    } catch (ex) { toast(ex.message); }
  });
  const card = h("div", { class: "card encounter", "data-id": e.id },
    h("p", {}, highlight(e.sentence, e.surface_form || w.headword)),
    h("p", { class: "muted small" }, [where(e.page, e.source_title), fmtDate(e.created_at)].filter(Boolean).join(" · "),
      e.surface_form && e.surface_form.toLowerCase() !== w.headword.toLowerCase() ? ` · as “${e.surface_form}”` : ""),
    e.contains_word ? null : h("p", { class: "muted small" }, "⚠ This sentence doesn't seem to contain the word."),
    w.senses.length ? meaningSel : h("p", { class: "muted small" }, "No meaning chosen yet."));
  const edit = h("button", { type: "button", class: "link edit-encounter" }, "Edit");
  const del = h("button", { type: "button", class: "link danger delete-encounter" }, "Delete");
  edit.addEventListener("click", () => card.replaceWith(encounterForm(e)));
  del.addEventListener("click", async () => {
    const last = w.encounters.length === 1;
    const msg = last ? `This is the only place you met “${w.headword}”. Deleting it deletes the word too. Continue?`
      : "Delete this sentence? This can't be undone.";
    if (!confirm(msg)) return;
    try {
      const r = await api("DELETE", `/api/encounters/${e.id}`);
      if (r.word_deleted) { toast(`Deleted “${w.headword}”.`); location.hash = "#/words"; } else route();
    } catch (ex) { toast(ex.message); }
  });
  card.append(h("div", { class: "actions" }, edit, del));
  return card;
}

function encounterForm(e) {
  const s = h("textarea", { id: "edit-sentence", maxlength: "2000" }); s.value = e.sentence;
  const p = h("input", { id: "edit-page", value: e.page, maxlength: "20", inputmode: "numeric" });
  const book = h("select", { id: "edit-book" }, h("option", { value: String(e.source_id) }, e.source_title));
  api("GET", "/api/sources").then((books) => {
    book.replaceChildren(...books.map((b) => h("option", { value: String(b.id) }, b.title)));
    book.value = String(e.source_id);
  }).catch(() => {});
  const err = h("div", { class: "field-error", role: "alert" });
  const form = h("form", { class: "card" }, h("label", { for: "edit-sentence" }, "Sentence"), s,
    h("div", { class: "row" }, h("div", { class: "grow" }, h("label", { for: "edit-book" }, "Book"), book),
      h("div", { class: "page" }, h("label", { for: "edit-page" }, "Page"), p)), err,
    h("div", { class: "actions" }, h("button", { type: "submit", class: "primary" }, "Save"), h("button", { type: "button", onclick: route }, "Cancel")));
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api("PATCH", `/api/encounters/${e.id}`, { sentence: s.value, page: p.value, source_id: Number(book.value) });
      route();
    } catch (ex) { err.textContent = ex.message; }
  });
  return form;
}

// ---------------------------------------------------------------------------------
// Books

async function viewShelves() {
  const books = await api("GET", "/api/sources");
  store("lc.books", books);
  if (!books.length) return firstBookView();

  const addBox = h("div", { id: "add-book" });
  const addBtn = h("button", { type: "button", class: "primary", id: "new-book" }, "＋ Add a book");
  const showForm = () => {
    let shelf = new URLSearchParams(location.hash.split("?")[1] || "").get("shelf") || "reading";
    const submitLabels = { reading: "Add and start reading", want: "Add to Want to read", finished: "Add to Finished" };
    const form = bookForm({
      submitLabel: submitLabels[shelf],
      scan: true,
      onSave: async (title, author, language) => {
        const b = await createBook(title, author, shelf, language);
        store(DRAFT_KEY, undefined);
        if (shelf === "reading") location.hash = `#/books/${b.id}/save`;
        else { toast(`Added to ${SHELF_NAMES[shelf]}.`); location.hash = "#/"; route(); }
      },
    });
    const submit = form.querySelector("button[type=submit]");
    form.prepend(h("label", {}, "Shelf"), shelfPicker(shelf, (v) => { shelf = v; submit.textContent = submitLabels[v]; }));
    addBox.replaceChildren(h("div", { class: "card" }, form));
    addBtn.hidden = true;
    addBox.querySelector("#book-title")?.focus();
  };
  addBtn.addEventListener("click", showForm);
  if (location.hash.includes("?new")) setTimeout(showForm, 0);

  // The book you're most likely holding: saving from it is one tap away.
  const reading = books.filter((b) => b.shelf === "reading");
  const hero = reading.length ? h("section", { class: "hero card", id: "continue" },
    coverEl(reading[0], "hero-cover"),
    h("div", { class: "hero-text" },
      h("div", { class: "muted small" }, "Continue reading"),
      h("a", { class: "hero-title", href: `#/books/${reading[0].id}` }, reading[0].title),
      reading[0].author ? h("div", { class: "muted small" }, reading[0].author) : null,
      h("a", { class: "button primary", id: "hero-save", href: `#/books/${reading[0].id}/save` }, "＋ Save a word"))) : null;

  const shelves = h("div", { id: "book-list" });
  for (const key of SHELF_ORDER) {
    const onShelf = books.filter((b) => b.shelf === key);
    const add = h("a", { class: "shelf-add", href: `#/?new&shelf=${key}`, "aria-label": `Add a book to ${SHELF_NAMES[key]}` }, "＋");
    shelves.append(h("section", { class: "shelf-section", "data-shelf": key },
      h("div", { class: "shelf-head" }, h("h2", {}, SHELF_NAMES[key], h("span", { class: "count" }, String(onShelf.length))), add),
      onShelf.length
        ? h("div", { class: "shelf" }, ...onShelf.map(bookTile))
        : h("p", { class: "muted small shelf-empty" },
          { reading: "Nothing on the go. Move a book here when you start it.",
            want: "Books you'd like to read next.",
            finished: "Books you've finished, with every word you met in them." }[key])));
  }
  return h("div", { class: "library" }, h("div", { class: "page-head" }, h("h1", {}, "Your shelves"), addBtn), addBox, hero, shelves);
}

async function viewBook(id) {
  const b = await api("GET", `/api/sources/${id}`);
  const n = b.encounters.length;
  const header = h("div", { class: "book-head" }, coverEl(b, "large"),
    h("div", { class: "book-head-text" },
      h("h1", { id: "book-title-h" }, b.title),
      b.author ? h("p", { class: "muted" }, b.author) : null,
      h("p", { class: "muted small", id: "book-stats" }, [b.language && b.language !== "en" ? LANGUAGES[b.language] : null,
        `${b.word_count} word${b.word_count === 1 ? "" : "s"}`, `${n} saved sentence${n === 1 ? "" : "s"}`].filter(Boolean).join(" · ")),
      shelfPicker(b.shelf, async (shelf) => {
        try { await api("PATCH", `/api/sources/${id}`, { shelf }); toast(`Moved to ${SHELF_NAMES[shelf]}.`); }
        catch (e) { toast(e.message); route(); }
      })));

  const saveBtn = h("a", { class: "button primary block", id: "save-from-book", href: `#/books/${id}/save` }, "＋ Save a word from this book");

  const list = h("ul", { class: "list", id: "book-words" }, ...b.encounters.map((e) => h("li", {}, h("a", { class: "item", href: `#/words/${e.word_id}` },
    h("div", { class: "head" }, e.headword, e.page ? h("span", { class: "muted" }, `  p.${e.page}`) : null),
    h("div", { class: "sentence small" }, highlight(e.sentence, e.surface_form || e.headword)),
    h("div", { class: "def" }, e.definition || h("span", { class: "muted" }, "No meaning chosen yet"))))));
  if (!n) list.append(h("li", { class: "empty" }, "No words saved from this book yet."));

  // Less frequent actions, tucked away.
  const editBtn = h("button", { type: "button", id: "edit-book" }, "Edit title, author or language");
  editBtn.addEventListener("click", () => {
    header.querySelector(".book-head-text").replaceWith(bookForm({ title: b.title, author: b.author, language: b.language, submitLabel: "Save book",
      onSave: async (title, author, language) => { await api("PATCH", `/api/sources/${id}`, { title, author, language }); route(); } }));
  });
  const coverBtn = h("button", { type: "button", id: "cover-photo" }, "Photograph the cover");
  coverBtn.addEventListener("click", async () => {
    const shot = await takePhoto({ title: "Fit the book's cover in the frame" });
    if (!shot) return;
    try {
      const res = await fetch(`/api/sources/${id}/cover`, { method: "PUT", body: shot });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "Couldn't save the cover.");
      toast("Cover saved.");
      route();
    } catch (e) { toast(e instanceof TypeError ? "No connection. Try again when you're online." : e.message); }
  });
  const findCover = h("button", { type: "button", id: "cover-find" }, "🔎 Find cover online");
  findCover.addEventListener("click", async () => {
    findCover.disabled = true;
    findCover.textContent = "Searching…";
    try {
      const r = await api("POST", `/api/sources/${id}/cover/find`, {}, { timeout: 40000 });
      toast(r.found ? "Cover found." : "No cover found online. Check the title and author, or photograph your copy.");
      if (r.found) route();
    } catch (e) { toast(e.message); }
    findCover.disabled = false;
    findCover.textContent = "🔎 Find cover online";
  });
  const removeCover = b.cover ? h("button", { type: "button", id: "cover-remove" }, "Remove cover") : null;
  removeCover?.addEventListener("click", async () => {
    try { await api("DELETE", `/api/sources/${id}/cover`); route(); } catch (e) { toast(e.message); }
  });
  const delBtn = h("button", { type: "button", class: "danger", id: "delete-book" }, "Delete book");
  delBtn.addEventListener("click", async () => {
    try {
      const p = await api("GET", `/api/sources/${id}/delete-preview`);
      let msg = `Delete “${b.title}”?`;
      if (p.encounters) {
        msg += ` Its ${p.encounters} saved sentence${p.encounters === 1 ? "" : "s"} will be deleted.`;
        if (p.words_only_here) msg += ` ${p.words_only_here} word${p.words_only_here === 1 ? " you only met" : "s you only met"} in this book will be deleted too; words you also met elsewhere keep their other sentences.`;
      }
      if (!confirm(msg + " This can't be undone.")) return;
      await api("DELETE", `/api/sources/${id}`);
      store(DRAFT_KEY, undefined);
      toast(`Deleted “${b.title}”.`);
      location.hash = "#/books";
    } catch (e) { toast(e.message); }
  });
  const manage = h("details", { class: "manage" }, h("summary", {}, "Manage this book"),
    h("div", { class: "actions" }, editBtn, findCover, coverBtn, removeCover, delBtn));

  return h("div", {}, h("a", { href: "#/", class: "back" }, "‹ Shelves"), header, saveBtn,
    h("h2", {}, `Saved sentences (${n})`), list, manage);
}

// ---------------------------------------------------------------------------------
// More: export, sync, about

function signOutButton() {
  const b = h("button", { type: "button", id: "sign-out" }, "Sign out");
  b.addEventListener("click", async () => {
    try {
      await api("POST", "/api/logout");
      activeReader = null;
      store("lc.user", undefined);
      updateBanner();
      route();
    } catch (e) { toast(e.message); }
  });
  return b;
}

function linkBox(url) {
  const input = h("input", { readonly: true, value: url, class: "link-box", "aria-label": "Link" });
  const copy = h("button", { type: "button" }, "Copy");
  copy.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(url); toast("Link copied. Send it to them; it works once, for 7 days."); }
    catch (_) { input.select(); toast("Select the link and copy it."); }
  });
  return h("div", { class: "row" }, h("div", { class: "grow" }, input), copy);
}

// Admin: the Google Books key that finds the best covers (the key itself never comes back).
function coverSettings(session) {
  if (session?.accounts && !session.user?.is_admin) return null;
  const box = h("div", { id: "cover-settings" });
  api("GET", "/api/cover-settings").then((cs) => {
    if (!cs.enabled) return;
    const key = h("input", { type: "password", id: "google-key", autocomplete: "off", spellcheck: "false",
      placeholder: cs.google_books_key_set ? "A key is saved (hidden)" : "Paste your Google Books API key" });
    const save = h("button", { type: "submit", class: "primary" }, "Save key");
    const clear = cs.google_books_key_set ? h("button", { type: "button", id: "google-key-remove" }, "Remove key") : null;
    const form = h("form", { class: "card", novalidate: true },
      h("p", { class: "muted small" }, cs.google_books_key_set
        ? "Covers come from Google Books first (largest size), then Open Library."
        : "Covers come from Open Library, which misses many books. A free Google Books API key finds far more, including Indian editions."),
      h("label", { for: "google-key" }, "Google Books API key"), key,
      h("p", { class: "muted small" }, "Free: Google Cloud Console → create a project → enable “Books API” → Credentials → Create API key. Only your server uses it."),
      h("div", { class: "actions" }, save, clear));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await api("PUT", "/api/cover-settings", { google_books_key: key.value }); toast("Key saved. Use “Find cover online” on any book."); route(); }
      catch (ex) { toast(ex.message); }
    });
    clear?.addEventListener("click", async () => {
      try { await api("PUT", "/api/cover-settings", { google_books_key: "" }); route(); } catch (ex) { toast(ex.message); }
    });
    box.replaceChildren(h("h2", {}, "Book covers"), form);
  }).catch(() => {});
  return box;
}

function readerSettings(session) {
  if (session?.accounts && !session.user?.is_admin) return null;
  const box = h("div", { id: "reader-settings" });
  api("GET", "/api/reader-settings").then((rs) => {
    const key = h("input", { type: "password", id: "anthropic-key", autocomplete: "off", spellcheck: "false",
      placeholder: rs.anthropic_key_set ? "A key is saved (hidden)" : "Paste your Anthropic API key (sk-ant-…)" });
    const save = h("button", { type: "submit", class: "primary" }, "Save key");
    const clear = rs.anthropic_key_set ? h("button", { type: "button", id: "anthropic-key-remove" }, "Remove key") : null;
    const form = h("form", { class: "card", novalidate: true },
      h("p", { class: "muted small" }, rs.anthropic_key_set
        ? `“Scan the page” sends the photo to Claude (${rs.model}) to read it, then falls back to reading it on the device if that fails.`
        : "“Scan the page” reads photos on the device, which struggles with curved pages and shadows. With an Anthropic API key, Claude reads them instead: about $0.0005 a page."),
      h("label", { for: "anthropic-key" }, "Anthropic API key (optional)"), key,
      h("p", { class: "muted small" }, "From console.anthropic.com → API keys. Only your server uses it, for every reader. Page photos are then sent to Anthropic."),
      h("div", { class: "actions" }, save, clear));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await api("PUT", "/api/reader-settings", { anthropic_key: key.value }); toast("Key saved. Scans now use AI."); route(); }
      catch (ex) { toast(ex.message); }
    });
    clear?.addEventListener("click", async () => {
      try { await api("PUT", "/api/reader-settings", { anthropic_key: "" }); route(); } catch (ex) { toast(ex.message); }
    });
    box.replaceChildren(h("h2", {}, "Reading page photos"), form);
  }).catch(() => {});
  return box;
}

function accountSection(session) {
  const me = session.user;
  const box = h("div", { id: "account" });
  const current = h("input", { type: "password", id: "current-password", autocomplete: "current-password" });
  const next = h("input", { type: "password", id: "new-password", autocomplete: "new-password" });
  const err = h("div", { class: "field-error", role: "alert" });
  const pwForm = h("form", { class: "card", novalidate: true }, h("label", { for: "current-password" }, "Current password"), current,
    h("label", { for: "new-password" }, "New password (at least 10 characters)"), next, err,
    h("button", { type: "submit", class: "primary" }, "Change password"));
  pwForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("POST", "/api/account/password", { current: current.value, new: next.value });
      toast("Password changed. Your other devices are signed out.");
      current.value = next.value = "";
    } catch (ex) { err.textContent = ex.message; }
  });
  box.append(h("p", {}, "Signed in as ", h("strong", { id: "me" }, me.username), me.is_admin ? " (admin)" : ""),
    h("div", { class: "actions" }, signOutButton()),
    h("details", {}, h("summary", {}, "Change password"), pwForm));
  if (me.is_admin) box.append(peopleSection(me));
  return box;
}

function peopleSection(me) {
  const box = h("div", { id: "people" }, h("h2", {}, "People"));
  const inviteOut = h("div", { id: "invite-link" });
  const inviteBtn = h("button", { type: "button", class: "primary", id: "new-invite" }, "＋ Invite a reader");
  inviteBtn.addEventListener("click", async () => {
    try {
      const r = await api("POST", "/api/invites", { kind: "join" });
      inviteOut.replaceChildren(h("p", { class: "muted small" }, "Send this link. It works once, for 7 days."),
        linkBox(`${location.origin}/#/join/${r.code}`));
    } catch (e) { toast(e.message); }
  });
  const list = h("ul", { class: "list", id: "people-list" });
  api("GET", "/api/users").then((users) => {
    for (const u of users) {
      const out = h("div");
      const reset = h("button", { type: "button", class: "link" }, "Password reset link");
      reset.addEventListener("click", async () => {
        try {
          const r = await api("POST", "/api/invites", { kind: "reset", user_id: u.id });
          out.replaceChildren(linkBox(`${location.origin}/#/reset/${r.code}`));
        } catch (e) { toast(e.message); }
      });
      const remove = u.id === me.id ? null : h("button", { type: "button", class: "link danger" }, "Remove");
      remove?.addEventListener("click", async () => {
        if (!confirm(`Remove “${u.username}” and all their books and words? This can't be undone.`)) return;
        try { await api("DELETE", `/api/users/${u.id}`); route(); } catch (e) { toast(e.message); }
      });
      list.append(h("li", { class: "card" }, h("strong", {}, u.username), u.is_admin ? h("span", { class: "muted" }, "  admin") : null,
        h("div", { class: "muted small" }, u.last_seen_at ? `Last used ${fmtDateTime(u.last_seen_at)}` : "Not signed in yet"),
        h("div", { class: "actions" }, reset, remove), out));
    }
  }).catch(() => {});
  return h("div", {}, box, inviteBtn, inviteOut, list);
}

// -- reading appearance: theme, font and size, remembered on this device ---------------

const APPEARANCE_KEY = "lc.appearance";
const APPEARANCE = {
  theme: { label: "Page", options: { auto: "Auto", paper: "Paper", sepia: "Sepia", night: "Night" } },
  font: { label: "Font", options: { literata: "Literata", atkinson: "Atkinson", system: "This device's" } },
  size: { label: "Text size", options: { s: "A−", m: "A", l: "A+" } },
};

function appearance() {
  return { theme: "auto", font: "literata", size: "m", ...load(APPEARANCE_KEY, {}) };
}

function applyAppearance(a = appearance()) {
  const root = document.documentElement;
  root.dataset.theme = a.theme;
  root.dataset.font = a.font;
  root.dataset.size = a.size;
}

function appearanceSettings() {
  const box = h("div", { class: "card appearance", id: "appearance" });
  const current = appearance();
  for (const [key, { label, options }] of Object.entries(APPEARANCE)) {
    const group = h("div", { class: "segmented", role: "radiogroup", "aria-label": label, id: `appearance-${key}` });
    for (const [value, text] of Object.entries(options)) {
      const btn = h("button", { type: "button", role: "radio", "data-value": value,
        "aria-checked": current[key] === value ? "true" : "false" }, text);
      btn.addEventListener("click", () => {
        const next = { ...appearance(), [key]: value };
        store(APPEARANCE_KEY, next);
        applyAppearance(next);
        group.querySelectorAll("button").forEach((x) => x.setAttribute("aria-checked", x === btn ? "true" : "false"));
      });
      group.append(btn);
    }
    box.append(h("label", {}, label), group);
  }
  box.append(h("p", { class: "sentence sample" }, "“It was a bright cold day in April, and the clocks were striking thirteen.”"));
  return box;
}

async function viewMore() {
  let health = null;
  let session = null;
  try { [health, session] = await Promise.all([api("GET", "/api/health"), api("GET", "/api/session")]); } catch (e) {
    if (needsSignIn(e)) throw e;
  }
  const items = outbox.mine();
  const sync = h("div", { id: "sync" });
  if (items.length) {
    sync.append(h("h2", {}, "Saves on this phone"));
    for (const i of items) {
      const retry = h("button", { type: "button" }, "Try again");
      retry.addEventListener("click", async () => {
        outbox.put(outbox.items().map((x) => (x.payload.client_id === i.payload.client_id ? { ...x, error: null } : x)));
        await flushOutbox(); route();
      });
      const discard = h("button", { type: "button", class: "danger" }, "Discard");
      discard.addEventListener("click", () => {
        if (!confirm(`Discard the save of “${i.payload.word}”? This can't be undone.`)) return;
        outbox.remove(i.payload.client_id); route();
      });
      sync.append(h("div", { class: "card" }, h("strong", {}, i.payload.word), h("p", { class: "sentence small" }, i.payload.sentence),
        h("p", { class: "muted small" }, i.error ? `Not saved: ${i.error}` : `Waiting to sync since ${new Date(i.queued_at).toLocaleString()}`),
        h("div", { class: "actions" }, retry, discard)));
    }
  }
  return h("div", {},
    h("h1", {}, "More"),
    sync,
    coverSettings(session),
    readerSettings(session),
    h("h2", {}, "Reading appearance"),
    appearanceSettings(),
    h("h2", {}, "Export your data"),
    h("p", { class: "muted" }, "Your words are yours. Download everything at any time."),
    h("div", { class: "actions" },
      h("a", { class: "button", href: "/api/export.csv", download: true, id: "export-csv" }, "Download CSV (spreadsheet)"),
      h("a", { class: "button", href: "/api/export.json", download: true, id: "export-json" }, "Download JSON (reading data)")),
    session?.accounts && session.user ? h("div", {}, h("h2", {}, "Your account"), accountSection(session)) : null,
    h("h2", {}, "About"),
    h("p", {}, `lexicon-companion ${health?.version || VERSION}`),
    health ? h("p", { class: "muted small" }, `${health.words} words · ${health.encounters} sentences · ${health.sources} books · dictionary: ${health.dictionary}`) : null,
    h("p", { class: "muted small" }, "Your data stays on your own server. Only these leave it: a word you look up, to the free dictionary or, for Hindi books, Wiktionary (unless lookups are off); a book's title and author, to Open Library or Google Books to find its cover; and, only if the admin added an Anthropic key, a page photo you scan, or a Hindi word and its sentence when you ask AI for the meaning, to Anthropic. No tracking, no ads."));
}

// ---------------------------------------------------------------------------------

if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost" || location.hostname === "127.0.0.1")) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
applyAppearance();
updateBanner();
flushOutbox();
route();
