from abundance_research.application.errors import ResearchFailure
from abundance_research.application.policy import ResearchCapabilityPolicy
from abundance_research.domain import (
    EvidenceRecord,
    EvidenceRelation,
    ResearchMode,
    ResearchPlan,
)


def test_policy_bounds_and_deduplicates_research_units() -> None:
    plan = ResearchPlan(
        inquiry_id="inq-1",
        objective="Assess a claim",
        research_questions=["What supports it?", " What supports it? ", "What is the baseline?"],
        falsification_questions=["What would disprove it?", "Which data conflicts?"],
    )

    units = ResearchCapabilityPolicy(ResearchMode.QUICK).authorize_plan(plan)

    assert len(units) == 3
    assert units[0].question == "What supports it?"
    assert units[-1].relation is EvidenceRelation.CHALLENGES


def test_policy_rejects_plan_without_executable_questions() -> None:
    plan = ResearchPlan(inquiry_id="inq-1", objective="Empty")

    try:
        ResearchCapabilityPolicy(ResearchMode.BALANCED).authorize_plan(plan)
    except ResearchFailure as exc:
        assert exc.code.value == "invalid_input"
    else:
        raise AssertionError("Expected an invalid plan to be rejected")


def test_policy_normalizes_and_deduplicates_evidence_urls() -> None:
    records = [
        EvidenceRecord(
            id="ev-1",
            title="Primary record",
            url="HTTPS://Example.COM/report?utm_source=test&id=7#section",
            excerpt="Result",
        ),
        EvidenceRecord(
            id="ev-2",
            title="Repeated record",
            url="https://example.com/report?id=7",
            excerpt="Same underlying source",
        ),
        EvidenceRecord(
            id="ev-3",
            title="Unsafe record",
            url="javascript:alert(1)",
            excerpt="Unsafe URL",
        ),
    ]

    admitted = ResearchCapabilityPolicy(ResearchMode.BALANCED).admit_evidence(records)

    assert [record.id for record in admitted] == ["ev-1"]
    assert admitted[0].url == "https://example.com/report?id=7"


def test_policy_rejects_credentialed_and_invalid_port_urls() -> None:
    normalize = ResearchCapabilityPolicy.normalize_source_url

    assert normalize("https://user:secret@example.org/report") is None
    assert normalize("https://example.org:invalid/report") is None


def test_every_mode_reserves_space_for_a_distinct_counter_search() -> None:
    plan = ResearchPlan(
        inquiry_id="inq-1",
        objective="Check effects",
        research_questions=[f"Question {i}" for i in range(12)],
        falsification_questions=[" ", "question 0", "What evidence contradicts the effect?"],
    )
    for mode in ResearchMode:
        policy = ResearchCapabilityPolicy(mode)
        units = policy.authorize_plan(plan)
        assert len(units) == policy.limits.max_units
        assert units[-1].relation is EvidenceRelation.CHALLENGES
        assert units[-1].question == plan.falsification_questions[-1]
        assert units[0].question == "Question 0"


def test_thorough_budget_preserves_search_rank_and_counter_search_after_deduplication() -> None:
    policy = ResearchCapabilityPolicy(ResearchMode.THOROUGH)
    records = [
        EvidenceRecord(
            id=f"hit-{unit}-{rank}",
            research_unit_id=f"unit-{unit}",
            title=f"Result {rank}",
            url=f"https://example.org/{unit}/{rank}",
            excerpt=f"Result for {unit} at rank {rank}",
            relation=EvidenceRelation.CHALLENGES if unit == 9 else EvidenceRelation.CONTEXT,
        )
        for unit in range(10)
        for rank in range(8)
    ]
    admitted = policy.admit_evidence(records)
    assert [record.id for record in admitted] == [
        f"hit-{unit}-{rank}" for rank in range(6) for unit in range(10)
    ]
    assert sum(record.relation is EvidenceRelation.CHALLENGES for record in admitted) == 6

    # A shorter unit leaves room for the next available hits from other units.
    for record in records[2:8]:
        record.url = records[0].url
    admitted = policy.admit_evidence(records)
    assert len(admitted) == 60
    assert [record.id for record in admitted[-4:]] == [f"hit-{unit}-6" for unit in range(1, 5)]
    assert admitted == policy.admit_evidence(records)


def test_admission_rejects_ambiguous_ids_and_default_port_duplicates() -> None:
    original = EvidenceRecord(id="a", title="A", url="https://example.org/a", excerpt="First")
    records = [
        original,
        original.model_copy(update={"url": "https://example.org/other"}),
        original.model_copy(update={"id": "b", "url": "https://example.org:443/a"}),
        original.model_copy(update={"id": " ", "url": "https://example.org/other"}),
    ]
    assert ResearchCapabilityPolicy(ResearchMode.QUICK).admit_evidence(records) == [original]
    normalize = ResearchCapabilityPolicy.normalize_source_url
    assert normalize("https://@example.org/path") is None
    assert normalize("https://example.org/path\n[2] https://other.example") is None
    assert normalize("https://[::1]:8080/path") == "https://[::1]:8080/path"


def test_multiple_sources_share_a_unit_budget_after_deduplication() -> None:
    policy = ResearchCapabilityPolicy(ResearchMode.QUICK)
    records = [
        EvidenceRecord(
            id=f"hit-{i}",
            research_unit_id=unit,
            title="Record",
            url=f"https://example.org/{path}",
            excerpt="Observed result",
        )
        for i, (unit, path) in enumerate(
            [("a", "1"), ("a", "1"), ("a", "2"), ("a", "3"), ("a", "4"), ("b", "4")]
        )
    ]

    assert [item.id for item in policy.admit_evidence(records)] == [
        "hit-0", "hit-2", "hit-3", "hit-5"
    ]
