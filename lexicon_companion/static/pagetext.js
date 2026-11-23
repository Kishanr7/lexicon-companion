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
// paragraph breaks.
export function splitSentences(text) {
  const out = [];
  for (const para of cleanOcr(text).split("\n")) {
    for (const s of para.split(/(?<=[.!?…]["”’)\]]*)\s+(?=["“‘(\[]?[\p{Lu}\d])/u)) {
      const t = s.trim();
      if (t.length > 1) out.push(t);
    }
  }
  return out;
}

function fold(s) {
  return s.normalize("NFD").replace(/\p{M}/gu, "").replace(/[‘’ʼ]/g, "'").toLowerCase();
}

// Does a sentence contain the word (or an inflected form: ameliorate -> ameliorated)?
export function containsWord(sentence, word) {
  const w = fold(word).trim().replace(/^[^\p{L}\d]+|[^\p{L}\d]+$/gu, "");
  if (!w) return false;
  const text = fold(sentence);
  if (/\s/.test(w)) return text.replace(/\s+/g, " ").includes(w.replace(/\s+/g, " "));
  const esc = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const stem = w.length >= 5 ? w.slice(0, Math.max(4, w.length - 3)) : w;
  const re = w.length >= 5
    ? new RegExp(`(^|[^\\p{L}])${esc(stem)}\\p{L}*`, "u")
    : new RegExp(`(^|[^\\p{L}])${esc(w)}($|[^\\p{L}])`, "u");
  return re.test(text);
}

export function findSentences(text, word) {
  return splitSentences(text).filter((s) => containsWord(s, word));
}

// Words in a sentence, for tapping: [{text, word}] where word is null for spaces and
// punctuation-only pieces.
export function tokens(sentence) {
  return sentence.split(/(\s+)/).filter((t) => t !== "").map((t) => {
    const core = t.replace(/^[^\p{L}\d]+|[^\p{L}\d]+$/gu, "");
    return { text: t, word: core && /\p{L}/u.test(core) ? core : null };
  });
}

// -- recognition ------------------------------------------------------------------------

let workerPromise = null;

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

function getWorker(onProgress) {
  if (!workerPromise) {
    workerPromise = (async () => {
      await loadScript(VENDOR + "tesseract.min.js");
      return window.Tesseract.createWorker("eng", 1, {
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

// Read the text in an image file. onProgress(fraction 0..1, label).
export async function readPhoto(file, onProgress = () => {}) {
  if (typeof WebAssembly !== "object") throw new Error("This browser can't read photos. Type or paste the sentence instead.");
  onProgress(0, "Getting the text reader ready…");
  const worker = await getWorker((m) => {
    if (m.status === "recognizing text") onProgress(m.progress, "Reading the page…");
    else if (m.status) onProgress(0, "Getting the text reader ready…");
  });
  const image = await toCanvas(file).catch(() => { throw new Error("That file couldn't be opened as a picture."); });
  const { data } = await worker.recognize(image);
  return cleanOcr(data.text);
}

// Read the page with the server's optional AI reader. The photo is shrunk to the
// model's working size first (1568 px on the long side, JPEG), which keeps the upload
// small and the cost per page minimal. Throws an Error whose message suits the reader.
export async function readPhotoWithAI(file) {
  const canvas = await toCanvas(file, 1568).catch(() => { throw new Error("That file couldn't be opened as a picture."); });
  const blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.85));
  if (!blob) throw new Error("That file couldn't be opened as a picture.");
  const res = await fetch("/api/read-page", { method: "POST", body: blob, headers: { "content-type": "image/jpeg" }, credentials: "same-origin" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "The AI page reader failed.");
  return cleanOcr(data.text);
}
