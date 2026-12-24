"""Compare page selection with the full sort that it replaces."""

import json
from itertools import product

import numpy as np
import pytest

from abundance_research.scholar import Scholar, _leading
from abundance_research.scholar_index import build, generation

FIELDS = ["Biology", "Energy", "Physics"]


def full_sort(rows, columns):
    """Sort every row, as the search did before it selected pages."""
    return rows[np.lexsort([-column[rows] for column in reversed(columns)])]


@pytest.mark.parametrize("distinct", [1, 2, 7, 10_000])
@pytest.mark.parametrize("width", [1, 2, 3])
def test_leading_rows_match_a_full_sort_with_ties(distinct, width):
    rng = np.random.default_rng(distinct * 10 + width)
    size = 400
    columns = [
        rng.integers(0, distinct, size).astype(kind)
        for kind in ("i4", "f8", "i8")[:width]
    ]
    for share in (0, 0.01, 0.5, 1):
        rows = np.flatnonzero(rng.random(size) < share)
        expected = full_sort(rows, columns)
        for end in (0, 1, 2, 12, len(rows) - 1, len(rows), len(rows) + 1, 1000):
            end = max(end, 0)
            np.testing.assert_array_equal(_leading(rows, columns, end), expected[:end])


def test_complete_ties_keep_row_order_and_inputs_stay_unchanged():
    rows = np.array([1, 3, 4, 8, 9])
    column = np.zeros(10, dtype="i4")
    column[8] = 5
    before = rows.copy(), column.copy()
    assert _leading(rows, [column, column], 3).tolist() == [8, 1, 3]
    np.testing.assert_array_equal(rows, before[0])
    np.testing.assert_array_equal(column, before[1])


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    directory = tmp_path_factory.mktemp("ranking")
    rng = np.random.default_rng(7)
    papers = [
        {
            "id": f"W{i}",
            # Repeated titles create equal text scores.
            "title": ["Protein folding", "Protein energy", "Solar cells"][i % 3],
            "year": int(rng.integers(2018, 2021)),
            "doi": "",
            "authors": ["A. Author"],
            "url": f"https://example.org/{i}",
            "venue": "Research",
            "source": "OpenAlex",
            "field": FIELDS[int(rng.integers(3))],
            "openAccess": [None, True, False][int(rng.integers(3))],
            "citations": [None, 0, 1, 50][int(rng.integers(4))],
            "references": [],
            "keywords": ["Science"],
        }
        for i in range(240)
    ]
    path = directory / "sample.jsonl"
    path.write_text("\n".join(map(json.dumps, papers)))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SCHOLAR_CACHE_DIR", str(directory / "cache"))
        yield Scholar(build(path, generation(path)))


def reference(index, q, field, since, oa, sort, method):
    """Rebuild the previous result list and profile from a full sort."""
    eligible = index.meta["year"] >= since
    if field:
        eligible &= index.meta["field"] == index.fields.index(field)
    if oa is not None:
        eligible &= index.meta["oa"] == oa
    scores = np.zeros(len(eligible))
    with index.connect() as db:
        if q:
            scores = index._scores(db, q, eligible, method)
            eligible &= scores > 0
        rows = np.flatnonzero(eligible)
        columns = [scores, index.meta["citations"]]
        if sort != "relevance":
            columns.insert(0, index.meta[sort])
        ids = [
            db.execute("SELECT id FROM papers WHERE rowid=?", (int(row),)).fetchone()[0]
            for row in full_sort(rows, columns)
        ]
    return ids, index.profile(rows)


@pytest.mark.parametrize("sort", ["relevance", "year", "citations"])
@pytest.mark.parametrize("q", ["", "protein", '"protein folding"', "absentword"])
@pytest.mark.parametrize("method", ["lexical", "hybrid"])
def test_search_pages_match_a_full_sort(index, q, sort, method):
    for field, since, oa in product(["", "Energy"], [0, 2020], [None, True]):
        expected, profile = reference(index, q, field, since, oa, sort, method)
        for offset, limit in [(0, 12), (12, 12), (100, 50), (230, 20), (500, 5)]:
            result = index.search(
                q, field, since, oa, sort, offset, limit, method, profile=True
            )
            ids = [paper["id"] for paper in result["items"]]
            assert ids == expected[offset : offset + limit]
            assert result["total"] == len(expected)
            assert result["profile"] == profile
