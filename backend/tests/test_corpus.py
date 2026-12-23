"""Exercise the OpenAlex import without querying the live API."""

import hashlib
import json
import re
import sys
from collections import Counter
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from scripts import ingest_openalex as corpus


def fixture_row():
    return {
        "id": "https://openalex.org/W123",
        "publication_year": 2021,
        "title": " <i>Energy</i> &amp;\n water ",
        "doi": "https://doi.org/10.1234/ABC#1",
        "primary_topic": {
            "display_name": "Hydropower",
            "field": {"display_name": "Energy"},
            "subfield": {"display_name": "Renewables"},
        },
        "authorships": [{"author": {"display_name": " Anne  Li "}}, {"author": None}],
        "referenced_works": ["https://openalex.org/W5", "W123", "W5", "", "A9"],
        "abstract_inverted_index": {"hidden": [0]},
    }


def test_normalization_and_missing_metadata():
    row = fixture_row()
    work = corpus.normalize(row)
    assert work == {
        "id": "W123",
        "title": "Energy & water",
        "authors": ["Anne Li"],
        "year": 2021,
        "venue": "",
        "doi": "10.1234/abc#1",
        "url": "https://doi.org/10.1234/abc%231",
        "citations": None,
        "field": "Energy",
        "references": ["W5"],
        "openAccess": None,
        "source": "OpenAlex",
        "keywords": ["Hydropower", "Renewables"],
    }
    no_doi = corpus.normalize(
        dict(row, doi=None, open_access={"is_oa": False}, cited_by_count=0)
    )
    assert no_doi["url"] == row["id"]
    assert no_doi["doi"] == ""
    assert no_doi["openAccess"] is False
    assert no_doi["citations"] == 0


@pytest.mark.parametrize(
    "change",
    [
        {"id": "A1"},
        {"publication_year": "unknown"},
        {"doi": "bad"},
        {"title": "  "},
        {"primary_topic": None},
    ],
)
def test_unusable_metadata_is_rejected(change):
    assert corpus.normalize(fixture_row() | change) is None


def test_query_plan_covers_all_fields_and_windows(tmp_path):
    pages = [*corpus.tasks(tmp_path, corpus.PAGES), *corpus.supplements(tmp_path, 8)]
    assert len({path for path, _ in pages}) == len({url for _, url in pages}) == 960
    filters = Counter()
    for _, url in pages:
        params = parse_qs(urlsplit(url).query)
        assert params["sort"] == ["cited_by_count:desc"]
        assert "abstract" not in params["select"][0]
        assert "is_retracted:false" in params["filter"][0]
        filters.update(params["filter"][0].split(","))
    for field in range(11, 37):
        assert filters[f"primary_topic.field.id:{field}"] == 36
    assert filters["has_doi:false"] == 78
    assert filters["type:conference-paper"] == 24


def test_cache_resume_deduplication_and_safe_publish(tmp_path, monkeypatch):
    pages = list(corpus.tasks(tmp_path, (1, 0, 0)))[:2]
    downloader = corpus.Downloader()
    row = fixture_row()
    responses = iter(
        [
            [row, dict(row, title=None)],
            [row, dict(row, id="W99"), dict(row, id="W77", doi=None)],
        ]
    )
    monkeypatch.setattr(downloader, "fetch", lambda url: next(responses))
    for page in pages:
        downloader.download(page)
        downloader.download(page)
    output = tmp_path / "works.jsonl"
    corpus.publish(pages, output)
    data = output.read_bytes()
    assert [json.loads(line)["id"] for line in data.splitlines()] == ["W123", "W77"]
    manifest = json.loads((tmp_path / "works.manifest.json").read_text())
    assert manifest["totals"]["invalid"] == 1
    assert manifest["totals"]["duplicates"] == 2
    assert manifest["sha256"] == hashlib.sha256(data).hexdigest()
    with pytest.raises(ValueError, match="Inconsistent cache"):
        corpus.publish([pages[0], (pages[1][0], "changed query")], output)
    assert output.read_bytes() == data


def test_damaged_normalized_record_cannot_replace_output(tmp_path, monkeypatch):
    task = next(corpus.tasks(tmp_path, (1, 0, 0)))
    downloader = corpus.Downloader()
    monkeypatch.setattr(downloader, "fetch", lambda url: [fixture_row()])
    downloader.download(task)
    page = json.loads(task[0].read_text())
    page["works"][0]["citations"] = -1
    task[0].write_text(json.dumps(page))
    with pytest.raises(ValueError, match="Invalid normalized work"):
        corpus.publish([task], tmp_path / "works.jsonl")
    assert list(tmp_path.iterdir()) == [task[0]]


def test_offline_mode_never_fetches_missing_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(
        sys, "argv", ["ingest", "--offline", "--cache-dir", str(tmp_path)]
    )
    monkeypatch.setattr(
        corpus.Downloader, "fetch", lambda *args: pytest.fail("network")
    )
    with pytest.raises(SystemExit) as exc:
        corpus.main()
    assert exc.value.code == 2


def test_long_retry_after_stops_download(tmp_path, monkeypatch):
    def limited(*args, **kwargs):
        raise HTTPError(
            "https://api.openalex.org", 429, "Limit", {"Retry-After": "240"}, None
        )

    monkeypatch.setattr(corpus, "urlopen", limited)
    downloader = corpus.Downloader()
    with pytest.raises(HTTPError):
        downloader.download(next(corpus.tasks(tmp_path, (1, 0, 0))))
    assert downloader.stopped.is_set()
    assert not list(tmp_path.iterdir())


def test_versioned_sample_integrity():
    data = (corpus.DATA / "sample.jsonl").read_bytes()
    manifest = json.loads((corpus.DATA / "sample.manifest.json").read_text())
    assert manifest["sha256"] == hashlib.sha256(data).hexdigest()
    works = [json.loads(line) for line in data.splitlines()]
    assert (
        len(works)
        == len({w["id"] for w in works})
        == manifest["totals"]["works"]
        == 1008
    )
    dois = [w["doi"] for w in works if w["doi"]]
    assert len(set(dois)) == len(dois) == manifest["totals"]["with_doi"] < len(works)
    assert Counter(w["field"] for w in works) == manifest["fields"]
    expected = corpus.normalize(fixture_row()).keys()
    for work in works:
        assert work.keys() == expected
        assert re.fullmatch(r"W[0-9]+", work["id"])
        assert work["id"] not in work["references"]
        assert work["source"] == "OpenAlex"
    for start, end in [(1800, 2019), (2020, 2023), (2024, 2026)]:
        assert len({w["field"] for w in works if start <= w["year"] <= end}) == 26
