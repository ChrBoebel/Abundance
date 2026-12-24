"""Offline tests of the model roles: requests, label binding and usage."""

import json

import pytest
from langchain_core.messages import AIMessage

from abundance_research.adapters.models import (
    COMPOSITION_SYSTEM_PROMPT,
    MAX_FINDINGS,
    REPAIR_SYSTEM_PROMPT,
    ClaimDraft,
    ComparisonDraft,
    CompositionDraft,
    FindingDraft,
    OpenRouterResearchModel,
    ReadingDraft,
    ReportDraft,
)
from abundance_research.adapters.openrouter_client import ModelCatalog, OpenRouterClient
from abundance_research.application.claim_verification import sentence_spans
from abundance_research.application.contracts import Screening, WorkCandidate
from abundance_research.application.errors import FailureCode, ResearchFailure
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
    FindingKind,
    Inquiry,
    Origin,
    ResearchFacet,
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
    if ModelCatalog.resolve(alias).startswith("deepseek/deepseek-v4"):
        # Hidden reasoning has used up the whole limit of a plan before.
        assert captured["reasoning"] == {"effort": "none"}
    elif alias in {"deepseek-v4-flash", "gemini", "deepseek"}:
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
            "reports_others": False,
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
        reports_others=False,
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
    model, chat = build(
        {"gaps": [{**facet("Was fehlt?", "challenges"), "missing": "outcome_without_result"}]}
    )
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


def differs(label: str, **answers) -> dict:
    return {
        "finding": label,
        "claim": "C1",
        "same_outcome": True,
        "tests_intervention": True,
        "result": "differs",
        "comparable": False,
        **answers,
    }


def compose(known: list[Finding], comparisons=(), **draft) -> list[Claim]:
    item = ClaimDraft(
        **{"statement": "Attrition fell.", "findings": ["F1"], "confidence": "high", **draft}
    )
    return OpenRouterResearchModel.bind_claims(known, CompositionDraft(claims=[item], comparisons=list(comparisons)))


def test_claims_cite_only_known_findings_with_their_quotes() -> None:
    findings = [finding("a"), finding("b", "ev-2"), finding("c", "ev-3"), finding("d", "ev-4")]
    (claim,) = compose(
        findings, findings=["F1", "F9", "F2"],
        comparisons=[
            differs("F3", comparable=True),
            differs("F3"),
            differs("F2"),
            differs("F4", same_outcome=False),
            differs("F4", tests_intervention=False),
            differs("F4", result="agrees"),
            {"finding": "F4", "claim": "C1"},
        ],
    )
    assert claim.evidence_ids == ["ev-1", "ev-2"]
    assert claim.quotes == {"ev-1": "Quote a", "ev-2": "Quote b"}
    assert [
        (item.summary, item.evidence_ids, item.quotes) for item in claim.counter_evidence
    ] == [("Statement c", ["ev-3"], {"ev-3": "Quote c"})]
    (narrowed,) = compose(findings, comparisons=[differs("F3")])
    # An effect on a claim that does not exist is not moved to another one.
    (alone,) = compose(findings, comparisons=[differs("F3", claim="C2")])
    assert alone.counter_evidence == []
    assert [item.counter_evidence[0].narrows for item in (claim, narrowed)] == [False, True]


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


def summarize(*sentences: tuple[str, list[str]], inquiry: Inquiry = INQUIRY) -> str:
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
    return OpenRouterResearchModel.bind_report(inquiry, labels, draft).summary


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


def test_the_summary_explains_an_equivalence_test_without_touching_the_claim() -> None:
    claim = Claim(
        statement="Null-Äquivalenztests zeigten, dass Licht die Ernte nicht beeinflusste.",
        quotes={"e": "Null equivalence tests showed that light did not affect yield."},
    )
    inquiry = INQUIRY.model_copy(update={"language": "de"})
    stated = "Das Licht hatte bei der Ernte keinen Einfluss auf die Menge."
    for sentences in ([{"text": stated, "claims": ["C1"]}], []):
        draft = ReportDraft(title="Bericht", summary=sentences)
        report = OpenRouterResearchModel.bind_report(inquiry, {"C1": claim}, draft)
        opening = stated if sentences else claim.statement
        assert report.summary.startswith(f"{opening} Zur Einordnung: Ein Äquivalenztest ")
        assert report.summary.count("genau null") == 1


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
        ("prompt", "planning", "planning-v9"),
        ("prompt", "title-screening", "title-screening-v2"),
        ("prompt", "evidence-reading", "evidence-reading-v7"),
        ("prompt", "gap-review", "gap-review-v5"),
        ("prompt", "claim-composition", "claim-composition-v10"),
        ("prompt", "claim-repair", "claim-repair-v7"),
        ("prompt", "report-writing", "report-writing-v2"),
    }


async def test_screening_sees_titles_only_and_returns_known_works() -> None:
    model, chat = build({"studies": ["W2", "W9", "W2"], "reports": ["W1", "W2"]})
    candidates = [
        WorkCandidate("private-1", "Campus news on hybrid work", "news.example.org"),
        WorkCandidate("private-2", "A trial of hybrid work", year=2024),
        WorkCandidate("private-3", "School travel in Norway"),
    ]
    facets = [ResearchFacet(question="Was ist gemessen?", queries={})]
    screening = await model.screen_works(INQUIRY, facets, candidates, model=ALIAS)

    assert screening == Screening(studies=("private-2",), reports=("private-1",))
    assert chat.requests[0]["titles"]["W2"] == {"title": "A trial of hybrid work", "year": 2024}
    assert "private-" not in json.dumps(chat.requests[0])


def test_a_rate_without_its_unit_is_kept_for_a_remark_but_not_as_wording() -> None:
    bare = "Attrition rates were 7.20 and 4.80."
    spans = dict(enumerate(sentence_spans(TEXT), start=1))
    draft = ReadingDraft(
        relation="supports",
        relevance="high",
        source_kind="academic",
        is_primary=False,
        reports_others=True,
        findings=[
            {"first_sentence": 2, "last_sentence": 2, "statement": text, "relation": "supports"}
            for text in (bare, "Attrition rates were 7.20 and 4.80 percent.")
        ],
    )
    reading = OpenRouterResearchModel.bind_reading(record(), draft, spans)
    # Dropping it here once hid the main result of a study from the editor.
    assert [item.statement for item in reading.findings] == [
        item.statement for item in draft.findings
    ]
    assert reading.secondary is True

    (claim,) = compose([finding("a")], statement=bare)
    assert claim.statement == "Statement a"


DIFFERENCE = "Attrition was 2.4% lower with hybrid work (means 7.20 vs. 4.80)."


@pytest.mark.parametrize(
    ("alias", "reading", "review"),
    [
        (ALIAS, (2000, {"effort": "none"}), (1800, {"effort": "none"})),
        ("gpt-6.1-terra", (4000, {"effort": "low", "exclude": True}), (3000, {"effort": "low", "exclude": True})),
    ],
)
async def test_closed_answers_need_no_hidden_reasoning(alias, reading, review) -> None:
    closed = alias == ALIAS
    requests = []

    class Recorder(Chat):
        def with_structured_output(self, schema, **options):
            requests.append(options["reasoning"])
            return self

    chat = Recorder(
        {
            "findings": [], "relation": "context", "relevance": "low", "source_kind": "other",
            "is_primary": False, "reports_others": False, "limitations": [],
        },
        {"gaps": []},
        {"claims": [], "comparisons": []},
    )  # fmt: skip
    limits = []

    def factory(model, tokens):
        limits.append(tokens)
        return chat

    model = OpenRouterResearchModel(OpenRouterClient("test-key", chat_model_factory=factory))
    await model.read_work(INQUIRY, record(), ["Was?"], model=alias)
    plan = ResearchPlan(inquiry_id=INQUIRY.id, objective="Wirkung")
    await model.find_gaps(INQUIRY, plan, [record(read=False)], [], max_gaps=2, model=alias)
    await model.compose_claims(INQUIRY, plan, [record()], [finding("a")], max_claims=2, model=alias)
    *checked, (limit, reasoning) = zip(limits, requests, strict=True)
    assert checked == [reading, review]
    assert (limit == 5000 and reasoning == {"effort": "none"}) if closed else limit > 5000
    # The critic must not take a failed reading for a source without results.
    assert chat.requests[1]["sources"][0]["unread"] is True


async def test_a_truncated_reading_fails_after_one_request() -> None:
    class Truncated(Chat):
        async def ainvoke(self, messages):
            self.requests.append({})
            raw = AIMessage(content="", response_metadata={"finish_reason": "length"})
            return {"raw": raw, "parsed": {"findings": []}}

    chat = Truncated()
    client = OpenRouterClient("test-key", chat_model_factory=lambda model, tokens: chat)
    with pytest.raises(ResearchFailure) as caught:
        await OpenRouterResearchModel(client).read_work(INQUIRY, record(), ["Was?"], model=ALIAS)
    assert caught.value.code is FailureCode.MODEL_OUTPUT_INVALID
    assert len(chat.requests) == 1


async def test_a_wrong_unit_is_named_to_the_editor_and_never_replaced_by_a_new_number() -> None:
    known = finding("a", statement=DIFFERENCE, quote=DIFFERENCE)
    good = "Attrition was 4.8 percent with hybrid work and 7.2 percent without."
    model, chat = build(
        {"claims": []},
        {"claims": [{"claim": "C1", "statement": "It fell by 33 percent."}]},
        {"claims": [{"claim": "C1", "statement": good}]},
    )
    plan = ResearchPlan(inquiry_id=INQUIRY.id, objective="Wirkung")
    await model.compose_claims(INQUIRY, plan, [record()], [known], max_claims=2, model=ALIAS)
    assert "as their difference" in chat.requests[0]["sources"][0]["findings"][0]["unit_check"]

    claim = Claim(id="x", statement=DIFFERENCE, evidence_ids=["ev-1"], quotes={"ev-1": DIFFERENCE})
    checks = {"x": "private remark"}
    assert await model.repair_claims(INQUIRY, [claim], [], model=ALIAS, remarks=checks) == []
    [fixed] = await model.repair_claims(INQUIRY, [claim], [], model=ALIAS, remarks=checks)
    assert fixed.statement == good
    assert chat.requests[1]["claims"][0]["remark"] == "private remark"


async def test_labels_of_the_reader_reach_the_editor_and_losses_are_counted() -> None:
    def item(first: int, last: int, statement: str, **labels) -> dict:
        return {
            "first_sentence": first, "last_sentence": last, "statement": statement,
            "relation": "context", "question": "Q2", "kind": "result", "own_work": True,
            "subgroup": False, **labels,
        }  # fmt: skip

    model, chat = build(
        {
            "findings": [
                item(2, 2, "Attrition fell by 33 percent."),
                item(3, 3, "Grades did not differ among engineers.", subgroup=True),
                item(4, 4, "Another study found less.", own_work=False),
                item(1, 1, "The source gives no rates.", kind="not_reported"),
                item(9, 9, "Out of range."),
            ],
            "relation": "supports", "relevance": "high", "source_kind": "academic",
            "is_primary": True, "reports_others": False, "limitations": [],
        },
        {"claims": [], "comparisons": []},
    )  # fmt: skip
    source = record(read=True, secondary=False)
    facets = [ResearchFacet(question=text, queries={}) for text in ("Wer?", "Wie viel?")]
    reading = await model.read_work(INQUIRY, source, [f.question for f in facets], model=ALIAS)
    assert chat.requests[0]["questions"] == {"Q1": "Wer?", "Q2": "Wie viel?"}
    assert reading.dropped == {"not_reported": 1, "invalid_range": 1}
    assert {found.question for found in reading.findings} == {"Wie viel?"}

    other = finding("b", "ev-2", statement="Output fell.")
    plan = ResearchPlan(inquiry_id=INQUIRY.id, objective="Wirkung", facets=facets)
    sources = [source, record(id="ev-2")]
    await model.compose_claims(
        INQUIRY, plan, sources, [*reading.findings, other], max_claims=3, model=ALIAS
    )
    sent = chat.requests[1]
    whole, part, cited = sent["sources"][0]["findings"]
    assert (whole["question"], whole["kind"], whole.get("subgroup")) == ("Q2", "result", None)
    assert part["subgroup"] is True and cited["second_hand"] is True
    # Only what a study found itself can speak for or against another one.
    assert sent["compare"] == ["F1", "F2", "F4"]


async def test_the_critic_learns_which_questions_lack_an_original_result() -> None:
    model, chat = build({"gaps": []})
    facets = [ResearchFacet(question=text, queries={}) for text in ("Wer?", "Wie viel?")]
    plan = ResearchPlan(inquiry_id=INQUIRY.id, objective="Wirkung", facets=facets)
    part = finding("a").model_copy(update={"question": "Wer?", "subgroup": True})
    whole = finding("b").model_copy(update={"question": "Wie viel?", "kind": FindingKind.RESULT})
    await model.find_gaps(INQUIRY, plan, [record()], [part, whole], max_gaps=2, model=ALIAS)
    assert chat.requests[0]["questions_without_own_result"] == ["Wer?"]


async def test_a_finding_claims_no_extent_that_the_source_leaves_open() -> None:
    model, _ = build(
        {
            "findings": [
                {
                    "first_sentence": 2, "last_sentence": 2, "relation": "context",
                    "statement": "Vollständiges Homeoffice senkte die Kündigungen um 33 Prozent.",
                }
            ],
            "relation": "supports", "relevance": "high", "source_kind": "academic",
            "is_primary": True, "reports_others": False, "limitations": [],
        }
    )  # fmt: skip
    reading = await model.read_work(INQUIRY, record(), ["Was?"], model=ALIAS)
    assert reading.findings[0].statement == "Homeoffice senkte die Kündigungen um 33 Prozent."
    assert reading.weakened == 1


def test_a_range_that_is_too_long_is_cut_to_its_figures() -> None:
    text = " ".join(f"Sentence {name} says little." for name in "abcde") + " It fell to 5 percent."
    spans = dict(enumerate(sentence_spans(text), start=1))

    def bind(statement: str):
        draft = ReadingDraft(
            relation="supports", relevance="high", source_kind="academic", is_primary=True,
            reports_others=False,
            findings=[
                {
                    "first_sentence": 1, "last_sentence": 6, "statement": statement,
                    "relation": "supports",
                }
            ],
        )  # fmt: skip
        return OpenRouterResearchModel.bind_reading(record(excerpt=text), draft, spans)

    assert [item.quote for item in bind("Er sank auf 5 Prozent.").findings] == ["It fell to 5 percent."]
    for statement in ("Er sank.", "Er sank auf 6 Prozent."):
        assert bind(statement).dropped == {"invalid_range": 1}


async def test_a_second_reading_is_asked_for_the_open_points_only() -> None:
    def item(**fields) -> dict:
        return {
            "first_sentence": 2,
            "last_sentence": 2,
            "statement": "Attrition fell by 33 percent.",
            "relation": "supports",
            "question": "Q1",
            "kind": "result",
            "own_work": True,
            "subgroup": False,
        } | fields

    answer = {
        "relation": "supports",
        "relevance": "high",
        "source_kind": "academic",
        "is_primary": True,
        "reports_others": False,
        "findings": [item(open_point="P2"), item(open_point="about P1"), item()],
    }
    model, chat = build(answer, answer | {"findings": [item()]})
    again = await model.read_work(
        INQUIRY, record(), ["What fell?"], model=ALIAS, open_points=["First", "Second"]
    )
    await model.read_work(INQUIRY, record(), ["What fell?"], model=ALIAS)
    # A label that does not fit exactly refers to nothing.
    assert [finding.settles for finding in again.findings] == [2, 0, 0]
    assert chat.requests[0]["open_points"] == {"P1": "First", "P2": "Second"}
    assert "open_points" not in chat.requests[1]


def test_a_forecast_never_objects_to_a_measurement() -> None:
    known = [finding("a"), finding("b", "ev-2"), finding("c", "ev-3")]
    known[1] = known[1].model_copy(update={"kind": FindingKind.EXPECTATION})
    known[2] = known[2].model_copy(update={"kind": FindingKind.RESULT})
    against = [ComparisonDraft(**differs(label)) for label in ("F2", "F3")]
    [claim] = compose(known, against)
    assert [ref for item in claim.counter_evidence for ref in item.evidence_ids] == ["ev-3"]


def test_labels_of_the_prompt_never_reach_the_reader_of_a_report() -> None:
    known = [finding("a")]
    assert compose(known, statement="C2: Attrition fell.")[0].statement == "Attrition fell."
    # A label inside the sentence cannot be cut out, so the finding speaks for itself.
    assert compose(known, statement="As F1 shows, attrition fell.")[0].statement == "Statement a"
    assert summarize(("Die Kündigungen sanken um 33 Prozent (C1).", ["C1"])) == (
        "Die Kündigungen sanken um 33 Prozent."
    )


def test_a_summary_sentence_in_the_wrong_language_is_dropped() -> None:
    german = "Die Kündigungen sanken mit der hybriden Arbeit um 33 Prozent."
    english = "Attrition fell by 33 percent with the hybrid schedule of the company."
    asked = INQUIRY.model_copy(update={"language": "de"})
    assert summarize((english, ["C1"]), (german, ["C1"]), inquiry=asked) == german


async def test_every_step_is_told_the_language_by_name() -> None:
    for code, name in (("de", "German"), ("en-GB", "English"), (None, "the language of the inquiry")):
        model, chat = build({"gaps": []})
        plan = ResearchPlan(inquiry_id=INQUIRY.id, objective="Wirkung")
        inquiry = INQUIRY.model_copy(update={"language": code})
        await model.find_gaps(inquiry, plan, [record()], [], max_gaps=1, model=ALIAS)
        assert chat.requests[0]["language"] == name


def test_metadata_never_displaces_a_result_of_the_same_source() -> None:
    def item(kind: str, sentence: int) -> dict:
        return {
            "first_sentence": sentence, "last_sentence": sentence, "relation": "context",
            "statement": f"Statement {sentence}", "kind": kind, "own_work": True,
        }  # fmt: skip

    count = MAX_FINDINGS + 1
    text = " ".join(f"Sentence {n} describes the crews." for n in range(1, count + 1))
    kinds = ["identity", *["design"] * (count - 2), "result"]
    draft = ReadingDraft.model_validate(
        {
            "findings": [item(kind, n) for n, kind in enumerate(kinds, 1)],
            "relation": "context", "relevance": "high", "source_kind": "academic",
            "is_primary": True, "reports_others": False, "limitations": [],
        }
    )  # fmt: skip
    source, spans = record(excerpt=text), dict(enumerate(sentence_spans(text), start=1))
    found = OpenRouterResearchModel.bind_reading(source, draft, spans).findings
    assert len(found) == MAX_FINDINGS and found[-1].kind is FindingKind.RESULT


def test_details_beside_a_result_are_never_published() -> None:
    [claim] = compose([finding("a")], statement="Attrition fell.", aside="t(1610) = 2.02, one firm")
    assert claim.statement == "Attrition fell."
    assert "1610" not in claim.model_dump_json()
    # The model writes in the order of the fields, so the details leave first.
    assert next(iter(ClaimDraft.model_fields)) == "aside"


def test_limits_of_a_result_have_a_published_place() -> None:
    unpublished, _, published = COMPOSITION_SYSTEM_PROMPT.partition("Fill in aside first.")[
        2
    ].partition("Nothing that limits the result belongs in aside.")
    assert "interval" not in unpublished
    for limit in ("condition", "subgroup", "not significant", "interval", "imprecise", "preliminary"):
        assert limit in published.partition("Put a second outcome")[0]
    assert "Never remove a limit that the passage states" in REPAIR_SYSTEM_PROMPT

    note = "The 95% interval of the change from 21 to 89 percent is wide."
    [claim] = compose([finding("a")], aside="t(1610) = 2.02", uncertainty_notes=[note])
    assert claim.uncertainty_notes == [note]
