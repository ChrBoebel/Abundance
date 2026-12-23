"""Verify the frozen extended-corpus ranks without opening a search index."""

import csv
import io
from copy import deepcopy

import pytest

from evals.title_hints import BASELINES, METADATA, RECORDING, export, replay

CSV = RECORDING.read_text("utf-8")


def test_recorded_scores_and_intervals():
    reports = replay(CSV)
    lexical, control = reports["lexical"], reports["no_neighbors"]
    assert lexical["queries"] == control["queries"] == 780
    assert (
        lexical["hybrid"]
        == control["hybrid"]
        == pytest.approx(
            {"Hit@1": 684 / 780, "Hit@5": 756 / 780, "MRR@10": 0.918608059}
        )
    )
    assert lexical["lexical"] == pytest.approx(
        {"Hit@1": 634 / 780, "Hit@5": 744 / 780, "MRR@10": 0.873450346}
    )
    assert control["no_neighbors"] == pytest.approx(
        {"Hit@1": 682 / 780, "Hit@5": 759 / 780, "MRR@10": 0.919226699}
    )
    assert lexical["hybrid_minus_lexical_MRR@10_95pct"] == pytest.approx(
        [0.033585699, 0.056537482]
    )
    assert control["hybrid_minus_no_neighbors_MRR@10_95pct"] == pytest.approx(
        [-0.005743997, 0.004225745]
    )


def test_replay_rejects_bad_ranks_and_unbalanced_samples():
    with pytest.raises(ValueError, match="rank"):
        replay(CSV.replace(",1,1,1,", ",11,1,1,", 1))
    with pytest.raises(ValueError, match="first result"):
        replay(CSV.replace(",1,1,1,", ",1,2,1,", 1))
    with pytest.raises(ValueError, match="unbalanced"):
        replay(CSV.rsplit("\n", 2)[0])
    with pytest.raises(ValueError, match="duplicate"):
        replay(CSV + CSV.splitlines()[1])


def test_export_requires_matching_runs_and_safe_cells():
    # Reconstitute the relevant --details fields from the checked-in rows.
    reports = replay(CSV)
    runs = []
    for baseline in BASELINES:
        details = []
        for row in csv.DictReader(io.StringIO(CSV)):
            case = {k: row[k] for k in ("target", "query", "field", "period", "title")}
            entry = {"case": case}
            for name in (baseline, "hybrid"):
                rank = row[f"{name}_rank"]
                entry[name] = {
                    "rank": int(rank) if rank else None,
                    "first_id": row[f"{name}_first_id"] or None,
                }
            details.append(entry)
        runs.append({**METADATA, **reports[baseline], "details": details})
    lexical, control = runs
    assert export(lexical, control) == CSV
    with pytest.raises(ValueError, match="sha256"):
        export(lexical, {**control, "sha256": "wrong"})
    with pytest.raises(ValueError, match="ranks disagree"):
        export(lexical, {**control, "ties": 0})
    for section, key, value in (("case", "query", "changed"), ("hybrid", "rank", 2)):
        changed = deepcopy(control)
        changed["details"][0][section][key] = value
        with pytest.raises(ValueError, match="Runs disagree"):
            export(lexical, changed)
    for run in runs:
        run["details"][0]["case"]["title"] = "  =1+1"
    with pytest.raises(ValueError, match="Unsafe spreadsheet cell"):
        export(lexical, control)
