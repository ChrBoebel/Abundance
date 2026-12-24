import pytest

from abundance_research.application.errors import ResearchFailure
from abundance_research.application.policy import ResearchCapabilityPolicy
from abundance_research.application.selection import WorkSelection
from abundance_research.domain import (
    Claim,
    EvidenceRecord,
    EvidenceRelation,
    Lead,
    Origin,
    ResearchFacet,
    ResearchMode,
    ResearchPlan,
    ResearchUnit,
    TrackResult,
)

CHALLENGES = EvidenceRelation.CHALLENGES


def plan(questions=(), objections=(), **options) -> ResearchPlan:
    return ResearchPlan(
        inquiry_id="inq-1",
        objective="Assess a claim",
        research_questions=list(questions),
        falsification_questions=list(objections),
        **options,
    )


def test_policy_bounds_and_deduplicates_facets() -> None:
    facets = ResearchCapabilityPolicy(ResearchMode.QUICK).authorize_facets(
        plan(
            ["What supports it?", " What supports  it? ", "What is the baseline?"],
            ["What would disprove it?", "Which data conflicts?"],
        )
    )
    assert [facet.question for facet in facets] == [
        "What supports it?",
        "What is the baseline?",
        "What would disprove it?",
    ]
    assert facets[-1].relation is CHALLENGES


def test_policy_rejects_plan_without_executable_questions() -> None:
    with pytest.raises(ResearchFailure) as caught:
        ResearchCapabilityPolicy(ResearchMode.BALANCED).authorize_facets(plan([" "]))
    assert caught.value.code.value == "invalid_input"


@pytest.mark.parametrize("mode", ResearchMode)
def test_every_mode_reserves_space_for_a_distinct_counter_search(mode) -> None:
    policy = ResearchCapabilityPolicy(mode)
    objections = [" ", "question 0", "What evidence contradicts the effect?"]
    facets = policy.authorize_facets(plan([f"Question {i}" for i in range(12)], objections))
    assert len(facets) == policy.limits.max_facets
    assert facets[0].question == "Question 0"
    assert (facets[-1].question, facets[-1].relation) == (objections[-1], CHALLENGES)


def test_each_track_gets_its_own_bounded_query_and_falls_back_to_the_facet() -> None:
    policy = ResearchCapabilityPolicy(ResearchMode.QUICK)
    facet = ResearchFacet(
        question="Wie hoch war die Kündigungsquote?",
        relation=CHALLENGES,
        queries={Origin.CATALOG: "hybrid work retention", Origin.WEB: "x " * 400, Origin.PASSAGES: " "},
    )
    units = policy.plan_units([facet], list(Origin), round=2)
    assert [unit.origin for unit in units] == list(Origin)
    assert units[0].question == "hybrid work retention"
    assert units[1].question == facet.question
    assert len(units[2].question) <= 500
    assert {unit.intent for unit in units} == {facet.question}
    assert {(unit.facet_id, unit.round, unit.relation) for unit in units} == {(facet.id, 2, CHALLENGES)}


@pytest.mark.parametrize("mode", ResearchMode)
def test_call_budget_matches_the_documented_limits(mode) -> None:
    limits = ResearchCapabilityPolicy(mode).limits
    # Plan, two screenings, gaps, compose, unit check, repair and write. Each pair may need two attempts.
    calls = 8 + limits.max_works + 2 * limits.max_pairs
    assert (calls, limits.max_web_searches) == {
        ResearchMode.QUICK: (32, 5),
        ResearchMode.BALANCED: (54, 8),
        ResearchMode.THOROUGH: (84, 12),
    }[mode]


def test_citations_beyond_the_check_budget_are_not_published() -> None:
    policy = ResearchCapabilityPolicy(ResearchMode.QUICK)
    claims = [
        Claim(id=f"c{n}", statement="A result", evidence_ids=[f"e{n}-{i}" for i in range(4)])
        for n in range(7)
    ]
    kept = policy.bound_claims(claims)
    assert len(kept) == policy.limits.max_claims
    assert [len(claim.evidence_ids) for claim in kept] == [2, 1, 1, 1, 1]
    assert kept[1].evidence_ids == ["e1-0"]


def test_source_links_are_normalized_and_unsafe_ones_rejected() -> None:
    normalize = ResearchCapabilityPolicy.normalize_source_url
    assert (
        normalize("HTTPS://Example.COM/report?utm_source=test&id=7#section")
        == "https://example.com/report?id=7"
    )
    assert normalize("https://example.org:443/a") == "https://example.org/a"
    assert normalize("https://[::1]:8080/path") == "https://[::1]:8080/path"
    for unsafe in (
        "javascript:alert(1)",
        "https://user:secret@example.org/report",
        "https://@example.org/path",
        "https://example.org:invalid/report",
        "https://example.org/path\n[2] https://other.example",
    ):
        assert normalize(unsafe) is None


def unit(name: str, origin: Origin = Origin.WEB, **options) -> ResearchUnit:
    return ResearchUnit(id=name, question="A query", purpose="test", origin=origin, facet_id=name, **options)


def page(name: str, owner: ResearchUnit, **options) -> EvidenceRecord:
    fields = {"title": f"Page {name}", "url": f"https://example.org/{name}", "excerpt": "Text"}
    return EvidenceRecord(
        **{"id": name, "origins": [owner.origin], "research_unit_id": owner.id, **fields, **options}
    )


def lead(name: str, owner: ResearchUnit) -> Lead:
    return Lead(
        key=f"doi:10.1000/{name}", title=f"Work {name}", origins=[owner.origin],
        unit_id=owner.id, question="A query",
    )  # fmt: skip


def test_reading_order_alternates_facets_and_prefers_the_follow_up_round() -> None:
    first, second, late = unit("a"), unit("b"), unit("c", round=2)
    selection = WorkSelection([first, second, late], [])
    selection.add_results(
        {
            "a": TrackResult(evidence=[page(f"a{n}", first) for n in range(3)]),
            "b": TrackResult(evidence=[page(f"b{n}", second) for n in range(3)]),
            "c": TrackResult(evidence=[page("c0", late)]),
        }
    )
    assert [item.id for item in selection.works_to_read(5)] == ["c0", "a0", "b0", "a1", "b1"]
    assert selection.works_to_read(-1) == []


def test_works_read_before_are_not_read_again_but_gain_origins() -> None:
    web, catalog = unit("w"), unit("k", Origin.CATALOG)
    known = page("seen", web, url="https://doi.org/10.1000/x", work_key="doi:10.1000/x")
    selection = WorkSelection([web, catalog], [known])
    selection.add_results(
        {
            "w": TrackResult(evidence=[page("copy", web, url="https://doi.org/10.1000/X")]),
            "k": TrackResult(leads=[lead("x", catalog)]),
        }
    )
    assert selection.works_to_read(9) == []
    assert selection.leads_to_open(set(), 9) == []
    assert selection.known_works()[0].origins == [Origin.WEB, Origin.CATALOG]


def test_leads_found_twice_come_first_and_are_opened_once() -> None:
    catalog, passages = unit("k", Origin.CATALOG), unit("p", Origin.PASSAGES)
    selection = WorkSelection([catalog, passages], [])
    selection.add_results(
        {
            "k": TrackResult(leads=[lead("one", catalog), lead("both", catalog)]),
            "p": TrackResult(leads=[lead("two", passages), lead("both", passages)]),
        }
    )
    keys = [item.key for item in selection.leads_to_open(set(), 9)]
    assert keys == ["doi:10.1000/both", "doi:10.1000/one", "doi:10.1000/two"]
    assert [item.key for item in selection.leads_to_open({keys[0]}, 1)] == [keys[1]]


def test_ambiguous_ids_and_empty_records_are_rejected() -> None:
    web = unit("w")
    selection = WorkSelection([web], [])
    selection.add_results(
        {
            "w": TrackResult(
                evidence=[
                    page("a", web),
                    page("a", web, url="https://example.org/other"),
                    page(" ", web, url="https://example.org/blank-id"),
                    page("b", web, excerpt="  "),
                    page("c", web, url="https://example.org:443/a"),
                ]
            )
        }
    )
    assert [item.id for item in selection.works_to_read(9)] == ["a"]
