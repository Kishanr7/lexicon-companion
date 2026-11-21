"""Export must open correctly in a spreadsheet, whatever the text contains."""

import csv
import io
import json

from tests.conftest import save

TRICKY = [
    ("obdurate", 'He said, "No, never" — and left.\nThen, a pause.'),
    ("naïve", "Une idée naïve — “naive”, as she wrote; café, über, 日本語."),
    ("laconic", "=HYPERLINK(\"http://x\") a laconic reply"),
    ("ad hoc", "+an ad hoc, comma-filled, \"quoted\" plan\r\nwith CRLF"),
]


def read_csv(client):
    r = client.get("/api/export.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    raw = r.content
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM: Excel reads UTF-8 correctly
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


def test_csv_round_trips_commas_quotes_line_breaks_and_non_english(client, book):
    for word, sentence in TRICKY:
        save(client, book["id"], word, sentence, sense={"definition": f'meaning of "{word}", with commas'})
    rows = read_csv(client)
    assert len(rows) == len(TRICKY)
    by_word = {r["word"]: r for r in rows}
    assert by_word["obdurate"]["sentence"] == TRICKY[0][1].replace("\n", " ")  # whitespace is tidied on save
    assert by_word["naïve"]["sentence"] == TRICKY[1][1]
    assert by_word["obdurate"]["meaning"] == 'meaning of "obdurate", with commas'
    assert by_word["obdurate"]["book"] == "Middlemarch" and by_word["obdurate"]["author"] == "George Eliot"


def test_csv_cells_cannot_run_as_formulas(client, book):
    for word, sentence in TRICKY:
        save(client, book["id"], word, sentence)
    rows = {r["word"]: r for r in read_csv(client)}
    assert rows["laconic"]["sentence"].startswith("'=HYPERLINK")
    assert rows["ad hoc"]["sentence"].startswith("'+an ad hoc")


def test_csv_has_one_row_per_encounter_with_page_and_form(client, book):
    save(client, book["id"], "ameliorate", "To ameliorate it.", page="3")
    a = client.get("/api/lookup", params={"word": "ameliorate"}).json()["existing"]["id"]
    save(client, book["id"], "ameliorated", "It ameliorated.", page="xii", word_id=a)
    rows = read_csv(client)
    assert [(r["word"], r["form_in_text"], r["page"]) for r in rows] == [
        ("ameliorate", "", "3"), ("ameliorate", "ameliorated", "xii")]


def test_empty_export_has_just_the_header(client):
    assert read_csv(client) == []


def test_json_backup_contains_everything(client, book):
    for word, sentence in TRICKY:
        save(client, book["id"], word, sentence, sense={"definition": "x"})
    r = client.get("/api/export.json")
    assert "attachment" in r.headers["content-disposition"]
    data = json.loads(r.content.decode("utf-8"))
    assert data["schema_version"] == 1
    assert len(data["encounters"]) == 4 and len(data["words"]) == 4 and len(data["sources"]) == 1
    assert "日本語" in r.content.decode("utf-8")  # not escaped: readable by people
