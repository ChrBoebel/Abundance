"""Check the German supplement with invented prose and synthetic files."""

import json
import sys

import pytest
from test_build_atlas import FILES, source, workspace  # noqa: F401
from test_rag_corpus import index, prose

from abundance_research.adapters.local_corpus import (
    LocalCorpusEvidenceSource,
    PassageHit,
    is_released,
)
from scripts import build_atlas as atlas
from scripts import build_german_supplement as german
from scripts import build_rag_corpus as rag


def prosa(topic):
    """Compose invented German prose that satisfies the quality rules."""
    return " ".join(
        f"Im {word} Teil der Untersuchung über {topic} zeigen wir, dass ein einfaches Modell für "
        f"{topic} ebenso gut ist wie das {word} Verfahren und keine weiteren Daten benötigt."
        for word in ("ersten", "zweiten", "dritten", "vierten", "fünften")
    )


def eintrag(number, topic, text=None, **changes):
    return source(
        number,
        topic,
        language="de",
        title=f"Ein Modell für {topic}",
        abstract_inverted_index=index(text or prosa(topic)),
    ) | changes


FOREIGN = "The results of this study are based on a survey that was sent to all of the schools."
# Three files as in the atlas tests, with German rows added to the English ones.
ROWS = (
    [*FILES[0], eintrag(30, "Brücken")],
    [
        *FILES[1],
        eintrag(31, "Gletscher", language="en"),
        eintrag(32, "Wälder", text=prose("forests")),
        eintrag(33, "Häfen"),
        eintrag(34, "Flüsse", text=prosa("Häfen")),
    ],
    [
        eintrag(35, "Büchereien", publication_year=1999, type="review"),
        eintrag(36, "Märkte", title="A model of forests"),
        eintrag(37, "Straßen", text=prosa("Straßen") + " " + FOREIGN),
        source(12, "harbours", publication_year=1999, type="review"),
    ],
)


@pytest.fixture
def corpus(monkeypatch, request):
    """Build the English corpus first, as a user would."""
    monkeypatch.setattr("test_build_atlas.FILES", ROWS)
    data, cache, pins, _ = request.getfixturevalue("workspace")
    atlas.build_catalog(data, cache, pins)
    atlas.build_abstracts(data, cache, pins, data / "rag-atlas.json")
    return data, cache, pins, data / "rag/atlas.jsonl"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda t: t, None),
        (lambda t: t[:300] + ".", "too_short"),
        (lambda t: t[:-1], "incomplete_ending"),
        (lambda t: t + " " + t, "repeated_sentence"),
        (lambda t: t + " Alle Rechte vorbehalten.", "rights_notice"),
        (lambda t: t + " Eingegangen am 3. Mai 2024.", "page_furniture"),
        (lambda t: t + " Dieser Artikel wurde zurückgezogen.", "retraction_notice"),
        (lambda t: t + " Mehr lesen", "truncated"),
        (lambda t: t.replace("für", "fÃ¼r"), "corrupt_characters"),
        (lambda t: t.replace("für", "f?r"), "corrupt_characters"),
        (lambda t: t.replace("Daten", "Da- ten"), "broken_words"),
        (lambda t: t + " Kosten- und Nutzen- oder Zeit- und Ortsangaben fehlen.", None),
        (lambda t: t + " Summary: Es folgt mehr.", "second_language"),
        (lambda t: t + " Eine Zusammenfassung der Daten liegt vor.", None),
        (lambda t: t + " " + FOREIGN, "mixed_language"),
        (lambda t: f"{t} {t.replace('Teil', 'Stück')} " + FOREIGN, "mixed_language"),
        (lambda t: "Schlüsselwörter: eins. " + t, "embedded_keywords"),
        (lambda t: prose("Brücken"), "not_german"),
        (
            lambda t: t.replace("ü", "ue").replace("ö", "oe"),
            "missing_umlauts",
        ),
    ],
)
def test_defects(change, reason):
    """Every damaged variant has a stable rejection reason."""
    title = "Ein Modell für Brücken und Bruecken"
    assert rag.defect(title, change(prosa("Brücken")), german.GERMAN) == reason


@pytest.mark.parametrize(
    "title", ["Berichtigung zu: Brücken", "Rezension: Brücken", "Erratum", "Kommentar zu Brücken"]
)
def test_notices_are_not_articles(title):
    assert rag.defect(title, prosa("Brücken"), german.GERMAN) == "title_notice"


def test_natural_academic_prose_passes():
    """Ordinals, noun-heavy sentences and a quoted English phrase are no defects."""
    text = (
        "Städtische Hitzebelastung nimmt infolge des Klimawandels deutlich zu. "
        "Der Beitrag analysiert am Beispiel zweier fiktiver Quartiere, welche Wirkung Fassadenbegrünung, Straßenbäume und entsiegelte Flächen auf die gefühlte Temperatur haben. "
        "Grundlage bilden mobile Messungen an 24 Sommertagen sowie Interviews mit Anwohnerinnen und Anwohnern. "
        "Bereits im 19. Jahrhundert entstandene Alleen erwiesen sich als besonders wirksam. "
        "An heißen Nachmittagen lag die Temperatur unter Bäumen um bis zu 4 Grad niedriger. "
        "Fassadenbegrünung zeigte dagegen nur kleinräumige Effekte. "
        "Unter Rückgriff auf das Konzept „Right to the City“ werden Fragen der Verteilungsgerechtigkeit diskutiert. "
        "Abschließend formuliert der Beitrag Empfehlungen für kommunale Planungsprozesse."
    )
    title = "Stadtbegrünung und Hitzebelastung im Quartier"
    assert rag.clean(text, german.GERMAN) == (text, set())
    assert rag.defect(title, text, german.GERMAN) is None


def test_abbreviations_and_ordinals_end_no_sentence():
    """Otherwise two real sentences could pass as three."""
    split = german.GERMAN.sentence.split
    assert len(split("Im 19. Jahrhundert galt z. B. Holz bzw. Stein viel. Danach nicht (vgl. Tab. 2).")) == 2
    assert len(split("Es sank bis 2019. Der Rest blieb (p < 0,05). „Das“ überrascht.")) == 3


def test_clean_removes_german_headings_and_keywords():
    raw = "Zusammenfassung: Abstract <jats:p>Wir messen Nebel.Er blieb.</jats:p> Schlüsselwörter: Nebel, See"
    text, repairs = rag.clean(raw, german.GERMAN)
    assert text == "Wir messen Nebel. Er blieb."
    assert repairs == {"heading", "markup", "keywords", "sentence_spacing"}
    assert rag.clean("Zusammenfassung von Daten hilft.", german.GERMAN)[0].startswith("Zusammenfassung von")


def test_build_keeps_the_english_corpus_and_appends_to_a_copy(corpus, tmp_path):
    """Measure, build and combine from the same synthetic inputs."""
    data, cache, pins, english = corpus
    before = english.read_bytes()
    report, combined = tmp_path / "reports/de.json", tmp_path / "rag/both.jsonl"
    files = set(tmp_path.rglob("*"))
    measured = german.build(data, cache, pins, english, report, dry_run=True)
    assert set(tmp_path.rglob("*")) == files

    summary = german.build(data, cache, pins, english, report, combined=combined)
    output = data / "rag/atlas-de.jsonl"
    first = output.read_bytes(), report.read_bytes()
    assert summary == measured and json.loads(first[1]) == json.loads(json.dumps(summary))
    documents = [json.loads(line) for line in first[0].splitlines()]
    assert [item["id"] for item in documents] == ["W30", "W35"]
    assert documents[0]["text"] == prosa("Brücken")
    assert {item["license"] for item in documents} == {"cc-by"}
    assert summary["funnel"]["german_label"] == summary["funnel"]["in_atlas_catalog"] == 7
    assert summary["rejected"] == {"not_german": 1, "mixed_language": 1}
    # W33 and W34 share one text. W36 repeats title and year of an English work.
    assert summary["duplicates_removed"] == {"shared_abstract": 2, "in_english_corpus": 1}
    assert "Untersuchung".encode() not in first[1] and b"Modell" not in first[1]
    assert english.read_bytes() == before
    assert combined.read_bytes() == before + first[0]
    assert not list(tmp_path.rglob("*.tmp"))

    with pytest.raises(FileExistsError, match="--replace"):
        german.build(data, cache, pins, english, report)
    german.build(data, cache, pins, english, report, combined=combined, replace=True)
    assert (output.read_bytes(), report.read_bytes()) == first

    hits = LocalCorpusEvidenceSource(combined).retrieve("Untersuchung Brücken Verfahren")
    assert isinstance(hits[0], PassageHit) and hits[0].document_id == "W30"
    assert not any(map(is_released, hits))


def test_failures_leave_all_files_alone(corpus, tmp_path):
    """Inputs can never be outputs, and a late checksum error publishes nothing."""
    data, cache, pins, english = corpus
    report = tmp_path / "de.json"
    before = english.read_bytes()
    for combined in (english, data / "atlas.jsonl", data / "rag/atlas-de.jsonl"):
        with pytest.raises(ValueError, match="different files"):
            german.build(data, cache, pins, english, report, combined=combined, replace=True)
    with pytest.raises(FileNotFoundError, match="--against"):
        german.build(data, cache, pins, data / "missing.jsonl", report)
    with (data / "atlas.jsonl").open("ab") as target:
        target.write(b"{}\n")
    with pytest.raises(ValueError, match="manifest"):
        german.build(data, cache, pins, english, report)
    assert english.read_bytes() == before
    assert not report.exists() and not (data / "rag/atlas-de.jsonl").exists()


def test_same_authors_and_year_are_counted_but_kept(tmp_path):
    """A translation has its own DOI and text, so it is reported, not guessed away."""
    item = {
        "id": "W1", "url": "https://doi.org/10.1234/a", "title": "Ein Modell",
        "year": 2024, "authors": ["Ada Example", "Bo Sample"], "text": prosa("Brücken"),
    }
    other = item | {"id": "W2", "url": "https://doi.org/10.1234/b", "title": "A model", "text": prose("x")}
    english = tmp_path / "en.jsonl"
    english.write_text(json.dumps(other | {"authors": other["authors"][::-1]}) + "\n", "utf-8")
    assert german.compare(english, [item])[:2] == (set(), {"W1"})
    for same in ("id", "url", "text"):
        english.write_text(json.dumps(other | {same: item[same]}) + "\n", "utf-8")
        assert german.compare(english, [item])[0] == {"W1"}
    english.write_text(json.dumps(other), "utf-8")
    with pytest.raises(ValueError, match="incomplete line"):
        german.compare(english, [item])


def test_cli_measures_offline(corpus, monkeypatch, capsys):
    data, cache, pins, _ = corpus
    options = ["--data-dir", data, "--cache-dir", cache, "--pins", pins, "--dry-run"]
    monkeypatch.setattr(sys, "argv", ["build_german_supplement.py", *map(str, options)])
    german.main()
    assert json.loads(capsys.readouterr().out)["documents"] == 2
    assert not (data / "rag/atlas-de.jsonl").exists()
