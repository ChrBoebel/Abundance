"""Check the notice audit with invented records only."""

import csv
import hashlib
import json
import stat
import sys

import pytest

from scripts import audit_notices as audit
from scripts.audit_notices import CONCERN, CORRECTION, REINSTATEMENT, RETRACTION, Notice

SECRET = "Private title"


def export(path, *rows, columns=None):
    """Write (original DOI, type, date, notice DOI[, title]) rows as a CSV export."""
    header = columns or ["Record ID", "Title", "Author", "RetractionDate", "RetractionDOI",
                         "OriginalPaperDOI", "RetractionNature", "Reason", ""]
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, header, extrasaction="ignore")
        writer.writeheader()
        for number, (original, nature, date, notice, *title) in enumerate(rows, 1):
            writer.writerow({
                "Record ID": number, "Title": title[0] if title else f'{SECRET},\n"{original}"',
                "Author": "Private Person", "Reason": "+Private reason;", "RetractionDate": date,
                "RetractionDOI": notice, "OriginalPaperDOI": original, "RetractionNature": nature,
            })
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def corpus(path, *works):
    path.write_text("".join(json.dumps(work) + "\n" for work in works), "utf-8")
    return path


def work(doi, **changes):
    return {"id": "W1", "title": SECRET, "doi": doi, "url": f"https://doi.org/{doi}"} | changes


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (" 10.1234/ABC.5 ", "10.1234/abc.5"),
        ("DOI: 10.1234/abc", "10.1234/abc"),
        ("http://dx.doi.org/10.1234/A%28b%29", "10.1234/a(b)"),
        # A percent sign can belong to a bare DOI. Case folding is ASCII only.
        ("10.1234/a%28b", "10.1234/a%28b"),
        ("10.1234/ÄSS", "10.1234/Äss"),
        ("10.1002/(SICI)1-2(1999)3:4<5::AID-X>3.0.CO;2-A", "10.1002/(sici)1-2(1999)3:4<5::aid-x>3.0.co;2-a"),
        # Punctuation at the end is not guessed away.
        ("10.1234/abc.", "10.1234/abc."),
        ("10.1234/a;10.1234/b", None),
        ("10.1234/a b", None),
        ("10.1234/a\u200bb", None),
        ("https://doi.org/10.1234/a?x=1", None),
        ("https://doi.org/10.1234/%ff", None),
        ("https://example.org/10.1234/a", None),
        ("unavailable", None),
        ("", None),
    ],
)
def test_normalization_is_exact(value, expected):
    assert audit.normalize_doi(value) == expected


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        (work("10.1234/A"), ("10.1234/a", "reliable")),
        ({"url": "https://doi.org/10.1234/a"}, ("10.1234/a", "reliable")),
        (work("10.1234/a", url="https://openalex.org/W1"), ("10.1234/a", "reliable")),
        (work("10.1234/a", url="https://doi.org/10.1234/b"), (None, "conflicting")),
        (work("10.12/a"), (None, "invalid")),
        ({"url": "https://doi.org/broken"}, (None, "invalid")),
        (work("", url="https://openalex.org/W1"), (None, "missing")),
        ({"url": "https://arxiv.org/abs/2302.06590"}, (None, "missing")),
        ({}, (None, "missing")),
    ],
)
def test_corpus_dois(item, expected):
    assert audit.work_doi(item) == expected


@pytest.mark.parametrize(
    ("events", "status", "since", "doubts"),
    [
        ([(1, CONCERN), (2, RETRACTION)], "retracted", 2, []),
        ([(1, RETRACTION), (2, REINSTATEMENT)], "reinstated", 2, []),
        ([(1, RETRACTION), (2, REINSTATEMENT), (3, RETRACTION)], "retracted", 3, []),
        ([(1, REINSTATEMENT), (2, CORRECTION)], "reinstated", 1, []),
        ([(1, REINSTATEMENT), (2, CONCERN)], "expression_of_concern", 2, []),
        ([(1, CORRECTION), (1, RETRACTION)], "retracted", 1, []),
        ([(1, RETRACTION), (2, CORRECTION)], "retracted", 1, ["other_notice_after_retraction"]),
        ([(1, CONCERN), (2, CORRECTION)], "expression_of_concern", 1, ["correction_after_expression_of_concern"]),
        ([(1, CONCERN), (2, RETRACTION), (2, REINSTATEMENT)], "expression_of_concern", 1,
         ["retraction_and_reinstatement_on_one_day"]),
        ([(1, RETRACTION), (1, REINSTATEMENT)], None, None, ["retraction_and_reinstatement_on_one_day"]),
        ([(0, RETRACTION), (2, CORRECTION)], "corrected", 2, ["undated_notice"]),
        ([(0, RETRACTION)], "retracted", None, []),
    ],
)
def test_status_never_hides_a_contradiction(events, status, since, doubts):
    days = {0: "", 1: "2024-01-01", 2: "2024-02-01", 3: "2024-03-01"}
    notices = [Notice(days[day], nature, "") for day, nature in reversed(events)]
    assert audit.classify(notices) == (status, days[since] if since else None, doubts)


@pytest.fixture
def files(tmp_path):
    source, digest = export(
        tmp_path / "notices.csv",
        ("10.1234/A", RETRACTION, "3/4/2024 0:00", "10.1234/notice"),
        ("10.1234/A", CONCERN, "12/31/2023 0:00", "unavailable"),
        # Publishers often reuse the DOI of the article for the notice.
        ("10.1234/same", REINSTATEMENT, "1/2/2025 0:00", "10.1234/SAME"),
        ("10.1234/volume", RETRACTION, "1/2/2025 0:00", "10.1234/bulk", "One"),
        ("10.1234/volume", RETRACTION, "1/2/2025 0:00", "10.1234/bulk", "Two"),
        ("10.1234/chain", CORRECTION, "1/2/2025 0:00", ""),
        ("10.1234/absent", RETRACTION, "1/2/2025 0:00", "10.1234/chain"),
        ("Unavailable", RETRACTION, "1/2/2025 0:00", "10.1234/lost"),
    )
    works = corpus(
        tmp_path / "works.jsonl",
        work("10.1234/a"),
        {"id": "W2", "url": "https://doi.org/10.1234/A"},
        *(work(f"10.1234/{name}") for name in ("same", "volume", "chain", "notice", "lost", "clean")),
        work("", url="https://openalex.org/W1"),
        work("10.1234/a", url="https://doi.org/10.1234/b"),
    )
    return source, digest, works


def test_report_is_anonymous_and_matches_originals_only(files):
    source, digest, works = files
    report, matches = audit.audit(works, audit.read_notices(source, digest))
    assert report["corpus"]["doi"] == {"reliable": 8, "missing": 1, "invalid": 0, "conflicting": 1}
    assert report["matched"] == {
        "records": 5,
        "distinct_dois": 4,
        "status": {"retracted": 2, "reinstated": 1, "undetermined": 1, "corrected": 1},
        "with_notice_type": {RETRACTION: 3, CONCERN: 2, REINSTATEMENT: 1, CORRECTION: 1},
        "uncertain_records": 2,
        "uncertain": {"doi_shared_by_several_papers": 1, "doi_also_used_for_another_notice": 1},
    }
    # The work under the notice DOI is no hit. The row without an original DOI is unusable.
    assert report["unmatched"] == {
        "without_reliable_doi": 2, "with_reliable_doi": 3, "doi_known_only_as_notice": 1,
    }
    assert report["source"]["without_reliable_original_doi"] == 1
    assert report["source"]["notice_doi_equals_original_doi"] == 1
    text = json.dumps(report)
    assert "Private" not in text and "10.1234" not in text and str(works.parent) not in text
    assert "not an assessment" in report["note"] and "says nothing" in report["note"]
    assert [item["doi"][8:] for item in matches] == ["a", "chain", "same", "volume"]
    assert matches[0] == {
        "doi": "10.1234/a", "status": "retracted", "status_date": "2024-03-04", "uncertain": [],
        "notices": [
            {"type": CONCERN, "date": "2023-12-31", "doi": None},
            {"type": RETRACTION, "date": "2024-03-04", "doi": "10.1234/notice"},
        ],
    }


def run(monkeypatch, *arguments):
    monkeypatch.setattr(sys, "argv", ["audit_notices.py", *map(str, arguments)])
    audit.main()


def test_private_list_is_written_only_on_request(files, tmp_path, monkeypatch, capsys):
    source, digest, works = files
    before = source.read_bytes(), works.read_bytes()
    options = (source, works, "--sha256", digest)
    run(monkeypatch, *options)
    printed = capsys.readouterr().out
    assert sorted(path.name for path in tmp_path.iterdir()) == ["notices.csv", "works.jsonl"]

    output = tmp_path / "matches.json"
    run(monkeypatch, *options, "--matches", output)
    assert capsys.readouterr().out == printed
    content = output.read_bytes()
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert len(json.loads(content)["matches"]) == 4 and b"Private" not in content
    with pytest.raises(SystemExit):
        run(monkeypatch, *options, "--matches", output)
    assert "--replace" in capsys.readouterr().err
    run(monkeypatch, *options, "--matches", output, "--replace")
    assert output.read_bytes() == content
    with pytest.raises(SystemExit):
        run(monkeypatch, *options, "--matches", works, "--replace")
    assert (source.read_bytes(), works.read_bytes()) == before


def test_damaged_inputs_fail_without_quoting_them(files, tmp_path, monkeypatch, capsys):
    source, digest, works = files
    row = ("10.1234/a", RETRACTION, "1/2/2025 0:00", "")
    with pytest.raises(ValueError, match="SHA-256"):
        audit.read_notices(source)
    for name, rows, columns, message in (
        ("type", [("10.1234/a", "Something new", "1/2/2025 0:00", "")], None, "unknown type"),
        ("header", [row], ["Title", "OriginalPaperDOI"], "columns"),
    ):
        damaged, sha = export(tmp_path / f"{name}.csv", *rows, columns=columns)
        with pytest.raises(ValueError, match=message):
            audit.read_notices(damaged, sha)
    works.write_text(f'{{"title": "{SECRET}"', "utf-8")
    for path in (works, tmp_path / "missing.jsonl"):
        with pytest.raises(SystemExit):
            run(monkeypatch, source, path, "--sha256", digest)
        error = capsys.readouterr().err
        assert error and SECRET not in error and str(tmp_path) not in error
