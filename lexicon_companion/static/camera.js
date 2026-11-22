// In-app camera: point the phone at the page and tap the shutter, without leaving the
// app. Uses the back camera through the browser (needs HTTPS, which the hosted app
// has). If there is no camera, or permission is refused, it falls back to the phone's
// own picker, which on Android and iPhone also offers "Take photo".

function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else e.setAttribute(k, v);
  }
  e.append(...children);
  return e;
}

// Ask the system picker for a picture. `capture` opens the camera directly on phones.
function pickFile({ capture = false } = {}) {
  return new Promise((resolve) => {
    const input = el("input", { type: "file", accept: "image/*", id: capture ? "camera-fallback-input" : "gallery-input" });
    if (capture) input.setAttribute("capture", "environment");
    input.hidden = true;
    input.addEventListener("change", () => { resolve(input.files[0] || null); input.remove(); });
    input.addEventListener("cancel", () => { resolve(null); input.remove(); });
    document.body.append(input);
    input.click();
  });
}

function cameraSupported() {
  return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.isSecureContext);
}

const MESSAGES = {
  NotAllowedError: "Camera access was refused. Allow the camera for this site in your browser settings, or choose a photo instead.",
  NotFoundError: "No camera found on this device. Choose a photo instead.",
  NotReadableError: "The camera is in use by another app. Close it, or choose a photo instead.",
};

// Open the viewfinder. Resolves with a Blob (the photo) or null if cancelled.
// `title` is the line shown on top, e.g. "Fill the frame with the page".
export function takePhoto({ title = "Hold the page flat and fill the frame" } = {}) {
  if (!cameraSupported()) return pickFile({ capture: true });

  return new Promise((resolve) => {
    let stream = null;
    let done = false;
    const video = el("video", { playsinline: "", autoplay: "", muted: "", id: "camera-video" });
    video.muted = true;
    const status = el("p", { class: "camera-status", id: "camera-status", role: "status", text: "Opening the camera…" });
    const shutter = el("button", { type: "button", class: "shutter", id: "camera-shutter", "aria-label": "Take photo", disabled: "" });
    const close = el("button", { type: "button", class: "camera-close", id: "camera-close", "aria-label": "Close camera", text: "✕" });
    const gallery = el("button", { type: "button", class: "camera-gallery", id: "camera-gallery", text: "Choose a photo" });
    const sheet = el("div", { class: "camera", id: "camera", role: "dialog", "aria-modal": "true", "aria-label": "Camera" },
      el("div", { class: "camera-top" }, close, el("span", { class: "camera-title", text: title })),
      el("div", { class: "camera-view" }, video, el("div", { class: "camera-guide", "aria-hidden": "true" })),
      status,
      el("div", { class: "camera-bar" }, gallery, shutter, el("span", { class: "camera-spacer" })));

    function finish(result) {
      if (done) return;
      done = true;
      stream?.getTracks().forEach((t) => t.stop());
      sheet.remove();
      document.removeEventListener("keydown", onKey);
      resolve(result);
    }
    function onKey(e) { if (e.key === "Escape") finish(null); }

    close.addEventListener("click", () => finish(null));
    gallery.addEventListener("click", async () => {
      stream?.getTracks().forEach((t) => t.stop());
      const file = await pickFile();
      finish(file);
    });
    shutter.addEventListener("click", () => {
      const w = video.videoWidth, h = video.videoHeight;
      if (!w || !h) return;
      const canvas = document.createElement("canvas");
      canvas.width = w;
      canvas.height = h;
      canvas.getContext("2d").drawImage(video, 0, 0, w, h);
      shutter.disabled = true;
      sheet.classList.add("flash");
      canvas.toBlob((blob) => finish(blob), "image/jpeg", 0.92);
    });
    document.addEventListener("keydown", onKey);
    document.body.append(sheet);

    navigator.mediaDevices.getUserMedia({
      audio: false,
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1440 } },
    }).then((s) => {
      if (done) { s.getTracks().forEach((t) => t.stop()); return; }
      stream = s;
      video.srcObject = s;
      video.addEventListener("loadeddata", () => {
        status.textContent = "";
        shutter.removeAttribute("disabled");
        shutter.focus();
      }, { once: true });
      video.play().catch(() => {});
    }).catch((err) => {
      status.textContent = MESSAGES[err.name] || "The camera couldn't start. Choose a photo instead.";
      sheet.classList.add("camera-failed");
      gallery.focus();
    });
  });
}

export { pickFile };
