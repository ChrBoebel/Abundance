"""Exercise the abstract importer with synthetic text and Parquet input."""

import hashlib
import json

import pytest

from scripts import build_rag_corpus as rag
from scripts import extend_snapshot as snapshot

TOPICS = ("bridges", "glaciers", "libraries", "markets")


def prose(topic):
    """Compose invented English prose that satisfies the quality rules."""
    return " ".join(
        f"In part {word} of the {topic} study, we show that a simple model of the "
        f"{topic} system is as good as the {word} baseline for this task."
        for word in ("one", "two", "three", "four", "five")
    )


def index(text):
    """Encode text the way OpenAlex stores abstracts."""
    result = {}
    for position, word in enumerate(text.split()):
        result.setdefault(word, []).append(position)
    return json.dumps(result)


def record(number, topic, **changes):
    """Return one eligible snapshot row with optional defects."""
    doi = f"https://doi.org/10.1234/example.{number}"
    location = {
        "doi": doi,
        "landing_page_url": doi,
        "is_oa": True,
        "license": "cc-by",
        "version": "publishedVersion",
        "provenance": "crossref",
        "source": {"type": "journal"},
    } | changes.pop("location", {})
    return {
        "id": f"https://openalex.org/W{number}",
        "doi": doi,
        "type": "article",
        "language": "en",
        "is_retracted": False,
        "is_paratext": False,
        "is_xpac": False,
        "authors_count": 1,
        "primary_location": location,
        "locations": [location],
        "abstract_inverted_index": index(prose(topic)),
    } | changes


def work(number, topic):
    """Return the matching bibliographic catalog row."""
    doi = f"10.1234/example.{number}"
    return {
        "id": f"W{number}",
        "title": f"A model of {topic}",
        "authors": ["Example Author"],
        "year": 2024,
        "doi": doi,
        "url": f"https://doi.org/{doi}",
        "field": "Engineering",
    }


@pytest.mark.parametrize(
    "value",
    [
        '{"a":[0],"b":[2]}',
        '{"a":[1]}',
        '{"a":[0,0]}',
        '{"a":[0],"b":[0]}',
        '{"a":[0],"a":[1]}',
        '{"a":[true]}',
        '{"a":[-1,0]}',
        '{"a":0}',
        "{}",
        "[]",
        "broken",
        None,
    ],
)
def test_decode_rejects_damaged_positions(value):
    """Gaps, repeated positions and malformed values never become text."""
    assert rag.decode(value) is None


def test_decode_and_clean_preserve_content():
    """Repairs remove presentation noise without losing inequalities."""
    assert rag.decode('{"b":[1,3],"a":[0,2]}') == "a b a b"
    raw = "Abstract <jats:p>We find x &lt; y and\u00ad z > w here.Results hold.</jats:p> Keywords: one, two"
    text, repairs = rag.clean(raw)
    assert text == "We find x < y and z > w here. Results hold."
    assert repairs == {"heading", "markup", "invisible", "keywords", "sentence_spacing"}
    assert rag.clean("Abstract models are useful.")[0] == "Abstract models are useful."


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda t: t, None),
        (lambda t: t[:300] + ".", "too_short"),
        (lambda t: t * 20, "too_long"),
        (lambda t: t[:-1], "incomplete_ending"),
        (lambda t: t + "..", "truncated"),
        (lambda t: ") " + t, "incomplete_start"),
        (lambda t: t.replace(".", ","), "incomplete_ending"),
        (lambda t: t + " " + t, "repeated_sentence"),
        (lambda t: t + " © 2024 Example Press.", "rights_notice"),
        (lambda t: t + " Contact: reader@example.org.", "page_furniture"),
        (lambda t: t + " Received: 3 May 2024.", "page_furniture"),
        (lambda t: t + " Patients received placebo 12 times.", None),
        (lambda t: t + " \ufffd.", "corrupt_characters"),
        (lambda t: t + r" \begin{document}.", "broken_markup"),
        (lambda t: t + r" \alpha" * 9 + ".", "broken_markup"),
        (lambda t: t + " Resumen.", "second_language"),
        (lambda t: t + " lorem ipsum dolor sit amet" * 12 + ".", "not_english"),
        (lambda t: "Keywords: one. " + t, "embedded_keywords"),
        (
            lambda t: t.replace("bridges", "roads").replace("model", "rule"),
            "title_mismatch",
        ),
    ],
)
def test_defects(change, reason):
    """Every damaged variant has a stable rejection reason."""
    assert rag.defect("A model of bridges", change(prose("bridges"))) == reason


@pytest.mark.parametrize(
    "title",
    ["Retracted: A model of bridges", "Correction to: bridges", "Reply to a model"],
)
def test_notices_are_not_articles(title):
    """Notices do not enter the corpus as research articles."""
    assert rag.defect(title, prose("bridges")) == "title_notice"


def test_provenance_must_agree():
    """DOI, author and license conflicts take precedence over text quality."""

    def reason(row, item=None):
        row["location_doi"] = row["primary_location"]["doi"]
        row["landing_url"] = row["primary_location"]["landing_page_url"]
        row["abstract"] = row["abstract_inverted_index"]
        row.setdefault("published_licenses", ["cc-by"])
        return rag.assess(row, item or work(1, "bridges"))[0]

    other = {"landing_page_url": "https://doi.org/10.1234/other"}
    resolver = {"landing_page_url": "http://dx.doi.org/10.1234/EXAMPLE.1"}
    assert reason(record(1, "bridges")) is None
    assert reason(record(1, "bridges", location=resolver)) is None
    assert reason(record(1, "bridges", location=other)) == "doi_mismatch"
    assert reason(record(1, "bridges"), work(2, "bridges")) == "doi_mismatch"
    assert reason(record(1, "bridges", authors_count=2)) == "incomplete_authors"
    assert (
        reason(record(1, "bridges", published_licenses=["cc-by", "cc-by-nc"]))
        == "conflicting_license"
    )


def test_deduplicate_drops_ambiguous_text_and_keeps_lowest_id():
    """Shared text is dropped while republished titles keep one record."""
    base = [
        {"id": f"W{i}", "year": 2024, "title": t, "text": prose(t)}
        for i, t in enumerate(TOPICS)
    ]
    shared = base[0] | {"id": "W10", "title": "Other"}
    title = base[1] | {"id": "W11", "text": prose("rivers")}
    near = base[2] | {
        "id": "W12",
        "title": "Another",
        "text": base[2]["text"] + " It is new.",
    }
    kept, dropped = rag.deduplicate([near, title, shared, *reversed(base)])
    assert [item["id"] for item in kept] == ["W1", "W2", "W3"]
    assert dropped == {"shared_abstract": 2, "same_title_year": 1, "near_duplicate": 1}


def test_build_is_deterministic_and_reports_no_text(tmp_path, monkeypatch):
    """A complete synthetic build honors the contract and stays reproducible."""
    duckdb = pytest.importorskip("duckdb")
    rows = [record(i, topic) for i, topic in enumerate(TOPICS, 1)]
    rows += [
        record(5, "rivers", location={"license": "cc-by-nc"}),
        record(6, "rivers", location={"version": "acceptedVersion"}),
        record(7, "rivers", is_retracted=True),
        record(8, "rivers", language="de"),
        record(9, "rivers"),
        record(10, "rivers", abstract_inverted_index='{"gap":[1]}'),
    ]
    source = tmp_path / "rows.json"
    source.write_text(json.dumps(rows), "utf-8")
    parquet = tmp_path / "2026-01-01-0000.parquet"
    with duckdb.connect() as db:
        db.execute(
            f"COPY (SELECT * REPLACE (abstract_inverted_index::VARCHAR AS abstract_inverted_index)"
            f" FROM read_json('{source}')) TO '{parquet}' (FORMAT parquet)"
        )
    content = parquet.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    shard = snapshot.Shard("2026-01-01", "0000", len(content), digest)
    monkeypatch.setattr(snapshot, "SHARDS", (shard,))
    # W9 is absent from the catalog and must stay out of the corpus.
    names = (*TOPICS, *["rivers"] * 6)
    catalog = [work(i, topic) for i, topic in enumerate(names, 1) if i != 9]
    payload = "".join(json.dumps(item) + "\n" for item in catalog).encode()
    (tmp_path / "extended.jsonl").write_bytes(payload)
    manifest = {"sha256": hashlib.sha256(payload).hexdigest()}
    (tmp_path / "extended.manifest.json").write_text(json.dumps(manifest), "utf-8")

    report = tmp_path / "docs/report.json"
    summary = rag.build(tmp_path, tmp_path, report)
    corpus = tmp_path / "rag/abstracts.jsonl"
    first = corpus.read_bytes(), report.read_bytes()
    rag.build(tmp_path, tmp_path, report)
    assert (corpus.read_bytes(), report.read_bytes()) == first

    documents = [json.loads(line) for line in first[0].splitlines()]
    assert [item["id"] for item in documents] == ["W1", "W2", "W3", "W4"]
    assert list(documents[0]) == [
        "id",
        "title",
        "url",
        "year",
        "authors",
        "field",
        "license",
        "text",
    ]
    assert documents[0]["text"] == prose("bridges")
    assert summary["sha256"] == hashlib.sha256(first[0]).hexdigest()
    assert summary["rejected"] == {"invalid_positions": 1}
    assert summary["funnel"]["in_extended_catalog"] == 5
    assert b"baseline" not in first[1] and b"A model of" not in first[1]

    (tmp_path / "extended.jsonl").write_bytes(payload + b"{}\n")
    with pytest.raises((ValueError, KeyError)):
        rag.build(tmp_path, tmp_path, report)
    assert corpus.read_bytes() == first[0]
