"""Regenerate dictionary.json, the offline dictionary the tests use (Free Dictionary API format)."""

import json
from pathlib import Path


def entry(word, phonetic, meanings, audio=""):
    return [{
        "word": word,
        "phonetic": phonetic,
        "phonetics": [{"text": phonetic, "audio": audio}],
        "meanings": [
            {"partOfSpeech": pos, "definitions": [{"definition": d, **({"example": x} if x else {})} for d, x in defs]}
            for pos, defs in meanings
        ],
    }]


DATA = {
    "obdurate": entry("obdurate", "/ˈɒbdjʊrət/", [("adjective", [
        ("Stubbornly refusing to change one's opinion or course of action.", "he remained obdurate"),
        ("Hardened against feelings; unmoved by persuasion or pity.", "")])], "https://example.invalid/obdurate.mp3"),
    "obdurately": entry("obdurately", "", [("adverb", [("In an obdurate manner.", "")])]),
    "ameliorate": entry("ameliorate", "/əˈmiːlɪəreɪt/", [("verb", [
        ("To make (something bad or unsatisfactory) better.", "the reforms ameliorated living conditions")])]),
    "set": entry("set", "/sɛt/", [("verb", [(f"Meaning number {i} of set.", "") for i in range(1, 9)]),
                                  ("noun", [(f"Noun meaning {i} of set.", "") for i in range(1, 5)])]),
    "ad hoc": entry("ad hoc", "/æd ˈhɒk/", [("adjective", [("Created or done for a particular purpose as necessary.", "")])]),
    "raison d'être": entry("raison d'être", "", [("noun", [
        ("The most important reason or purpose for someone or something's existence.", "")])]),
    "well-known": entry("well-known", "", [("adjective", [("Known widely or thoroughly.", "")])]),
    "résumé": entry("résumé", "", [("noun", [("A summary of one's career.", "")])]),
    "laconic": entry("laconic", "/ləˈkɒnɪk/", [("adjective", [("Using very few words.", "")])]),
    "__errors__": ["flaky"],
    "__slow__": ["sluggish"],
    "__slow_seconds__": 2,
}

if __name__ == "__main__":
    out = Path(__file__).with_name("dictionary.json")
    out.write_text(json.dumps(DATA, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("wrote", out)
