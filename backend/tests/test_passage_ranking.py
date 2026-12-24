"""Compare the array ranking with the plain calculation that it replaced."""

import json
import math
import random

import pytest

from abundance_research.adapters import LocalCorpusEvidenceSource, local_corpus
from abundance_research.adapters.local_corpus import MIN_COVERAGE

# Shared beginnings and endings create compounds and parts of compounds.
PARTS = "blatt regen wald klima zucker nerven boden licht strom wasser".split()
WORDS = [a + b for a in PARTS for b in PARTS if a != b] + PARTS


def reference(source, question):
    """Rank with one dictionary entry per passage, as before."""
    db = source._index()

    def rows_with(column, terms):
        query = f"{column} : (" + " OR ".join(f'"{term}"' for term in terms) + ")"
        return {
            row for (row,) in db.execute("SELECT rowid FROM terms WHERE terms MATCH ?", (query,))
        }

    support, matched, neutral, total = {}, {}, {}, 0.0
    terms = source._question_terms(question)
    for term in terms:
        related = source._related_terms(term)
        strengths = {}
        for factor in (0.5, 0.8, 1.0):
            group = [word for word, value in related.items() if value == factor]
            if group:
                strengths.update(dict.fromkeys(rows_with("body", group), factor))
        count = len(strengths)
        weight = math.log(1 + (source._passage_count - count + 0.5) / (count + 0.5))
        total += weight
        for row, factor in strengths.items():
            support[row] = support.get(row, 0.0) + weight * factor
            matched[row] = matched.get(row, 0) + 1
        for row in rows_with("about", list(related)) - strengths.keys():
            neutral[row] = neutral.get(row, 0.0) + weight
    ranked = [
        (row, value)
        for row, value in support.items()
        if row not in source._excluded
        and matched[row] >= min(2, len(terms))
        and value / (total - neutral.get(row, 0.0)) >= MIN_COVERAGE
    ]
    return sorted(ranked, key=lambda item: (-item[1], item[0])), neutral


def open_corpus(path, texts, titles=None):
    rows = [
        {
            "id": f"W{i}",
            "title": titles[i] if titles else f"Title {i}",
            # Every third work has a second version with the same link.
            "url": f"https://doi.org/10.1234/{i - (i % 3 == 2)}",
            "year": 2020,
            "authors": ["Ada Example"],
            "field": "Biology",
            "license": "original-note",
            "text": text,
        }
        for i, text in enumerate(texts)
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), "utf-8")
    return LocalCorpusEvidenceSource(path, passage_chars=120)


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    rng = random.Random(4)
    texts, titles = [], []
    for _ in range(400):
        # Common words come first, so that some match most passages.
        words = [WORDS[-1 - int(len(WORDS) * rng.random() ** 3)] for _ in range(24)]
        texts.append(" ".join(words[:12]).capitalize() + ". " + " ".join(words[12:]).capitalize() + ".")
        titles.append(" ".join(rng.sample(WORDS, 3)))
    return open_corpus(tmp_path_factory.mktemp("ranking") / "corpus.jsonl", texts, titles)


def questions():
    rng = random.Random(9)
    fixed = ["", "the of and", "unbekannt", "wasser", "wasser unbekannt", " ".join(WORDS)]
    return fixed + [" ".join(rng.sample(WORDS, rng.randint(1, 40))) for _ in range(60)]


@pytest.mark.parametrize("excluded", [frozenset(), frozenset(range(1, 200, 2))])
@pytest.mark.parametrize("per_query", [1, 3, local_corpus._TERMS_PER_QUERY, 999])
def test_ranking_is_identical_to_the_plain_calculation(source, monkeypatch, excluded, per_query):
    db = source._index()
    monkeypatch.setattr(source, "_excluded", excluded)
    monkeypatch.setattr(local_corpus, "_TERMS_PER_QUERY", per_query)
    sizes, used_titles = set(), False
    for question in questions():
        expected, neutral = reference(source, question)
        ranked = source._ranked(db, question)
        # Compares every ID, the order and each score to the last bit.
        assert ranked == expected
        assert source._hits(db, ranked, 5) == source._hits(db, expected, 5)
        assert all(type(row) is int and type(score) is float for row, score in ranked)
        sizes.add(len(ranked))
        used_titles |= bool(neutral)
    assert used_titles and 0 in sizes and max(sizes) > source._passage_count / 4


def test_the_questions_need_several_queries_per_term(source):
    source._index()
    related = [source._related_terms(term) for term in source._question_terms(" ".join(PARTS))]
    longest = max(list(terms.values()).count(0.8) for terms in related)
    assert longest > local_corpus._TERMS_PER_QUERY


def test_equal_scores_keep_the_passage_order(tmp_path):
    source = open_corpus(tmp_path / "corpus.jsonl", ["Wasser und Licht."] * 90)
    ranked = source._ranked(source._index(), "wasser licht")
    assert [row for row, _ in ranked] == list(range(1, 91))
    assert len({score for _, score in ranked}) == 1
    assert ranked == reference(source, "wasser licht")[0]


def test_repeated_title_matches_count_once(tmp_path, monkeypatch):
    # Both title words belong to one question term but to different queries.
    monkeypatch.setattr(local_corpus, "_TERMS_PER_QUERY", 1)
    texts = ["Strom fliesst.", "Strom ruht.", "Wasserwald und Wasserlicht im Boden."]
    titles = ["Wasserwald Wasserlicht", "Boden", "Strom"]
    source = open_corpus(tmp_path / "corpus.jsonl", texts, titles)
    for question in ("strom wasser", "strom wasser boden", "strom"):
        assert source._ranked(source._index(), question) == reference(source, question)[0]


def test_a_single_passage_is_found(tmp_path):
    source = open_corpus(tmp_path / "corpus.jsonl", ["Wasser und Licht."])
    ranked = source._ranked(source._index(), "wasser licht")
    assert ranked == reference(source, "wasser licht")[0] and len(ranked) == 1
