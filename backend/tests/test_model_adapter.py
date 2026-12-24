"""Offline tests of the model roles: requests, label binding and usage."""

import json

import pytest

from abundance_research.adapters.models import (
    MAX_FINDINGS,
    ClaimDraft,
    CompositionDraft,
    FindingDraft,
    OpenRouterResearchModel,
    ReadingDraft,
    ReportDraft,
)
from abundance_research.adapters.openrouter_client import ModelCatalog, OpenRouterClient
from abundance_research.application.claim_verification import sentence_spans
from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.application.focus import GAP
from abundance_research.domain import (
    Claim,
    ClaimEvidenceVerification,
    ClaimVerificationVerdict,
    Confidence,
    CounterEvidence,
    EvidenceRecord,
    EvidenceRelation,
    Finding,
    Inquiry,
    Origin,
    ResearchPlan,
)

ALIAS = ModelCatalog.DEFAULT_ALIAS
TEXT = (
    "We studied 1612 employees in 2021. Attrition fell by 33 percent. "
    "Performance grades did not differ. The trial covered a single company."
)


class Chat:
    """Answer each request with the next prepared object and keep the payloads."""

    def __init__(self, *answers: dict) -> None:
        self.answers = list(answers)
        self.requests: list[dict] = []

    def with_structured_output(self, schema, **options):
        assert "tools" not in options
        return self

    async def ainvoke(self, messages):
        self.requests.append(json.loads(messages[1].content))
        return {"parsed": self.answers.pop(0)}


def build(*answers: dict) -> tuple[OpenRouterResearchModel, Chat]:
    chat = Chat(*answers)
    client = OpenRouterClient("test-key", chat_model_factory=lambda model, tokens: chat)
    return OpenRouterResearchModel(client), chat


def record(**fields) -> EvidenceRecord:
    return EvidenceRecord(
        **{
            "id": "ev-1",
            "inquiry_id": "inq",
            "unit_id": "unit",
            "title": "Hybrid work study",
            "url": "https://example.org/study",
            "excerpt": TEXT,
            **fields,
        }
    )


def finding(name: str, evidence_id: str = "ev-1", **fields) -> Finding:
    return Finding(
        id=name,
        evidence_id=evidence_id,
        statement=fields.pop("statement", f"Statement {name}"),
        quote=fields.pop("quote", f"Quote {name}"),
        relation=fields.pop("relation", EvidenceRelation.CONTEXT),
    )


def facet(question: str, relation: str = "context") -> dict:
    return {
        "question": question,
        "relation": relation,
        "catalog_query": "hybrid work attrition",
        "passage_query": "Hybrid work lowers attrition.",
        "web_query": "hybrid work trial",
    }


INQUIRY = Inquiry(question="Senkt hybride Arbeit die Kündigungen?")
PLAN = {"objective": "Wirkung prüfen", "facets": [facet("Was ist gemessen?")]}


@pytest.mark.parametrize("alias", ModelCatalog.aliases())
async def test_every_model_receives_a_compatible_request(alias, monkeypatch) -> None:
    client = OpenRouterClient("test-key")
    sdk = client._build_chat_model(ModelCatalog.resolve(alias), 1).client  # noqa: SLF001
    captured: dict = {}

    async def send_async(self, **params):
        captured.update(params)
        return {
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
                "cost": 0.001,
            },
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(
                            {**PLAN, "source_strategy": [], "completion_criteria": []}
                        ),
                    },
                    "finish_reason": "stop",
                }
            ],
        }

    monkeypatch.setattr(type(sdk.chat), "send_async", send_async)
    model = OpenRouterResearchModel(client, planning_tokens=1234)
    plan = await model.create_plan(INQUIRY, model=alias)

    assert plan.objective == "Wirkung prüfen"
    usage = model.drain_usage(INQUIRY.id)
    assert (usage.total_tokens, usage.cost_usd) == (15, pytest.approx(0.001))
    assert captured["model"] == ModelCatalog.resolve(alias)
    assert captured["max_tokens"] == 1234
    assert "tools" not in captured
    assert captured["provider"]["require_parameters"]
    assert captured["provider"]["sort"] == ("price" if alias == ALIAS else "throughput")
    spec = captured["response_format"]["json_schema"]
    assert spec["strict"]
    for schema in (spec["schema"], spec["schema"]["properties"]["facets"]["items"]):
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])
    assert '"maxItems":' not in json.dumps(spec)
    assert '"default":' not in json.dumps(spec)
    if alias in {"gpt-6.1-terra", "claude-sonnet-5.6"}:
        assert "temperature" not in captured
    else:
        assert captured["temperature"] == 0
    if alias in {"deepseek-v4-flash", "gemini", "deepseek"}:
        assert "reasoning" not in captured
    else:
        assert captured["reasoning"] == {"effort": "low", "exclude": True}


async def test_a_plan_has_a_query_per_track_and_keeps_the_question_lists() -> None:
    model, chat = build(
        {
            **PLAN,
            "facets": [facet("Was ist gemessen?", "supports"), facet("Gegenbefund?", "challenges")],
        }
    )
    plan = await model.create_plan(INQUIRY, model=ALIAS)

    assert [item.relation for item in plan.facets] == [
        # The planner cannot know what a source will show.
        EvidenceRelation.CONTEXT,
        EvidenceRelation.CHALLENGES,
    ]
    assert plan.facets[0].queries == {
        Origin.CATALOG: "hybrid work attrition",
        Origin.PASSAGES: "Hybrid work lowers attrition.",
        Origin.WEB: "hybrid work trial",
    }
    assert plan.research_questions == ["Was ist gemessen?"]
    assert plan.falsification_questions == ["Gegenbefund?"]
    assert chat.requests[0]["facet_budget"] == 4


async def test_reading_quotes_the_original_sentences() -> None:
    model, chat = build(
        {
            "relation": "supports",
            "relevance": "high",
            "source_kind": "academic",
            "is_primary": True,
            "findings": [
                {
                    "first_sentence": 2,
                    "last_sentence": 2,
                    "statement": "Kündigungen sanken um 33 Prozent.",
                    "relation": "supports",
                }
            ],
        }
    )
    source = record()
    reading = await model.read_work(INQUIRY, source, ["Was ist gemessen?"], model=ALIAS)

    assert [item.quote for item in reading.findings] == ["Attrition fell by 33 percent."]
    assert reading.assessment.quote == "Attrition fell by 33 percent."
    assert reading.assessment.content_sha256 == evidence_content_sha256(source)
    assert chat.requests[0]["sentences"]["2"] == "Attrition fell by 33 percent."
    # The model needs no link, and an internal ID would invite invented ones.
    assert "example.org/study" not in json.dumps(chat.requests[0])
    assert source.id not in json.dumps(chat.requests[0])


def read(text: str, *ranges: tuple[int, int], relation: str = "supports"):
    spans = dict(enumerate(sentence_spans(text), start=1))
    draft = ReadingDraft(
        relation=relation,
        relevance="high",
        source_kind="academic",
        is_primary=True,
        findings=[
            FindingDraft(
                first_sentence=first, last_sentence=last, statement="Result", relation="supports"
            )
            for first, last in ranges
        ],
    )
    return OpenRouterResearchModel.bind_reading(record(excerpt=text), draft, spans)


@pytest.mark.parametrize("bounds", [(0, 1), (3, 2), (4, 5), (1, 4), (-1, -1)])
def test_reading_drops_ranges_that_do_not_fit_the_source(bounds) -> None:
    assert read(TEXT, bounds).findings == []


def test_reading_accepts_up_to_three_consecutive_sentences() -> None:
    (item,) = read(TEXT, (2, 4)).findings
    assert item.quote == TEXT[TEXT.index("Attrition") :]


def test_reading_never_quotes_across_omitted_text() -> None:
    text = f"The first part ends here.\n\n{GAP}\n\nThe second part starts here."
    count = len(sentence_spans(text))
    reading = read(text, (1, count))
    assert reading.findings == []
    assert reading.assessment.quote is None


def test_reading_bounds_quote_length_and_number_of_findings() -> None:
    assert read(f"{'word ' * 500}end.", (1, 1)).findings == []
    assert len(read(TEXT, *[(1, 1)] * 8).findings) == MAX_FINDINGS


def test_an_irrelevant_source_has_low_relevance() -> None:
    assert read(TEXT, relation="irrelevant").assessment.relevance is Confidence.LOW


async def test_gap_review_sees_labels_and_returns_facets() -> None:
    model, chat = build({"gaps": [facet("Was fehlt?", "challenges")]})
    plan = ResearchPlan(inquiry_id=INQUIRY.id, objective="Wirkung")
    gaps = await model.find_gaps(
        INQUIRY, plan, [record()], [finding("private-id", statement="Attrition fell.")], max_gaps=2, model=ALIAS
    )

    assert [(gap.question, gap.relation) for gap in gaps] == [
        ("Was fehlt?", EvidenceRelation.CHALLENGES)
    ]
    assert chat.requests[0]["gap_budget"] == 2
    assert chat.requests[0]["sources"][0]["findings"][0]["id"] == "F1"
    assert "private-id" not in json.dumps(chat.requests[0])


async def test_a_report_about_a_study_is_marked_for_critic_and_editor() -> None:
    model, chat = build({"gaps": []}, {"claims": []})
    plan = ResearchPlan(inquiry_id=INQUIRY.id, objective="Wirkung")
    sources = [record(), record(id="ev-2", title="Campus news", secondary=True)]
    await model.find_gaps(INQUIRY, plan, sources, [], max_gaps=2, model=ALIAS)
    await model.compose_claims(INQUIRY, plan, sources, [], max_claims=2, model=ALIAS)
    for request in chat.requests:
        assert [item.get("secondary") for item in request["sources"]] == [None, True]


def compose(known: list[Finding], **draft) -> list[Claim]:
    item = ClaimDraft(
        **{"statement": "Attrition fell.", "findings": ["F1"], "confidence": "high", **draft}
    )
    return OpenRouterResearchModel.bind_claims(known, CompositionDraft(claims=[item]))


def test_claims_cite_only_known_findings_with_their_quotes() -> None:
    findings = [finding("a"), finding("b", "ev-2"), finding("c", "ev-3")]
    (claim,) = compose(
        findings, findings=["F1", "F9", "F2"], counter_findings=["F3", "F3", "F2", "F8"]
    )
    assert claim.evidence_ids == ["ev-1", "ev-2"]
    assert claim.quotes == {"ev-1": "Quote a", "ev-2": "Quote b"}
    assert [
        (item.summary, item.evidence_ids, item.quotes) for item in claim.counter_evidence
    ] == [("Statement c", ["ev-3"], {"ev-3": "Quote c"})]


def test_one_passage_per_source_has_to_establish_a_claim() -> None:
    (claim,) = compose([finding("a"), finding("b")], findings=["F1", "F2"])
    assert claim.quotes == {"ev-1": "Quote a"}


def test_a_claim_without_a_known_finding_is_dropped() -> None:
    assert compose([finding("a")], findings=["F2", "ev-1"]) == []


async def test_repair_changes_only_the_wording_of_known_claims() -> None:
    claims = [
        Claim(id=name, statement=f"Too broad {name}", evidence_ids=["ev-1"], quotes={"ev-1": TEXT})
        for name in ("a", "b", "c")
    ]
    rows = [
        ClaimEvidenceVerification(
            claim_id="a",
            evidence_id="ev-1",
            verdict=ClaimVerificationVerdict.INSUFFICIENT,
            confidence=Confidence.LOW,
            limitations=["The passage names one company."],
            claim_sha256="0" * 64,
            evidence_sha256="0" * 64,
            verifier_version="test",
        )
    ]
    model, chat = build(
        {
            "claims": [
                {"claim": "C1", "statement": "Attrition fell in one company."},
                {"claim": "C1", "statement": "A second wording."},
                {"claim": "C2", "statement": " "},
                {"claim": "C9", "statement": "An unknown claim."},
            ]
        }
    )
    repaired = await model.repair_claims(INQUIRY, claims, rows, model=ALIAS)

    assert [(claim.id, claim.statement) for claim in repaired] == [
        ("a", "Attrition fell in one company.")
    ]
    assert repaired[0].quotes == claims[0].quotes
    sent = chat.requests[0]["claims"]
    assert sent[0]["passage"] == TEXT
    assert sent[0]["review"][0]["limitations"] == ["The passage names one company."]


def summarize(*sentences: tuple[str, list[str]]) -> str:
    labels = {
        "C1": Claim(
            statement="Attrition fell by 33 percent.",
            uncertainty_notes=["Only 1 company took part."],
            counter_evidence=[CounterEvidence(summary="Another study found 5,5 percent.")],
        ),
        "C2": Claim(statement="Grades did not differ over 24 months."),
    }
    draft = ReportDraft(
        title="Report",
        summary=[{"text": text, "claims": claims} for text, claims in sentences],
    )
    return OpenRouterResearchModel.bind_report(INQUIRY, labels, draft).summary


def test_summary_keeps_only_sentences_that_confirmed_claims_carry() -> None:
    assert (
        summarize(
            ("Attrition fell by 33 percent, elsewhere by 5.5 percent.", ["C1"]),
            ("Attrition fell by 35 percent.", ["C1"]),
            ("Grades did not differ over 24 months.", ["C1"]),
            ("Everyone benefits.", []),
            ("Everyone benefits.", ["C7"]),
            ("Grades stayed the same for 24 months.", ["C2", "C7"]),
        )
        == "Attrition fell by 33 percent, elsewhere by 5.5 percent. "
        "Grades stayed the same for 24 months."
    )


def test_summary_falls_back_to_the_confirmed_claims() -> None:
    assert summarize(("Attrition fell by 99 percent.", ["C1"])) == (
        "Attrition fell by 33 percent.\n\nGrades did not differ over 24 months."
    )


async def test_report_writer_never_sees_quotes_or_sources() -> None:
    model, chat = build({"title": "Bericht", "summary": [], "open_questions": []})
    claims = [
        Claim(statement="Confirmed.", evidence_ids=["ev-1"], quotes={"ev-1": "private passage"})
    ]
    report = await model.write_report(
        INQUIRY, claims, [Claim(statement="Unconfirmed.")], ["Was fehlt?"], model=ALIAS
    )
    assert report.summary == "Confirmed."
    assert chat.requests[0]["unconfirmed_claims"] == ["Unconfirmed."]
    assert "private passage" not in json.dumps(chat.requests[0])


def test_every_prompt_version_is_recorded_for_a_run() -> None:
    model, _ = build()
    assert {
        (item.kind.value, item.name, item.version) for item in model.observability_artifacts(ALIAS)
    } == {
        ("model", ALIAS, "deepseek/deepseek-v4.1-flash-1214"),
        ("prompt", "planning", "planning-v6"),
        ("prompt", "evidence-reading", "evidence-reading-v1"),
        ("prompt", "gap-review", "gap-review-v2"),
        ("prompt", "claim-composition", "claim-composition-v2"),
        ("prompt", "claim-repair", "claim-repair-v1"),
        ("prompt", "report-writing", "report-writing-v1"),
    }
