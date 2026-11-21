from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lexicon_companion.api import create_app
from lexicon_companion.store import Store

FIXTURE_DICT = Path(__file__).parent / "fixtures" / "dictionary.json"


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.sqlite")


@pytest.fixture
def client(store):
    return TestClient(create_app(store, f"fixture:{FIXTURE_DICT}"))


@pytest.fixture
def book(client):
    b = client.post("/api/sources", json={"title": "Middlemarch", "author": "George Eliot"}).json()
    client.put("/api/current-source", json={"source_id": b["id"]})
    return b


def save(client, book_id, word, sentence, page="12", **kw):
    r = client.post("/api/encounters", json={"word": word, "sentence": sentence, "page": page, "source_id": book_id, **kw})
    assert r.status_code in (200, 201), r.text
    return r.json()
