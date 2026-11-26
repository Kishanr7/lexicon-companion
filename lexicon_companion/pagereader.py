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


MEANING_PROMPT = (
    "A reader met the {language} word «{word}» in this sentence of a book:\n\n{sentence}\n\n"
    "Give the English meaning of the word as it is used in this sentence. Reply with one "
    "line only: the part of speech in English (noun, verb, adjective, adverb, phrase...), "
    "then \" | \", then the meaning in at most 15 English words. Nothing else."
)
LANGUAGE_NAMES = {"hi": "Hindi", "en": "English"}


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
        response = self._create(key, "AI page reader", 4000, [
            {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                         "data": base64.standard_b64encode(image).decode("ascii")}},
            {"type": "text", "text": PROMPT},
        ])
        if response.stop_reason == "refusal":
            raise PageReaderError("The AI page reader declined this photo.")
        return "\n".join(b.text for b in response.content if b.type == "text").strip()

    def meaning(self, word: str, sentence: str, language: str) -> dict:
        """The English meaning of ``word`` as used in ``sentence``: one short sense.

        Only the word, the sentence and the language name are sent. Same minimum-cost
        settings as reading a page, with a short answer."""
        key = self.key()
        if not key:
            raise PageReaderError("AI meanings are off.")
        prompt = MEANING_PROMPT.format(language=LANGUAGE_NAMES.get(language, language), word=word, sentence=sentence)
        response = self._create(key, "AI meaning", 120, [{"type": "text", "text": prompt}])
        if response.stop_reason == "refusal":
            raise PageReaderError("The AI declined to give a meaning here.")
        text = " ".join(b.text for b in response.content if b.type == "text").strip()
        line = next((x.strip() for x in text.splitlines() if x.strip()), "")
        pos, _, definition = line.partition("|")
        if not definition:
            pos, definition = "", line
        definition = definition.strip().strip('"').strip()
        if not definition:
            raise PageReaderError("The AI gave no meaning. Write your own instead.")
        return {"part_of_speech": pos.strip().lower()[:40], "definition": definition[:300], "example": ""}

    def _create(self, key: str, what: str, max_tokens: int, content: list):
        client = self.client_factory(key)
        try:
            return client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                thinking={"type": "disabled"},
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": content}],
            )
        except anthropic.AuthenticationError:
            raise PageReaderError("The Anthropic API key was refused. The admin can replace it under More.")
        except anthropic.PermissionDeniedError:
            raise PageReaderError("The Anthropic API key isn't allowed to use this model.")
        except anthropic.RateLimitError:
            raise PageReaderError(f"The {what} is busy or out of credit. Try again in a minute.")
        except anthropic.APITimeoutError:
            raise PageReaderError(f"The {what} took too long to answer.")
        except anthropic.APIConnectionError:
            raise PageReaderError(f"Couldn't reach the {what}.")
        except anthropic.APIStatusError as exc:
            raise PageReaderError(f"The {what} failed ({exc.status_code}).")
