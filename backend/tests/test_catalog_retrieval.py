"""Exercise the release checks without repeating the full CI ranking run."""

import json
import sys

import pytest

from evals import catalog_retrieval as catalog


@pytest.fixture
def run(monkeypatch):
    rows: list[dict[str, object]] = []
    fields = [str(n) for n in range(26)]
    for field in fields:
        for period in ("1800-2019", "2020-2023", "2024-2026"):
            for _ in range(10):
                i = len(rows)
                rows.append(
                    {
                        "case": {"field": field, "period": period, "target": f"W{i}"},
                        "lexical": {"rank": 1 if i < 650 else 5 if i < 750 else 6},
                        "hybrid": {"rank": 1 if i < 700 else 2 if i < 750 else None},
                    }
                )
    result = {
        "sha256": catalog.SHA256,
        "size": 26000,
        "queries": len(rows),
        "fields": dict.fromkeys(fields),
        "details": rows,
        "lexical": {},
        "hybrid": {},
    }

    def evaluate(path, *, split, details):
        assert path == catalog.CATALOG and path.name == "catalog.jsonl.xz"
        assert split == "test" and details
        return result.copy()

    monkeypatch.setattr(catalog.scholar_eval_full, "evaluate", evaluate)
    monkeypatch.setattr(sys, "argv", ["catalog_retrieval", "--check"])
    return result


def test_boundary_counts_include_rank_five_and_exclude_misses(run, capsys):
    catalog.main()
    report = json.loads(capsys.readouterr().out)
    assert report["lexical"] == {"first": 650, "top_five": 750}
    assert report["hybrid"] == {"first": 700, "top_five": 750}
    assert "details" not in report
    assert catalog.evaluate(details=True)["details"] == run["details"]


@pytest.mark.parametrize("method", ["lexical", "hybrid"])
@pytest.mark.parametrize("index,metric", [(0, "first"), (749, "top_five")])
def test_check_fails_below_each_floor(run, method, index, metric):
    run["details"][index][method]["rank"] = 2 if index == 0 else None
    with pytest.raises(SystemExit, match=f"{method} {metric}"):
        catalog.main()


def test_reject_changed_archive_duplicate_targets_and_unbalanced_groups(run):
    run["sha256"] = "changed"
    with pytest.raises(ValueError, match="catalog release"):
        catalog.evaluate()
    run["sha256"] = catalog.SHA256
    first = run["details"][0]["case"]
    first["target"] = "W1"
    with pytest.raises(ValueError, match="distinct targets"):
        catalog.evaluate()
    first.update(target="W0", period="2020-2023")
    with pytest.raises(ValueError, match="distinct targets"):
        catalog.evaluate()
