"""Check that short markers always resolve to the exact pair and original text."""

import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from abundance_research.adapters.models import (
    OpenRouterResearchModel,
    PairVerdictBatchDraft,
)
from abundance_research.application.claim_verification import sentence_spans
from abundance_research.application.errors import ResearchFailure
from abundance_research.claim_verification_eval_harness import (
    load_claim_verification_dataset,
)
from abundance_research.domain import (
    Claim,
    ClaimVerificationVerdict,
    EvidenceRecord,
    Inquiry,
    ResearchReport,
)

DATASET = Path(__file__).parents[1] / "evals" / "claim-verification-cases.json"
FIRST = "The trial had 40 sites. Costs fell by 12 percent.\nNo harm was seen. Sites were urban. It ended early."
SECOND = "A survey followed. Satisfaction rose by 3 points."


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


def pairs():
    return [
        (
            Claim(id=f"claim-{name}", statement=statement, evidence_ids=[f"ev-{name}"]),
            EvidenceRecord(id=f"ev-{name}", title=name, url=f"https://example.org/{name}", excerpt=text),
        )
        for name, statement, text in (
            ("a", "Costs fell by 12 percent.", FIRST),
            ("b", "Satisfaction rose by 3 points.", SECOND),
        )
    ]


def verdict(pair, first, last=None, **values):
    return {
        "pair": pair,
        "first_sentence": first,
        "last_sentence": first if last is None else last,
        "verdict": "supports",
        **values,
    }


def bind(*verdicts):
    batch = pairs()
    excerpts = {(claim.id, record.id): record.excerpt for claim, record in batch}
    draft = PairVerdictBatchDraft.model_validate({"verdicts": verdicts})
    resolved = OpenRouterResearchModel.resolve_verdicts(batch, draft, excerpts=excerpts)
    return OpenRouterResearchModel.bind_verifications(batch, resolved, excerpts=excerpts)


def test_markers_and_ranges_resolve_to_original_ids_and_text():
    # The first pair owns sentences 1 to 5, the second pair 6 and 7.
    second, first = bind(verdict("P2", 7), verdict("P1", 2, 3))
    assert (first.claim_id, first.evidence_id) == ("claim-a", "ev-a")
    assert first.quote == "Costs fell by 12 percent.\nNo harm was seen."
    assert (second.claim_id, second.evidence_id) == ("claim-b", "ev-b")
    assert second.quote == "Satisfaction rose by 3 points."
    assert {first.verdict, second.verdict} == {ClaimVerificationVerdict.SUPPORTS}


@pytest.mark.parametrize(
    ("first", "last"),
    [(7, 7), (5, 6), (3, 2), (1, 4), (0, 0), (-1, -1), (99, 99)],
    ids=["other-pair", "across-pairs", "reversed", "too-long", "zero", "negative", "unknown"],
)
@pytest.mark.parametrize("decision", ["supports", "contradicts"])
def test_invalid_ranges_never_carry_a_decisive_verdict(first, last, decision):
    (row,) = bind(verdict("P1", first, last, verdict=decision))
    assert row.quote is None
    assert row.verdict is ClaimVerificationVerdict.INSUFFICIENT


def test_unknown_and_repeated_markers_are_dropped():
    assert bind(verdict("P3", 1), verdict("claim-a", 1), verdict("p1", 2)) == []
    rows = bind(verdict("P1", 2), verdict("P1", 2, verdict="contradicts"), verdict("P2", 7))
    assert [row.claim_id for row in rows] == ["claim-b"]


def test_many_limitations_do_not_discard_a_verdict():
    (row,) = bind(verdict("P1", 2, limitations=["", *(f"Limit {i}" for i in range(15))]))
    assert row.verdict is ClaimVerificationVerdict.SUPPORTS
    assert row.limitations == [f"Limit {i}" for i in range(10)]


class FakeChat:
    """Return one prepared reply and keep the messages."""

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def with_structured_output(self, schema, **options):
        assert schema is PairVerdictBatchDraft
        return self

    async def ainvoke(self, messages):
        self.calls.append(messages)
        return self.reply


async def verify(reply):
    chat = FakeChat(reply)
    model = OpenRouterResearchModel("test-key", chat_model_factory=lambda *_: chat)
    inquiry = Inquiry(question="What changed?")
    batch = pairs()
    report = ResearchReport(
        inquiry_id=inquiry.id,
        title="Result",
        summary="Two claims.",
        claims=[claim for claim, _ in batch],
        evidence=[record for _, record in batch],
    )
    return chat, model.verify_claims(inquiry, report, model="deepseek-v4-flash")


@pytest.mark.asyncio
async def test_request_has_short_markers_and_the_complete_passage():
    chat, rows = await verify({"verdicts": [verdict("P1", 2), verdict("P2", 7)]})
    assert [row.claim_id for row in await rows] == ["claim-a", "claim-b"]
    content = chat.calls[0][1].content
    sent = json.loads(content)["pairs"]
    assert [pair["pair"] for pair in sent] == ["P1", "P2"]
    assert [list(pair["evidence_sentences"]) for pair in sent] == [list("12345"), list("67")]
    for pair, text in zip(sent, (FIRST, SECOND), strict=True):
        assert " ".join(pair["evidence_sentences"].values()).split() == text.split()
    assert not [value for value in ("claim-a", "claim-b", "ev-a", "ev-b") if value in content]


@pytest.mark.asyncio
async def test_truncated_answer_is_rejected_even_if_it_can_be_parsed():
    raw = AIMessage(content="{}", response_metadata={"finish_reason": "length"})
    chat, rows = await verify({"raw": raw, "parsed": {"verdicts": [verdict("P1", 2)]}})
    with pytest.raises(ResearchFailure) as caught:
        await rows
    assert caught.value.code.value == "model_output_invalid"
    # One attempt for the batch and the existing single retry.
    assert len(chat.calls) == 2


def test_every_reviewed_quote_can_be_selected_as_one_sentence():
    for case in load_claim_verification_dataset(DATASET).cases:
        text = case.evidence.excerpt
        sentences = [text[start:end].casefold() for start, end in sentence_spans(text)]
        expected = case.expectation.quote_contains.casefold()
        assert sum(expected in sentence for sentence in sentences) == 1, case.id
