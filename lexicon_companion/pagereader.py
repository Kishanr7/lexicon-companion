"""Optional AI page reader: turns a photo of a book page into clean text with Claude.

Free mode reads photos in the browser with Tesseract. That struggles with real phone
photos of books (curved pages near the spine, shadows, tilt), so when the admin saves
an Anthropic API key the server can ask Claude to transcribe the page instead. Only
the photo is sent, nothing else from the reader's data. The browser falls back to
Tesseract whenever this is off or fails, so scanning never depends on it.

Cost is kept to a minimum: the cheapest current model (Claude Haiku 5.5), no extended
thinking, low effort, and the browser shrinks the photo before sending it. A page costs
roughly $0.0005 at the time of writing.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Callable

import anthropic

DEFAULT_MODEL = "claude-haiku-5-5"
MEDIA_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_BYTES = 5 * 1024 * 1024  # the API's per-image limit

PROMPT = (
    "This is a phone photo of a page from a printed book. Transcribe the body text of "
    "the page exactly as printed, in reading order. Join words hyphenated across line "
    "breaks, and join lines into whole sentences; keep a blank line between paragraphs. "
    "Leave out running headers, footers and page numbers. Do not correct, summarise or "
    "comment: output only the page's text. If there is no readable text, output nothing."
)


class PageReaderError(Exception):
    """A reason the page couldn't be read, worded for the reader."""


class PageReader:
    """Reads the Anthropic key the admin saved (or ``LEXICON_ANTHROPIC_KEY``) at call time."""

    def __init__(self, key_file: Path, model: str | None = None,
                 client_factory: Callable[[str], anthropic.Anthropic] | None = None):
        self.key_file = key_file
        self.model = model or os.environ.get("LEXICON_PAGE_READER_MODEL") or DEFAULT_MODEL
        self.client_factory = client_factory or (lambda key: anthropic.Anthropic(api_key=key, timeout=45.0, max_retries=1))

    def key(self) -> str | None:
        try:
            return self.key_file.read_text().strip() or None
        except OSError:
            return os.environ.get("LEXICON_ANTHROPIC_KEY") or None

    @property
    def enabled(self) -> bool:
        return bool(self.key())

    def save_key(self, key: str) -> None:
        key = (key or "").strip()
        if not key:
            self.key_file.unlink(missing_ok=True)
            return
        if len(key) > 300 or not key.startswith("sk-ant-") or not key.replace("-", "").replace("_", "").isalnum():
            raise ValueError("That doesn't look like an Anthropic API key (it starts with sk-ant-).")
        self.key_file.write_text(key)
        self.key_file.chmod(0o600)

    def read(self, image: bytes, media_type: str) -> str:
        key = self.key()
        if not key:
            raise PageReaderError("The AI page reader is off.")
        if media_type not in MEDIA_TYPES:
            raise PageReaderError("Send the photo as a JPEG, PNG or WebP picture.")
        if not image or len(image) > MAX_BYTES:
            raise PageReaderError("That photo is too large to read (at most 5 MB).")
        client = self.client_factory(key)
        try:
            response = client.messages.create(
                model=self.model,
                max_tokens=4000,
                thinking={"type": "disabled"},
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                                 "data": base64.standard_b64encode(image).decode("ascii")}},
                    {"type": "text", "text": PROMPT},
                ]}],
            )
        except anthropic.AuthenticationError:
            raise PageReaderError("The Anthropic API key was refused. The admin can replace it under More.")
        except anthropic.PermissionDeniedError:
            raise PageReaderError("The Anthropic API key isn't allowed to use this model.")
        except anthropic.RateLimitError:
            raise PageReaderError("The AI page reader is busy or out of credit. Try again in a minute.")
        except anthropic.APITimeoutError:
            raise PageReaderError("The AI page reader took too long to answer.")
        except anthropic.APIConnectionError:
            raise PageReaderError("Couldn't reach the AI page reader.")
        except anthropic.APIStatusError as exc:
            raise PageReaderError(f"The AI page reader failed ({exc.status_code}).")
        if response.stop_reason == "refusal":
            raise PageReaderError("The AI page reader declined this photo.")
        return "\n".join(b.text for b in response.content if b.type == "text").strip()
