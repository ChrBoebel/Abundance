"""Exercise the offline audit on the bundled sample and small damaged exports."""

import hashlib
import json
import random
import statistics
import sys
from collections import Counter

import pytest

from scripts import audit_corpus

WORK = {
    "id": "W1",
    "doi": "10.1234/abc#1",
    "url": "https://doi.org/10.1234/abc%231",
    "title": "Solar Energy",
    "source": "OpenAlex",
    "field": "Energy",
    "year": 2024,
    "openAccess": None,
    "citations": None,
    "venue": "",
    "authors": [],
    "keywords": [],
    "references": ["W2", "W99"],
}


@pytest.fixture
def export(tmp_path):
    rows = [
        WORK,
        dict(
            WORK,
            id="W2",
            doi="",
            url="https://openalex.org/W2",
            references=[],
            title="SOLAR ENERGY",
            openAccess=False,
            citations=0,
        ),
        dict(
            WORK,
            id="W3",
            doi="",
            url="https://openalex.org/W3",
            references=["W99"],
            year=2023,
            openAccess=True,
            citations=4,
        ),
    ]
    path = tmp_path / "works.jsonl"
    path.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows))
    manifest = {
        "schema_version": 1,
        "sample": False,
        "source": "https://api.openalex.org/works",
        "license": "CC0-1.0",
        "file": path.name,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "fields": {"Energy": 3},
        "years": {"2023": 1, "2024": 2},
        "totals": {
            "received": 4,
            "invalid": 1,
            "duplicates": 0,
            "works": 3,
            "with_doi": 1,
            "open_access": 1,
            "without_authors": 3,
            "without_venue": 3,
            "without_references": 1,
            "references": 3,
        },
    }
    path.with_suffix(".manifest.json").write_text(json.dumps(manifest))
    return path


def test_forward_links_external_references_and_missing_values(export):
    result = audit_corpus.audit(export)
    stats = result["totals"]
    assert stats["local_links"] == stats["with_local_references"] == 1
    assert stats["only_external_references"] == 1
    assert result["locally_cited"] == result["isolated"] == 1
    assert result["works_sharing_title_and_year"] == 2
    assert (
        stats["unknown_access"] == stats["unknown_citations"] == stats["uncited"] == 1
    )
    assert result["by_doi"]["absent"]["works"] == 2
    assert result["by_window"]["2024-2026"]["median_citations"] == 0
    assert result["by_window"]["1800-2019"]["median_citations"] is None
    assert result["citation_diagnostics"]["later_target_links"] == 0
    assert result["citation_diagnostics"]["max_gap_years"] == 0
    assert result["citation_diagnostics"]["works_above_global_count"] == 1


def test_local_citation_gaps_and_global_counts_in_either_file_order(tmp_path):
    # W1 cites eight local works and an external one. W7 also cites W6.
    # Only W3 (1 > 0) and W6 (2 > 1) exceed their known global counts.
    rows = [dict(WORK, year=2000, references=[f"W{i}" for i in range(2, 11)])]
    for i, gap in enumerate((1, 4, 5, 9, 10, 11, 0, -1), start=2):
        rows.append(
            dict(
                WORK,
                id=f"W{i}",
                year=2000 + gap,
                doi="",
                url=f"https://openalex.org/W{i}",
                references=["W6"] if i == 7 else [],
                citations={3: 0, 5: None}.get(i, 1),
            )
        )
    path = tmp_path / "links.jsonl"
    for order in (rows, rows[::-1]):
        path.write_text("\n".join(map(json.dumps, order)))
        report = audit_corpus.inspect_export(path)
        assert report["totals"]["local_links"] == 9
        assert report["locally_cited"] == 8
        assert report["isolated"] == 0
        assert report["citation_diagnostics"] == {
            "later_target_links": 6,
            "exactly_1_year_later": 1,
            "at_least_5_years_later": 4,
            "at_least_10_years_later": 2,
            "max_gap_years": 11,
            "works_above_global_count": 2,
        }


def test_median_from_counts_matches_the_standard_library():
    assert audit_corpus._median(Counter()) is None
    values = random.Random(1)
    for size in [*range(1, 12), 500, 501]:
        for spread in (1, 3, 1000):
            sample = [values.randrange(spread) for _ in range(size)]
            result = audit_corpus._median(Counter(sample))
            expected = statistics.median(sample)
            assert (result, type(result)) == (expected, type(expected))


def test_title_groups_respect_case_year_and_unusual_unicode():
    groups = audit_corpus._TitleGroups()
    for title, year in [
        ("STRASSE", 2020),
        ("Straße", 2020),
        ("Straße", 2021),
        ("Alone", 2020),
        ("\ud800", 2020),
        ("\ud800", 2020),
        ("\ud801", 2020),
    ]:
        groups.add(title, year)
    assert groups.shared() == 4


@pytest.mark.parametrize("line", [b'{"id":"W1","id":"W2"}', b"{", b"\xff"])
def test_invalid_json_line(export, line):
    with export.open("ab") as stream:
        stream.write(line)
    with pytest.raises(ValueError, match="line 4"):
        audit_corpus.audit(export)


@pytest.mark.parametrize(
    "change,error",
    [
        ({"abstract": "unexpected"}, "schema"),
        ({"id": "A1"}, "work ID"),
        ({"year": 2027}, "year"),
        ({"doi": "10.1234/ABC"}, "DOI"),
        ({"url": "https://doi.org/10.1234/other"}, "URL"),
        ({"title": " "}, "title"),
        ({"authors": [None]}, "authors"),
        ({"citations": True}, "citation"),
        ({"citations": -1}, "citation"),
        ({"citations": 2**63}, "citation"),
        ({"openAccess": 1}, "openAccess"),
        ({"references": ["W1"]}, "reference"),
        ({"references": ["W2", "W2"]}, "reference"),
        ({"references": ["A5"]}, "reference"),
        ({"references": []}, "duplicate work ID"),
        ({"id": "W4"}, "duplicate DOI"),
    ],
)
def test_bad_row_identifies_line_before_manifest_check(export, change, error):
    with export.open("a") as stream:
        stream.write(json.dumps(WORK | change) + "\n")
    with pytest.raises(ValueError, match=f"line 4: .*{error}"):
        audit_corpus.audit(export)


@pytest.mark.parametrize(
    "key", ["sha256", "years", "fields", "totals.references", "totals.received"]
)
def test_detect_manifest_drift(export, key):
    path = export.with_suffix(".manifest.json")
    data = json.loads(path.read_bytes())
    if key.startswith("totals."):
        data["totals"][key.split(".")[1]] += 1
    else:
        data[key] = None
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=f"manifest mismatch: {key}"):
        audit_corpus.audit(export)


def test_sample_cli_regression(monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "argv", ["audit", "--min-works", "1008", "--min-local-links", "1600"]
    )
    audit_corpus.main()
    report = json.loads(capsys.readouterr().out)
    assert report["file"] == "sample.jsonl"
    assert report["isolated"] == 345
    assert report["totals"]["with_local_references"] == 482
    assert report["citation_diagnostics"] == {
        "later_target_links": 22,
        "exactly_1_year_later": 11,
        "at_least_5_years_later": 0,
        "at_least_10_years_later": 0,
        "max_gap_years": 4,
        "works_above_global_count": 0,
    }
    assert all(min(w["fields"].values()) >= 12 for w in report["by_window"].values())


@pytest.mark.parametrize(
    "args,error",
    [
        ([], "expected all 26 fields"),
        (["--min-works", "1009"], "works: 1008 below minimum"),
        (["--min-local-links", "1601"], "local_links: 1600 below minimum"),
    ],
)
def test_cli_fails_closed(export, monkeypatch, capsys, args, error):
    monkeypatch.setattr(sys, "argv", ["audit", *(args or [str(export)])])
    with pytest.raises(SystemExit) as exc:
        audit_corpus.main()
    assert exc.value.code == 1
    output = capsys.readouterr()
    assert error in output.err
    assert not output.out
