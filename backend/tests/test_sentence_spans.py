"""Check that sentence numbers always resolve to the original text."""

from pathlib import Path

import pytest

from abundance_research.application.claim_verification import sentence_spans
from abundance_research.claim_verification_eval_harness import (
    load_claim_verification_dataset,
)

DATASET = Path(__file__).parents[1] / "evals" / "claim-verification-cases.json"


@pytest.mark.parametrize(
    ("passage", "sentences"),
    [
        ("One result. Another one!  Is it new?", ["One result.", "Another one!", "Is it new?"]),
        ("Laut Kim et al. Stieg der Wert, z. B. In Rom. Ende.", ["Laut Kim et al. Stieg der Wert, z. B. In Rom.", "Ende."]),
        ("It rose by 3.5 percent (P = 0.04). “Quoted.” Then it fell.", ["It rose by 3.5 percent (P = 0.04).", "“Quoted.”", "Then it fell."]),
        ("The U.S. Senate voted. Übergänge sind gut.", ["The U.S. Senate voted.", "Übergänge sind gut."]),
        ("A wrapped\nline stays whole. 12 sites joined.", ["A wrapped\nline stays whole. 12 sites joined."]),
        ("Heading\n\nText\n- first item\n- second item", ["Heading", "Text", "- first item", "- second item"]),
        ("no boundary at all", ["no boundary at all"]),
        (" \n ", []),
    ],
)
def test_sentences_keep_all_visible_text_in_order(passage, sentences):
    spans = sentence_spans(passage)
    assert [passage[start:end] for start, end in spans] == sentences
    assert "".join("".join(sentences).split()) == "".join(passage.split())


def test_every_reviewed_quote_can_be_selected_as_one_sentence():
    for case in load_claim_verification_dataset(DATASET).cases:
        text = case.evidence.excerpt
        sentences = [text[start:end].casefold() for start, end in sentence_spans(text)]
        expected = case.expectation.quote_contains.casefold()
        assert sum(expected in sentence for sentence in sentences) == 1, case.id
