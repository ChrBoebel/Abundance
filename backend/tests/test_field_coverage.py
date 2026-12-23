"""Test field, publication window and DOI breakdowns of local citation links."""

import csv
import io
import json
import sys

import pytest

from scripts import field_coverage


def test_direction_windows_doi_and_isolation(tmp_path):
    def work(key, year, refs, *, field="A", doi=""):
        return dict(id=key, field=field, year=year, doi=doi, references=refs)

    records = [
        work("W1", 2019, ["W2", "W3", "W99"], doi="10.1234/one"),
        work("W2", 2020, []),
        work("W3", 2023, ["W2"], field="B"),
        work("W4", 2024, ["W99"]),
        work("W5", 2025, []),
        work("W6", 2026, ["W7"]),
        work("W7", 1800, ["W99"]),
    ]
    path = tmp_path / "synthetic.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in records))
    groups = field_coverage.coverage(path, ["B", "A"])
    result = {(g.field, g.window, g.doi): g for g in groups}
    assert len(result) == 2 * 3 * 2
    assert sum(g.works for g in groups) == 7

    source = result["A", "1800-2019", "present"]
    assert source.intra_field_links == source.inter_field_links == 1
    assert source.references == 3 and source.with_local_references == 1
    assert source.row()["local_reference_pct"] == "66.67"
    assert source.row()["inter_field_pct"] == "50.00"
    assert source.isolated == source.locally_cited == 0

    # Two local citations to the same target count as one locally cited work.
    target = result["A", "2020-2023", "absent"]
    assert target.works == target.locally_cited == target.without_references == 1
    assert target.isolated == 0
    assert target.row()["local_reference_pct"] == ""
    assert target.row()["isolated_pct"] == "0.00"
    both = result["B", "2020-2023", "absent"]
    assert both.inter_field_links == both.locally_cited == 1

    gap = result["A", "2024-2026", "absent"]
    assert gap.without_references == gap.only_external_references == 1
    assert gap.with_local_references == gap.intra_field_links == 1
    assert gap.isolated == 2 and gap.isolated_without_references == 1
    assert gap.row()["isolated_pct"] == "66.67"
    cited = result["A", "1800-2019", "absent"]
    assert cited.only_external_references == cited.locally_cited == 1
    assert cited.isolated == 0
    assert cited.row()["inter_field_pct"] == ""
    assert cited.row()["local_reference_pct"] == "0.00"
    assert result["A", "2024-2026", "present"].row()["isolated_pct"] == ""

    path.write_text("".join(json.dumps(row) + "\n" for row in reversed(records)))
    assert field_coverage.coverage(path, ["A", "B"]) == groups


def test_sample_csv(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["field_coverage"])
    field_coverage.main()
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert len(rows) == len({(r["field"], r["window"], r["doi"]) for r in rows}) == 156
    assert sum(int(r["works"]) for r in rows) == 1008
    assert sum(int(r["works"]) for r in rows if r["doi"] == "absent") == 158
    assert sum(int(r["local_links"]) for r in rows) == 1600
    assert sum(int(r["isolated"]) for r in rows) == 345
    for row in rows:
        assert int(row["works"]) == sum(
            int(row[key])
            for key in (
                "without_references",
                "only_external_references",
                "with_local_references",
            )
        )


def test_damaged_export_emits_no_csv(tmp_path, monkeypatch, capsys):
    path = tmp_path / "broken.jsonl"
    path.write_text('{"id":"W1","id":"W1"}\n')
    path.with_suffix(".manifest.json").write_text("{}")
    monkeypatch.setattr(sys, "argv", ["field_coverage", str(path)])
    with pytest.raises(SystemExit) as exc:
        field_coverage.main()
    assert exc.value.code == 1
    output = capsys.readouterr()
    assert not output.out
    assert "line 1: duplicate JSON key" in output.err
