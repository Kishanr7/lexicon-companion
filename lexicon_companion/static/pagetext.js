// Reading a photo of a book page. Free mode: text recognition runs entirely in the
// browser (Tesseract.js, bundled with the app) and the photo never leaves the device.
// When the admin has saved an Anthropic API key, readPhotoWithAI() sends a shrunken
// copy to the server, which asks Claude for the page's text (see pagereader.py).
// The pure text functions below are exported so they can be tested on their own.

const VENDOR = "/static/vendor/tesseract/";

// OCR text -> clean running text. Joins words hyphenated across a line break
// ("amelio-\nrated" -> "ameliorated"), turns line breaks into spaces and keeps
// paragraph breaks as "\n".
export function cleanOcr(text) {
  return (text || "")
    .replace(/\r/g, "")
    .replace(/[­]/g, "")
    .replace(/(\p{L})[-‐‑]\n[ \t]*(\p{Ll})/gu, "$1$2")
    .replace(/[ \t]*\n[ \t]*\n\s*/g, " ")
    .replace(/\s*\n\s*/g, " ")
    .replace(/[ \t]+/g, " ")
    .split(" ").map((p) => p.trim()).filter(Boolean).join("\n");
}

// Running text -> sentences. Splits after . ! ? … (and any closing quote or bracket)
// when the next sentence starts with a capital, digit or opening quote, and at
// paragraph breaks. Hindi and Urdu have no capitals: split after the danda । ॥, the
// Urdu full stop ۔ and question mark ؟, and after ? ! before a Devanagari letter.
const SENTENCE_END = /(?<=[.!?…]["”’)\]]*)\s+(?=["“‘(\[]?[\p{Lu}\d])|(?<=[।॥۔؟]["”’)\]]*)\s*(?=\S)|(?<=[?!]["”’)\]]*)\s+(?=["“‘(\[]?\p{Script=Devanagari})/u;
export function splitSentences(text) {
  const out = [];
  for (const para of cleanOcr(text).split("\n")) {
    for (const s of para.split(SENTENCE_END)) {
      const t = s.trim();
      if (t.length > 1) out.push(t);
    }
  }
  return out;
}

// Drops Latin accents only: Devanagari vowel signs are marks too, but they belong to the word.
function fold(s) {
  return s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").normalize("NFC").replace(/[‘’ʼ]/g, "'").toLowerCase();
}
const EDGE = /^[^\p{L}\p{M}\d]+|[^\p{L}\p{M}\d]+$/gu;

// Does a sentence contain the word (or an inflected form: ameliorate -> ameliorated)?
export function containsWord(sentence, word) {
  const w = fold(word).trim().replace(EDGE, "");
  if (!w) return false;
  const text = fold(sentence);
  if (/\s/.test(w)) return text.replace(/\s+/g, " ").includes(w.replace(/\s+/g, " "));
  const esc = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const stem = w.length >= 5 ? w.slice(0, Math.max(4, w.length - 3)) : w;
  const re = w.length >= 5
    ? new RegExp(`(^|[^\\p{L}\\p{M}])${esc(stem)}[\\p{L}\\p{M}]*`, "u")
    : new RegExp(`(^|[^\\p{L}\\p{M}])${esc(w)}($|[^\\p{L}\\p{M}])`, "u");
  return re.test(text);
}

export function findSentences(text, word) {
  return splitSentences(text).filter((s) => containsWord(s, word));
}

// Words in a sentence, for tapping: [{text, word}] where word is null for spaces and
// punctuation-only pieces.
export function tokens(sentence) {
  return sentence.split(/(\s+)/).filter((t) => t !== "").map((t) => {
    const core = t.replace(EDGE, "");
    return { text: t, word: core && /\p{L}/u.test(core) ? core : null };
  });
}

// -- recognition ------------------------------------------------------------------------

let workerPromise = null;
let workerLang = null;

function loadScript(src) {
  return new Promise((resolve, reject) => {
    if (window.Tesseract) return resolve();
    const s = document.createElement("script");
    s.src = src;
    s.onload = resolve;
    s.onerror = () => reject(new Error("Couldn't load the text reader. Check your connection and try again."));
    document.head.append(s);
  });
}

function getWorker(onProgress, lang = "eng") {
  if (workerPromise && workerLang !== lang) {
    const old = workerPromise;
    workerPromise = null;
    old.then((w) => w.terminate(), () => {});
  }
  if (!workerPromise) {
    workerLang = lang;
    workerPromise = (async () => {
      await loadScript(VENDOR + "tesseract.min.js");
      return window.Tesseract.createWorker(lang, 1, {
        workerPath: VENDOR + "worker.min.js",
        corePath: VENDOR + "tesseract-core-simd-lstm.wasm.js",
        langPath: VENDOR.replace(/\/$/, ""),
        workerBlobURL: false,
        logger: (m) => progressHook && progressHook(m),
      });
    })().catch((e) => { workerPromise = null; throw e; });
  }
  progressHook = onProgress;
  return workerPromise;
}
let progressHook = null;

// Shrink big phone photos before reading: faster, and accuracy doesn't improve above
// ~2000 px for a book page.
async function toCanvas(file, maxSide = 2000) {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close?.();
  return canvas;
}

// Read the text in an image file. onProgress(fraction 0..1, label). lang: "eng" or
// "hin" (Hindi), from the book's language; both models ship with the app.
export async function readPhoto(file, onProgress = () => {}, lang = "eng") {
  if (typeof WebAssembly !== "object") throw new Error("This browser can't read photos. Type or paste the sentence instead.");
  onProgress(0, "Getting the text reader ready…");
  const worker = await getWorker((m) => {
    if (m.status === "recognizing text") onProgress(m.progress, "Reading the page…");
    else if (m.status) onProgress(0, "Getting the text reader ready…");
  }, lang);
  const image = await toCanvas(file).catch(() => { throw new Error("That file couldn't be opened as a picture."); });
  const { data } = await worker.recognize(image);
  return { text: cleanOcr(data.text), page: pageNumber(data.text), raw: data.text };
}

// The printed page number from raw OCR text: a line that is only a number, or a short
// running header or footer that starts or ends with one ("131  THE BOY WITH…").
export function pageNumber(raw) {
  const lines = (raw || "").split("\n").map((l) => l.trim()).filter(Boolean);
  for (const line of [lines[0], lines[lines.length - 1]]) {
    if (!line) continue;
    const m = line.match(/^\D{0,2}(\d{1,4})\D{0,2}$/) ||
      (line.length <= 50 && (line.match(/^(\d{1,4})\s+[^\d.,;:!?]+$/) || line.match(/^[^\d.,;:!?]+\s(\d{1,4})$/)));
    if (m && +m[1] > 0) return String(+m[1]);
  }
  return null;
}

// A photo shrunk to at most maxSide pixels, as a JPEG Blob (or what the browser can make).
export async function jpegBlob(file, maxSide) {
  const canvas = await toCanvas(file, maxSide).catch(() => { throw new Error("That file couldn't be opened as a picture."); });
  const blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.85));
  if (!blob) throw new Error("That file couldn't be opened as a picture.");
  return blob;
}

// Read the title and author off a book cover with the AI reader. A cover needs far
// fewer pixels than a page of small print, so it is sent smaller (cheaper).
export async function readCoverWithAI(file) {
  const blob = await jpegBlob(file, 1000);
  const res = await fetch("/api/read-cover", { method: "POST", body: blob, headers: { "content-type": blob.type || "image/jpeg" }, credentials: "same-origin" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "The AI page reader failed.");
  return { title: data.title || "", author: data.author || "" };
}

// A first guess at the title from text read off a cover on the device: the first line
// with a few letters in it (titles are usually the biggest, clearest words).
export function guessTitle(text) {
  const lines = (text || "").split("\n").map((l) => l.replace(/[^\p{L}\p{M}\p{N}'’:,.!?&\- ]/gu, " ").replace(/\s+/g, " ").trim());
  return lines.find((l) => (l.match(/\p{L}/gu) || []).length >= 3) || "";
}

// Read the page with the server's optional AI reader. The photo is shrunk to the
// model's working size first (1568 px on the long side, JPEG), which keeps the upload
// small and the cost per page minimal. Returns { text, page }; throws an Error whose
// message suits the reader.
export async function readPhotoWithAI(file) {
  const blob = await jpegBlob(file, 1568);
  // Label it with the type the browser really made (some phones can't make JPEG).
  const res = await fetch("/api/read-page", { method: "POST", body: blob, headers: { "content-type": blob.type || "image/jpeg" }, credentials: "same-origin" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "The AI page reader failed.");
  return { text: cleanOcr(data.text), page: data.page || null };
}
