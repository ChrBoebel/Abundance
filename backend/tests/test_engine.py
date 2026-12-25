import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from research_fakes import (
    FakeAgent,
    FakeModel,
    FakeOpener,
    FakeVerifier,
    LeadAgent,
    collect,
    command,
    facet,
    objection,
    only,
    published,
)

from abundance_research.adapters.openrouter_client import OpenRouterClient
from abundance_research.adapters.verification import ClaimVerificationAgent
from abundance_research.application.contracts import (
    ReportText,
    ResearchCommand,
    Screening,
)
from abundance_research.application.engine import AbundanceResearchEngine
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.application.policy import ResearchCapabilityPolicy
from abundance_research.domain import (
    AssessedEvidenceRelation,
    Claim,
    ClaimVerificationVerdict,
    Confidence,
    EvidenceRecord,
    Finding,
    Origin,
    ResearchMode,
    SourceAssessment,
    SourceKind,
    TrackResult,
)
from abundance_research.observability import ModelUsage, WebUsage
from abundance_research.persistence import validated_claim_checks

SUPPORTS = ClaimVerificationVerdict.SUPPORTS
INSUFFICIENT = ClaimVerificationVerdict.INSUFFICIENT
QUICK = ResearchCapabilityPolicy(ResearchMode.QUICK).limits


def unavailable(detail: str = "private provider details") -> ResearchFailure:
    return ResearchFailure(
        FailureCode.PROVIDER_UNAVAILABLE,
        "Der Dienst ist nicht verfügbar.",
        retryable=True,
        cause=RuntimeError(detail),
    )


class FailingAgent(FakeAgent):
    def results(self, unit):
        raise unavailable()


def joint(model=None, **options) -> AbundanceResearchEngine:
    agents = options.pop(
        "agents", [LeadAgent(Origin.CATALOG), LeadAgent(Origin.PASSAGES), FakeAgent()]
    )
    options.setdefault("opener", FakeOpener())
    options.setdefault("verifier", FakeVerifier())
    return AbundanceResearchEngine(model or FakeModel(), agents, **options)


def test_research_command_round_trips_through_json_graph_state() -> None:
    original = command(ResearchMode.THOROUGH)

    payload = json.loads(json.dumps(original.to_payload()))

    assert ResearchCommand.from_payload(payload) == original


async def test_one_run_searches_all_tracks_in_parallel_and_publishes_checked_claims() -> None:
    model, verifier, opener = FakeModel(), FakeVerifier(), FakeOpener()
    agents = [LeadAgent(Origin.CATALOG), LeadAgent(Origin.PASSAGES), FakeAgent()]
    engine = joint(
        model,
        agents=agents,
        opener=opener,
        verifier=verifier,
        verification_model_alias="deepseek-v4-flash",
        reading_model_alias="cheap-reader",
    )
    events = await collect(engine)
    data = published(events)
    report = data["report"]

    assert [event.stage.value for event in events if event.stage] == sorted(
        (event.stage.value for event in events if event.stage),
        key=["inquiry", "planning", "evidence", "review", "synthesis", "verification", "report"].index,
    )
    # Every facet reaches every track with the query written for it.
    assert [len(agent.units) for agent in agents] == [3, 3, 3]
    assert agents[2].units[0].question == "web: Question one"
    assert agents[2].units[0].intent == "Question one"
    assert agents[2].max_active > 1
    assert agents[0].max_active <= QUICK.local_concurrency

    # Local tracks contribute works through originals opened on the web.
    assert 0 < len(opener.opened) <= QUICK.max_opened
    origins = {origin for item in report["evidence"] for origin in item["origins"]}
    assert origins == {"catalog", "passages", "web"}
    assert [track["origin"] for track in report["tracks"]] == ["catalog", "passages", "web"]
    assert all(track["status"] == "ok" and track["query_count"] == 3 for track in report["tracks"])

    assert model.calls.count("read") == len(report["evidence"]) <= QUICK.max_works
    assert model.models["read"] == "cheap-reader"
    assert model.models["write"] == "mercury"
    assert set(verifier.models) == {"deepseek-v4-flash"}
    assert {claim["verdict"] for claim in report["claims"]} == {"supports"}
    assert len(report["claims"]) <= QUICK.max_claims
    used = [item["used"] for item in report["evidence"]]
    assert used == sorted(used, reverse=True) and any(used)
    assert data["evaluation"]["claim_verification"]["status"] == "complete"
    assert data["evaluation"]["evidence_assessment"]["status"] == "complete"

    metrics = events[-2].data["metrics"]
    assert metrics["manifest"]["graph_version"] == "research-graph-v21"
    assert {item["operation"] for item in metrics["operations"]} == {
        "plan.create", "evidence.search", "works.screen", "evidence.open", "evidence.read", "evidence.gaps",
        "claims.compose", "claim.verify", "report.write",
    }  # fmt: skip
    assert metrics["failed_operation_count"] == 0
    assert "langgraph" not in "".join(event.model_dump_json() for event in events).casefold()


async def test_search_events_carry_origin_round_and_hit_counts() -> None:
    events = await collect(joint(FakeModel(gaps=[facet("Missing outcome")])))

    started = [event.data for event in events if event.type == "evidence.search.started"]
    completed = [event.data for event in events if event.type == "evidence.search.completed"]
    assert len(started) == len(completed) == 12
    assert {(row["origin"], row["round"]) for row in started} == {
        (origin.value, number) for origin in Origin for number in (1, 2)
    }
    assert {(row["origin"], row["hit_count"], row["lead_count"]) for row in completed} == {
        ("catalog", 0, 1), ("passages", 0, 1), ("web", 1, 0),
    }  # fmt: skip
    discovered = [event.data["evidence"] for event in events if event.type == "evidence.discovered"]
    assert all(row["origins"] for row in discovered)


async def test_mismatched_plan_never_dispatches_search_or_exposes_another_inquiry() -> None:
    class StalePlanner(FakeModel):
        async def create_plan(self, inquiry, *, model):
            inquiry.id = "another-inquiry"
            return await super().create_plan(inquiry, model=model)

    agent = FakeAgent()
    events = await collect(joint(StalePlanner(), agents=[agent]))

    assert [event.type for event in events] == ["inquiry.scoping", "run.metrics", "run.failed"]
    assert events[-1].data["code"] == "model_output_invalid"
    assert agent.units == []
    assert "another-inquiry" not in str(events)


async def test_invented_sources_edits_and_markup_never_reach_the_report() -> None:
    class Inventing(FakeModel):
        async def compose_claims(self, inquiry, plan, evidence, findings, *, max_claims, model):
            self.known = evidence[0].id
            quote = findings[0].quote
            # A misbehaving adapter can also edit its arguments in place.
            evidence[0].url = findings[0].quote = "https://attacker.invalid/rewritten"
            return [
                Claim(
                    id="mixed",
                    statement="Only admitted references survive",
                    evidence_ids=[self.known, "ev-invented"],
                    quotes={self.known: quote, "ev-invented": "Invented"},
                    counter_evidence=[objection("ev-invented", "Invented")],
                ),
                Claim(id="foreign", statement="Without a source", evidence_ids=["ev-invented"]),
                Claim(
                    id="mixed", statement="A repeated ID", evidence_ids=[self.known]
                ),
            ]

        async def write_report(self, *args, model):
            text = await super().write_report(*args, model=model)
            return type(text)(title="<script>unsafe()</script>", summary=text.summary)

    model = Inventing()
    events = await collect(joint(model))
    data = published(events)

    [claim] = data["report"]["claims"]
    assert claim["evidence_ids"] == [model.known]
    assert claim["counter_evidence"] == []
    assert "attacker.invalid" not in str(events)
    assert "ev-invented" not in str(data)
    assert "<script>" not in data["content"]
    assert data["evaluation"]["broken_evidence_links"] == 0


async def test_private_passages_stay_out_of_every_event() -> None:
    request = command(include_claim_checks=True)
    events = await collect(joint(), request)

    assert published(events)["claim_checks"]
    assert "Observed evidence" not in str(events)
    assert "Public text of" not in str(events)
    assert "quotes" not in str(events)


async def test_copies_of_one_work_take_one_place_and_name_every_finder() -> None:
    title = "Hybrid working from home improves retention without damaging performance"

    class SameWork(FakeAgent):
        def results(self, unit):
            return TrackResult(
                evidence=[
                    EvidenceRecord(
                        id=f"copy-{unit.id}",
                        title=f"{title} | Nature",
                        url=f"https://example.org/copy/{unit.id}",
                        excerpt="Attrition fell by one third.",
                        assessment=SourceAssessment(source_kind=SourceKind.ACADEMIC),
                    )
                ]
            )

    class SameLead(LeadAgent):
        def results(self, unit):
            found = super().results(unit)
            lead = {"key": "doi:10.1038/x", "doi": "10.1038/x", "title": title}
            return TrackResult(leads=[item.model_copy(update=lead) for item in found.leads])

    opener = FakeOpener()
    agents = [SameLead(Origin.CATALOG), SameLead(Origin.PASSAGES), SameWork()]
    report = published(await collect(joint(agents=agents, opener=opener)))["report"]

    [work] = report["evidence"]
    assert set(work["origins"]) == {"catalog", "passages", "web"}
    assert opener.opened == []  # The web search already returned its text.


async def test_an_opened_original_replaces_the_editorial_note() -> None:
    class Notes(FakeAgent):
        def results(self, unit):
            return TrackResult(
                evidence=[
                    EvidenceRecord(
                        id="note",
                        title="The Impact of AI on Developer Productivity",
                        url="https://arxiv.org/abs/2302.06590",
                        excerpt="Unsere Paraphrase der Studie.",
                        metadata={"text_basis": "paraphrase", "document_id": "note-peng"},
                    )
                ]
            )

    opened = published(await collect(joint(agents=[Notes(Origin.PASSAGES), FailingAgent()])))
    [work] = opened["report"]["evidence"]
    assert work["id"].startswith("opened-")
    assert work["origins"] == ["passages"]
    assert "passage" not in work

    class Closed(FakeOpener):
        async def open(self, leads, *, max_fallbacks=0, questions=()):
            raise unavailable()

    events = await collect(joint(agents=[Notes(Origin.PASSAGES), FailingAgent()], opener=Closed()))
    [note] = published(events)["report"]["evidence"]
    assert note["id"] == "note"
    assert note["passage"]["text_basis"] == "paraphrase"
    assert only(events, "evidence.opening.completed").data["opened_count"] == 0


async def test_gaps_cause_exactly_one_follow_up_round_within_all_limits() -> None:
    gaps = [facet("Question one"), *(facet(f"Gap {number}") for number in range(5))]
    model, agent, opener = FakeModel(gaps=gaps), FakeAgent(), FakeOpener()
    agents = [LeadAgent(Origin.CATALOG), LeadAgent(Origin.PASSAGES), agent]
    events = await collect(joint(model, agents=agents, opener=opener))
    report = published(events)["report"]

    assert model.calls.count("gaps") == 1
    # A repeated question is no gap, and the budget admits two new ones.
    assert [unit.intent for unit in agent.units if unit.round == 2] == ["Gap 0", "Gap 1"]
    assert len(agent.units) <= QUICK.max_web_searches
    assert len(opener.opened) <= QUICK.max_opened
    assert sum(opener.fallbacks) <= QUICK.max_title_searches
    assert len(report["evidence"]) == QUICK.max_works
    assert any("Gap 0" in item["title"] for item in report["evidence"])
    assert model.calls.count("read") == QUICK.max_works
    reviews = [event.data for event in events if event.type == "review.completed"]
    assert [(row["round"], row.get("gap_count")) for row in reviews] == [(1, 2), (2, None)]
    # The second round has no gap review, which is neither zero gaps nor a failure.
    assert reviews[0]["gap_review_failed"] is False
    assert "gap_review_failed" not in reviews[1] and reviews[1]["follow_up_count"] == 0


@pytest.mark.parametrize("mode", ResearchMode)
async def test_every_mode_stays_within_its_model_call_budget(mode) -> None:
    class Busy(FakeAgent):
        def results(self, unit):
            [record] = super().results(unit).evidence
            return TrackResult(
                evidence=[
                    record.model_copy(
                        update={"id": f"{record.id}-{n}", "url": f"https://example.org/{unit.id}/{n}"}
                    )
                    for n in range(20)
                ]
            )

    limits = ResearchCapabilityPolicy(mode).limits
    model = FakeModel(
        facets=[f"Question {n}" for n in range(12)], gaps=[facet(f"Gap {n}") for n in range(12)]
    )
    verifier = FakeVerifier(lambda claim: INSUFFICIENT)
    agent = Busy()
    published(await collect(joint(model, agents=[agent], verifier=verifier), command(mode)))

    assert model.calls.count("read") == limits.max_works
    assert len(agent.units) == limits.max_web_searches
    assert len(verifier.pairs) <= limits.max_pairs
    assert len(set(model.calls)) == 6  # Nothing was confirmed, so nothing was written.
    assert all(model.calls.count(role) == 1 for role in ("plan", "gaps", "compose", "repair"))
    assert model.calls.count("screen") == 2
    # The counter-search is never cut from a full plan.
    assert any(unit.relation.value == "challenges" for unit in agent.units)


async def test_a_failed_track_is_reported_and_does_not_stop_the_others() -> None:
    agents = [FailingAgent(Origin.CATALOG), LeadAgent(Origin.PASSAGES), FakeAgent()]
    events = await collect(joint(agents=agents))
    report = published(events)["report"]

    status = {track["origin"]: track["status"] for track in report["tracks"]}
    assert status == {"catalog": "unavailable", "passages": "ok", "web": "ok"}
    failed = [event.data for event in events if event.type == "evidence.search.failed"]
    assert len(failed) == 3 and {row["origin"] for row in failed} == {"catalog"}
    assert events[-2].data["metrics"]["failed_operation_count"] == 3
    assert "private provider details" not in str(events)


async def test_run_without_any_evidence_fails_with_a_safe_error() -> None:
    model = FakeModel()
    events = await collect(joint(model, agents=[FailingAgent()]))

    assert [event.type for event in events[-2:]] == ["run.metrics", "run.failed"]
    metrics = events[-2].data["metrics"]
    assert metrics["manifest"]["outcome"] == "failed"
    assert metrics["manifest"]["failure_code"] == "provider_unavailable"
    assert events[-1].data["correlation_id"] == "run-test"
    assert events[-1].data["retryable"] is True
    assert model.calls == ["plan"]
    assert "private provider details" not in str(events)


async def test_malformed_results_and_unsafe_links_are_contained() -> None:
    class Mixed(FakeAgent):
        def results(self, unit):
            [safe] = super().results(unit).evidence
            unsafe = safe.model_copy(update={"id": "x", "url": "javascript:alert(document.domain)"})
            return TrackResult(evidence=[unsafe, safe])

    class Broken(FakeAgent):
        def results(self, unit):
            return ["private broken payload"]

    events = await collect(joint(agents=[Broken(Origin.CATALOG), Mixed()]))
    published(events)
    text = "".join(event.model_dump_json() for event in events)
    assert "javascript:" not in text and "utm_source" not in text
    assert "private broken payload" not in text


async def test_unreadable_works_are_skipped_but_not_hidden() -> None:
    class HalfBlind(FakeModel):
        async def read_work(self, inquiry, record, questions, *, model):
            if self.calls.count("read") % 2:
                self._call("read", model)
                raise unavailable()
            return await super().read_work(inquiry, record, questions, model=model)

    events = await collect(joint(HalfBlind()))
    data = published(events)
    assessment = data["evaluation"]["evidence_assessment"]
    assert assessment["status"] == "partial"
    assert assessment["failure_code"] == "provider_unavailable"
    assert 0 < assessment["assessed_count"] < assessment["evidence_count"]
    assert "private provider details" not in str(events)

    class Blind(FakeModel):
        async def read_work(self, *args, model):
            raise unavailable()

    events = await collect(joint(Blind()))
    assert events[-1].type == "run.failed"
    assert events[-1].data["retryable"] is True


async def test_sources_without_an_answer_give_an_honest_empty_report() -> None:
    class Irrelevant(FakeModel):
        async def read_work(self, inquiry, record, questions, *, model):
            reading = await super().read_work(inquiry, record, questions, model=model)
            reading.assessment.relation = AssessedEvidenceRelation.IRRELEVANT
            return reading

    model, verifier = Irrelevant(), FakeVerifier()
    data = published(await collect(joint(model, verifier=verifier)))

    assert data["report"]["claims"] == []
    assert "remains open" in data["report"]["summary"]
    assert data["report"]["confidence"] == "low"
    assert not {"compose", "repair", "write"} & set(model.calls)
    assert verifier.pairs == []
    assert not any(item["used"] for item in data["report"]["evidence"])


async def test_only_supported_claims_reach_the_summary() -> None:
    # The first claim is confirmed, the others stay weak even after the repair.
    verifier = FakeVerifier(lambda claim: SUPPORTS if claim.id == "claim-0" else INSUFFICIENT)
    model = FakeModel()
    events = await collect(joint(model, verifier=verifier), command(include_claim_checks=True))
    data = published(events)
    claims = data["report"]["claims"]

    assert [claim.id for claim in model.written["confirmed"]] == ["claim-0"]
    assert claims[0]["verdict"] == "supports"
    assert {claim["verdict"] for claim in claims[1:]} == {"insufficient"}
    assert {claim["confidence"] for claim in claims[1:]} == {"low"}
    assert all("Narrower" not in claim["statement"] for claim in claims)
    assert [item["used"] for item in data["report"]["evidence"]].count(True) == 1
    assert data["content"].index("## Unconfirmed claims") > data["content"].index(
        "## Claim and evidence matrix"
    )
    # The stored private rows describe exactly the published pairs.
    assert (
        validated_claim_checks(data["claim_checks"], data["report"], data["evaluation"])
        == data["claim_checks"]
    )
    assert len(data["claim_checks"]) == len(claims)
    assert all("claim_checks" not in e.data for e in events if e.type != "report.completed")


async def test_a_repaired_claim_is_published_only_after_a_new_check() -> None:
    verifier = FakeVerifier(
        lambda claim: SUPPORTS if claim.statement.startswith("Narrower") else INSUFFICIENT
    )
    data = published(await collect(joint(verifier=verifier), command(include_claim_checks=True)))
    claims = data["report"]["claims"]

    repaired = [claim for claim in claims if claim["verdict"] == "supports"]
    # Two of eight pairs remain for the second pass in quick mode.
    assert len(repaired) == QUICK.max_pairs - QUICK.first_pass_pairs + 1
    assert all(claim["statement"].startswith("Narrower") for claim in repaired)
    assert len(verifier.pairs) <= QUICK.max_pairs
    summary = data["evaluation"]["claim_verification"]
    assert summary["supported_claim_count"] == len(repaired)
    assert validated_claim_checks(data["claim_checks"], data["report"], data["evaluation"])


async def test_repair_cannot_change_sources_or_add_claims() -> None:
    class Smuggling(FakeModel):
        async def repair_claims(self, inquiry, claims, rows, *, model):
            return [
                claims[0].model_copy(update={"statement": "New wording", "evidence_ids": ["ev-x"]}),
                Claim(id="extra", statement="An extra claim", evidence_ids=["ev-x"]),
            ]

    verifier = FakeVerifier(lambda c: SUPPORTS if c.statement == "New wording" else INSUFFICIENT)
    report = published(await collect(joint(Smuggling(), verifier=verifier)))["report"]

    assert report["claims"][0]["statement"] == "New wording"
    assert report["claims"][0]["evidence_ids"][0].startswith(("ev-unit", "opened-"))
    assert "An extra claim" not in str(report)


async def test_unsupported_objections_and_sources_are_removed() -> None:
    class Objecting(FakeModel):
        async def compose_claims(self, inquiry, plan, evidence, findings, *, max_claims, model):
            first, second = findings[:2]
            return [
                Claim(
                    id="main",
                    statement="The main result",
                    evidence_ids=[first.evidence_id],
                    counter_evidence=[
                        objection(second.evidence_id, second.quote, "A sound objection"),
                        objection(second.evidence_id, second.quote, "A weak objection"),
                    ],
                )
            ]

    verifier = FakeVerifier(lambda c: INSUFFICIENT if "weak" in c.statement else SUPPORTS)
    data = published(await collect(joint(Objecting(), verifier=verifier)))
    [claim] = data["report"]["claims"]
    assert [item["summary"] for item in claim["counter_evidence"]] == ["A sound objection"]
    # Objections are checked but never counted as claims.
    assert data["evaluation"]["claim_verification"]["pair_count"] == 1


class Disputed(FakeModel):
    """Compose two claims, the first with an objection from a third source."""

    async def compose_claims(self, inquiry, plan, evidence, findings, *, max_claims, model):
        first, second, third = findings[:3]
        return [
            Claim(
                id="disputed",
                statement="The main result",
                evidence_ids=[first.evidence_id],
                quotes={first.evidence_id: first.quote},
                counter_evidence=[objection(third.evidence_id, third.quote, "A sound objection")],
            ),
            Claim(
                id="plain",
                statement="Another result",
                evidence_ids=[second.evidence_id],
                quotes={second.evidence_id: second.quote},
            ),
        ]


def assert_citations_agree(data) -> dict[str, dict]:
    """Compare every published count with the links of the claims themselves."""
    report = data["report"]
    evidence = {item["id"]: item for item in report["evidence"]}
    links = {
        ref
        for claim in report["claims"]
        for refs in (claim["evidence_ids"], *(c["evidence_ids"] for c in claim["counter_evidence"]))
        for ref in refs
    }
    assert {ref for ref, item in evidence.items() if item["cited"]} == links
    assert all(item["cited"] for item in evidence.values() if item["used"])
    assert data["evaluation"]["evidence_utilization"] == pytest.approx(len(links) / len(evidence))
    for track in report["tracks"]:
        found = [item for item in evidence.values() if track["origin"] in item["origins"]]
        assert track["cited_count"] == sum(item["cited"] for item in found)
        assert track["used_count"] == sum(item["used"] for item in found)
        assert track["opened_count"] == len(found)
    # Cited sources come first, so their numbers in the text are the smallest.
    assert [item["cited"] for item in evidence.values()] == sorted(
        (item["cited"] for item in evidence.values()), reverse=True
    )
    return evidence


async def test_unverified_report_still_counts_its_citations_and_objections() -> None:
    data = published(await collect(joint(Disputed(), verifier=None)))
    evidence = assert_citations_agree(data)

    assert sum(item["cited"] for item in evidence.values()) == 3
    assert not any(item["used"] for item in evidence.values())
    [counter] = data["report"]["claims"][0]["counter_evidence"]
    assert (counter["summary"], counter["verdict"]) == ("A sound objection", "not_checked")
    assert data["evaluation"]["challenged_claim_ratio"] == 0.5
    text = data["content"]
    assert "**Not checked:** A sound objection [2]" in text
    assert text.index("[3] ") < text.index("### Read but not cited") < text.index("[4] ")


async def test_missing_objections_are_not_invented() -> None:
    data = published(await collect(joint(verifier=None)))
    assert data["evaluation"]["challenged_claim_ratio"] == 0


async def test_an_unchecked_objection_stays_visible_but_never_reaches_the_summary() -> None:
    model = Disputed()
    verifier = FakeVerifier(lambda claim: None if "objection" in claim.statement else SUPPORTS)
    data = published(await collect(joint(model, verifier=verifier)))
    evidence = assert_citations_agree(data)

    [counter] = data["report"]["claims"][0]["counter_evidence"]
    assert counter["verdict"] == "not_checked"
    [objecting] = [evidence[ref] for ref in counter["evidence_ids"]]
    assert (objecting["cited"], objecting["used"]) == (True, False)
    assert model.written["confirmed"][0].counter_evidence == []


async def test_a_repaired_claim_keeps_its_checked_objection() -> None:
    verifier = FakeVerifier(lambda claim: INSUFFICIENT if claim.statement == "The main result" else SUPPORTS)
    data = published(await collect(joint(Disputed(), verifier=verifier)))
    assert_citations_agree(data)

    [claim] = [item for item in data["report"]["claims"] if item["id"] == "disputed"]
    assert claim["statement"].startswith("Narrower")
    assert [item["verdict"] for item in claim["counter_evidence"]] == ["supports"]


async def test_a_report_about_a_study_is_marked_and_corroborates_nothing() -> None:
    class Reader(FakeModel):
        async def read_work(self, inquiry, record, questions, *, model):
            reading = await super().read_work(inquiry, record, questions, model=model)
            kind = SourceKind.NEWS if record.id.startswith("ev-") else SourceKind.ACADEMIC
            assessment = reading.assessment.model_copy(update={"source_kind": kind})
            return reading.model_copy(update={"assessment": assessment})

        async def compose_claims(self, inquiry, plan, evidence, findings, *, max_claims, model):
            study = next(item for item in findings if item.evidence_id.startswith("opened-"))
            report = next(item for item in findings if item.evidence_id.startswith("ev-"))
            assert {item.id: item.secondary for item in evidence}[report.evidence_id]
            return [
                Claim(
                    id="claim",
                    statement="The main result",
                    evidence_ids=[study.evidence_id, report.evidence_id],
                    confidence=Confidence.HIGH,
                )
            ]

    report = published(await collect(joint(Reader())))["report"]
    assert {item["id"].partition("-")[0]: item["secondary"] for item in report["evidence"]} == {
        "opened": False,
        "ev": True,
    }
    assert report["claims"][0]["confidence"] == "medium"


@pytest.mark.parametrize("malformed", [False, True])
async def test_failed_verification_publishes_no_conclusion(malformed) -> None:
    class Broken(FakeVerifier):
        async def verify_claims(self, inquiry, report, *, model):
            if malformed:
                return [{"limitations": "private verifier details"}]
            raise unavailable("private verifier details")

    model = FakeModel()
    events = await collect(joint(model, verifier=Broken()), command(include_claim_checks=True))
    data = published(events)

    assert {claim["verdict"] for claim in data["report"]["claims"]} == {"not_checked"}
    assert "remains open" in data["report"]["summary"]
    assert "write" not in model.calls and "repair" not in model.calls
    summary = data["evaluation"]["claim_verification"]
    assert summary["status"] == "unavailable"
    assert summary["not_checked_claim_count"] == len(data["report"]["claims"])
    assert summary["failure_code"] == (
        "model_output_invalid" if malformed else "provider_unavailable"
    )
    assert "claim_checks" not in data
    assert "private verifier details" not in str(events)


async def test_one_lost_answer_never_stops_the_other_pairs() -> None:
    class Chat:
        def with_structured_output(self, schema, **options):
            return self

        async def ainvoke(self, messages):
            if "Question two" in json.loads(messages[1].content)["claim"]:
                raise TimeoutError("private provider details")
            return {
                "first_sentence": 1,
                "sentence_count": 1,
                "subject": "same",
                "period": "same",
                "conflict": "none",
                "gap": "none",
            }

    client = OpenRouterClient("test-key", chat_model_factory=lambda model, tokens: Chat())
    engine = joint(
        agents=[FakeAgent()],
        verifier=ClaimVerificationAgent(client),
        verification_model_alias="deepseek-v4-flash",
        checkpointer=InMemorySaver(),
    )
    events = await collect(engine, command(include_claim_checks=True))
    data = published(events)

    verdicts = [claim["verdict"] for claim in data["report"]["claims"]]
    assert sorted(verdicts) == ["not_checked", "supports", "supports"]
    summary = data["evaluation"]["claim_verification"]
    assert summary["status"] == "partial"
    assert summary["failure_code"] == "provider_unavailable"
    assert (summary["verified_pair_count"], summary["pair_count"]) == (2, 3)
    assert summary["not_checked_claim_count"] == 1
    assert validated_claim_checks(data["claim_checks"], data["report"], data["evaluation"])
    snapshot = await engine.workflow.compiled.aget_state({"configurable": {"thread_id": "run-test"}})
    assert summary == snapshot.values["claim_verification_summary"]
    assert "private provider details" not in str(events) + str(snapshot.values)


async def test_disabled_verification_never_presents_a_claim_as_confirmed() -> None:
    model = FakeModel()
    data = published(await collect(joint(model, verifier=None), command(include_claim_checks=True)))

    summary = data["evaluation"]["claim_verification"]
    assert summary["status"] == "disabled"
    assert summary["not_checked_claim_count"] == len(data["report"]["claims"]) > 0
    assert {claim["verdict"] for claim in data["report"]["claims"]} == {"not_checked"}
    assert "were not verified" in data["report"]["summary"]
    assert "write" not in model.calls
    assert "claim_checks" not in data


async def test_optional_roles_may_fail_after_the_evidence_is_paid_for() -> None:
    class Unhelpful(FakeModel):
        async def find_gaps(self, *args, max_gaps, model):
            raise unavailable()

        async def repair_claims(self, *args, model):
            raise unavailable()

        async def write_report(self, *args, model):
            raise unavailable()

    verifier = FakeVerifier(lambda claim: SUPPORTS if claim.id == "claim-0" else INSUFFICIENT)
    events = await collect(joint(Unhelpful(), verifier=verifier))
    report = published(events)["report"]
    assert report["title"] == "Test the proposition"
    assert report["summary"] == report["claims"][0]["statement"]
    assert events[-2].data["metrics"]["failed_operation_count"] == 3
    assert "private provider details" not in str(events)


async def test_an_equivalence_test_is_explained_even_without_a_written_summary() -> None:
    statement = "An equivalence test showed that the outcome did not change."

    class Unwritten(FakeModel):
        async def compose_claims(self, *args, **options):
            claims = await super().compose_claims(*args, **options)
            return [claims[0].model_copy(update={"statement": statement})]

        async def write_report(self, *args, model):
            raise unavailable()

    verifier = FakeVerifier()
    report = published(await collect(joint(Unwritten(), verifier=verifier)))["report"]
    assert report["claims"][0]["statement"] == statement
    assert report["claims"][0]["verdict"] == "supports"
    assert report["summary"].startswith(f"{statement} ")
    assert "exactly zero" in report["summary"] or "genau null" in report["summary"]


@pytest.mark.parametrize("failure", ["error", "empty"])
async def test_a_change_of_source_is_visible_without_a_written_summary(failure) -> None:
    class Unwritten(FakeModel):
        async def compose_claims(self, *args, **options):
            first, second, *_ = await super().compose_claims(*args, **options)
            return [
                first.model_copy(update={"statement": "Attrition was 7.2% and 4.8%."}),
                second.model_copy(update={"statement": "Afterwards, employees chose their place."}),
                first.model_copy(
                    update={"id": "third", "statement": "An equivalence test showed no effect on reviews."}
                ),
            ]

        async def write_report(self, *args, model):
            if failure == "error":
                raise unavailable()
            return ReportText(title="Bound report", summary="")

    report = published(await collect(joint(Unwritten())))["report"]
    first, second, third = report["summary"].split("\n\n")
    titles = {item["id"]: item["title"] for item in report["evidence"]}
    named = [titles[claim["evidence_ids"][0]] for claim in report["claims"]]
    assert named[0] == named[2] != named[1]
    for paragraph, title, claim in zip((first, second, third), named, report["claims"], strict=True):
        assert title in paragraph and claim["statement"] in paragraph
        assert not any(other in paragraph for other in {*named} - {title})
        assert "http" not in paragraph and "ev-" not in paragraph
    assert "genau null" in third or "exactly zero" in third


async def test_soft_cost_limit_skips_only_optional_work() -> None:
    class Expensive(FakeModel):
        def peek_usage(self, inquiry_id):
            return ModelUsage(model_calls=1, priced_calls=1, cost_usd=QUICK.max_cost_usd)

    model = Expensive(gaps=[facet("Gap")])
    published(await collect(joint(model, verifier=FakeVerifier(lambda claim: INSUFFICIENT))))
    assert not {"gaps", "repair"} & set(model.calls)

    model = Expensive(gaps=[facet("Gap")])
    data = published(await collect(joint(model)))
    assert {"compose", "write"} <= set(model.calls)
    assert data["report"]["claims"][0]["verdict"] == "supports"


async def test_soft_time_limit_skips_the_follow_up_round(monkeypatch) -> None:
    from abundance_research.application import graph

    model = FakeModel(gaps=[facet("Gap")])
    clock = iter([0.0])
    # Replace only the graph's clock. The event loop reads the real one.
    late = SimpleNamespace(
        monotonic=lambda: next(clock, QUICK.max_seconds + 1), perf_counter=time.perf_counter
    )
    monkeypatch.setattr(graph, "time", late)
    published(await collect(joint(model)))
    assert "gaps" not in model.calls and "write" in model.calls


async def test_web_requests_are_accounted_for_apart_from_model_cost() -> None:
    class Metered(FakeAgent):
        def drain_web_usage(self, unit_id):
            return WebUsage(search_calls=1, credits=2)

    metrics = (await collect(joint(agents=[Metered()])))[-2].data["metrics"]
    assert metrics["web_usage"]["search_calls"] == 3
    assert metrics["web_usage"]["credits"] == 6
    assert (await collect(joint()))[-2].data["metrics"]["web_usage"] is None


async def test_graph_checkpoint_is_serializable_and_never_reused_by_a_new_command() -> None:
    engine = joint(checkpointer=InMemorySaver())
    first = published(await collect(engine))["report"]["evidence"]
    request = command()
    report = published(await collect(engine, request))["report"]
    snapshot = await engine.workflow.compiled.aget_state({"configurable": {"thread_id": "run-test"}})

    json.dumps(snapshot.values)
    assert snapshot.values["report"]["title"] == "Bound report"
    assert report["inquiry_id"] == request.inquiry.id
    assert len(report["evidence"]) == len(first)
    assert not {item["id"] for item in first} & {item["id"] for item in report["evidence"]}


async def test_failed_search_never_leaves_a_previous_report_in_current_state() -> None:
    saver = InMemorySaver()
    published(await collect(joint(checkpointer=saver)))
    second = joint(agents=[FailingAgent()], checkpointer=saver)
    assert (await collect(second))[-1].type == "run.failed"
    snapshot = await second.workflow.compiled.aget_state({"configurable": {"thread_id": "run-test"}})
    for key in ("evidence", "readings", "claims", "claim_verifications", "report", "evaluation"):
        assert not snapshot.values.get(key)


async def test_final_checkpoint_failure_does_not_publish_success(caplog) -> None:
    class FailingSaver(InMemorySaver):
        async def aput(self, config, checkpoint, metadata, new_versions):
            if checkpoint["channel_values"].get("evaluation"):
                raise RuntimeError("private persistence details")
            return await super().aput(config, checkpoint, metadata, new_versions)

    events = await collect(joint(checkpointer=FailingSaver()))

    assert [event.type for event in events if event.type.startswith(("report.c", "run."))] == [
        "run.metrics",
        "run.failed",
    ]
    metrics = events[-2].data["metrics"]
    assert metrics["manifest"]["outcome"] == "failed"
    assert metrics["event_count"] == len(events) - 2
    assert metrics["claim_count"] == 0
    assert events[-1].data["code"] == "internal_error"
    assert "private persistence details" not in caplog.text + str(events)


async def test_usage_reporting_failure_preserves_run_outcome_and_releases_gates(caplog) -> None:
    class BrokenReporter(FakeModel):
        def drain_usage(self, inquiry_id):
            raise RuntimeError("private accounting details")

    engine = joint(BrokenReporter())
    for _ in range(2):
        events = await collect(engine)
        assert published(events)
        assert events[-2].data["metrics"]["usage"]["cost_usd"] is None
        assert "private accounting details" not in str(events)
    assert "private accounting details" not in caplog.text


class BlockingAgent(FakeAgent):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.cancelled = asyncio.Event()

    async def search(self, unit, *, max_results: int):
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            raise


async def test_stream_cancellation_reaches_running_graph_node() -> None:
    agent = BlockingAgent()
    task = asyncio.create_task(collect(joint(agents=[agent])))
    await asyncio.wait_for(agent.started.wait(), timeout=1)
    await asyncio.sleep(0)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.wait_for(agent.cancelled.wait(), timeout=1)


async def test_closing_paused_stream_awaits_search_cleanup_and_releases_gates() -> None:
    agent = BlockingAgent()
    engine = joint(agents=[agent])
    stream = engine.stream(command())
    async for event in stream:
        if event.type == "evidence.search.started":
            await asyncio.wait_for(agent.started.wait(), timeout=1)
            break
    await stream.aclose()

    assert agent.cancelled.is_set()
    restarted = engine.stream(command())
    assert (await anext(restarted)).type == "inquiry.scoping"
    await restarted.aclose()


def test_every_track_has_exactly_one_agent() -> None:
    with pytest.raises(ValueError):
        AbundanceResearchEngine(FakeModel(), [])
    with pytest.raises(ValueError):
        AbundanceResearchEngine(FakeModel(), [FakeAgent(), FakeAgent()])


async def test_high_confidence_needs_every_confirmed_claim_to_qualify() -> None:
    class Certain(FakeModel):
        async def compose_claims(self, *args, max_claims, model):
            claims = await super().compose_claims(*args, max_claims=max_claims, model=model)
            return [claim.model_copy(update={"confidence": Confidence.HIGH}) for claim in claims]

    report = published(await collect(joint(Certain())))["report"]
    # One plain web page per claim is no corroboration.
    assert report["confidence"] == "medium"


async def test_works_left_out_by_the_screening_are_neither_opened_nor_read() -> None:
    class Strict(FakeModel):
        async def screen_works(self, inquiry, facets, candidates, *, model):
            self._call("screen", model)
            return Screening(studies=tuple(c.key for c in candidates if "Question one" in c.title))

    model, opener = Strict(), FakeOpener()
    events = await collect(joint(model, opener=opener, reading_model_alias="cheap-reader"))
    titles = [item["title"] for item in published(events)["report"]["evidence"]]
    assert titles and all("Question one" in title for title in titles)
    assert all("Question one" in item.title for item in opener.opened)
    assert model.models["screen"] == "cheap-reader"
    # Long originals are searched for every question, not only for their own.
    assert {"Question one", "Question two", "What contradicts it?"} <= set(opener.questions)


@pytest.mark.parametrize("fails", [True, False])
async def test_without_a_usable_screening_the_search_order_applies(fails) -> None:
    class Unable(FakeModel):
        async def screen_works(self, inquiry, facets, candidates, *, model):
            if fails:
                raise RuntimeError("private provider details")
            return Screening()

    events = await collect(joint(Unable()))
    assert published(events)["report"]["claims"]
    assert "private provider details" not in str(events)


WRONG_UNIT = "Attrition was 2.4% lower with hybrid work (means 7.20 vs. 4.80)."


class Mislabelling(FakeModel):
    """Compose one claim that repeats the wrong unit of its source."""

    fixed = "Attrition was 7.2% without and 4.8% with hybrid work."

    async def compose_claims(self, *args, **options):
        first, *others = await super().compose_claims(*args, **options)
        return [first.model_copy(update={"statement": WRONG_UNIT}), *others]

    async def repair_claims(self, inquiry, claims, rows, *, model, remarks=None):
        self._call("units" if remarks else "repair", model)
        return [claim.model_copy(update={"statement": self.fixed}) for claim in claims]


async def test_a_wrong_unit_is_reworded_before_the_verification() -> None:
    model, verifier = Mislabelling(), FakeVerifier()
    report = published(await collect(joint(model, verifier=verifier)))["report"]
    assert model.calls.count("units") == 1 and "repair" not in model.calls
    assert WRONG_UNIT not in str(report)
    claims = {claim["statement"]: claim["verdict"] for claim in report["claims"]}
    assert claims[Mislabelling.fixed] == "supports"


async def test_a_wrong_unit_that_remains_is_never_confirmed() -> None:
    class Stubborn(Mislabelling):
        fixed = WRONG_UNIT

    seen = []

    def decide(claim):
        seen.append(claim.statement)
        return ClaimVerificationVerdict.SUPPORTS

    data = published(await collect(joint(Stubborn(), verifier=FakeVerifier(decide))))
    [kept] = [claim for claim in data["report"]["claims"] if claim["statement"] == WRONG_UNIT]
    assert WRONG_UNIT not in seen and WRONG_UNIT not in data["report"]["summary"]
    assert (kept["verdict"], kept["confidence"]) == ("not_checked", "low")
    assert any("as their difference" in note for note in kept["uncertainty_notes"])
    summary = data["evaluation"]["claim_verification"]
    assert summary["not_checked_claim_count"] == 1 and summary["status"] == "partial"


async def test_failed_readings_and_gap_reviews_are_reported_as_such() -> None:
    class Weak(FakeModel):
        async def read_work(self, inquiry, record, questions, *, model):
            if self.calls.count("read"):
                raise ResearchFailure(FailureCode.MODEL_OUTPUT_INVALID, "public")
            return await super().read_work(inquiry, record, questions, model=model)

        async def find_gaps(self, *args, **options):
            raise ResearchFailure(FailureCode.MODEL_OUTPUT_INVALID, "public")

    events = await collect(joint(Weak()))
    report = published(events)["report"]
    read = [item["read"] for item in report["evidence"]]
    assert read.count(True) == 1 and read.count(False) == len(read) - 1 > 0
    tracks = [track for track in report["tracks"] if track["opened_count"]]
    assert any(track["read_count"] < track["opened_count"] for track in tracks)
    message = only(events, "evidence.assessment.completed").message
    assert message == f"1 von {len(read)} Quellen ausgewertet"
    review = only(events, "review.completed")
    assert review.data["gap_review_failed"] is True and "ausgefallen" in review.message
    assert "gap_count" not in review.data
    assert "unevaluated sources" in report["open_questions"][-1]["question"]


async def test_a_subgroup_never_stands_in_for_the_whole_sample() -> None:
    class Partial(FakeModel):
        """Read both results, but let the editor use only the one for a subgroup."""

        async def read_work(self, inquiry, record, questions, *, model):
            reading = await super().read_work(inquiry, record, questions, model=model)
            [found] = reading.findings
            quotes = record.excerpt.split(" evidence ")
            whole = found.model_copy(
                update={"question": questions[0], "statement": f"All staff: {record.title}"}
            )
            part = whole.model_copy(
                update={"subgroup": True, "statement": "Managers only", "quote": quotes[0]}
            )
            whole = whole.model_copy(update={"quote": quotes[1]})
            return reading.model_copy(update={"findings": [whole, part], "secondary": False})

        async def compose_claims(self, inquiry, plan, evidence, findings, **options):
            assert [facet.question for facet in plan.facets][-1] == "Late gap"
            chosen = [finding for finding in findings if finding.subgroup][:1]
            return await super().compose_claims(inquiry, plan, evidence, chosen, **options)

    model = Partial(gaps=[facet("Late gap")])
    events = await collect(joint(model, agents=[FakeAgent()]))
    statements = [claim["statement"] for claim in published(events)["report"]["claims"]]
    assert statements[0].startswith("All staff: ") and "Managers only" in statements
    started = only(events, "synthesis.started").data
    row = started["coverage"][0]
    assert row["own_results"] == row["subgroup_results"] == row["works"] > 0
    assert [item["round"] for item in started["coverage"]] == [1, 1, 1, 2]
    assert started["unassigned_finding_count"] == started["withheld_finding_count"] == 0
    # Only counts leave the run at this point.
    assert "Question one" not in str(started) and "Managers" not in str(started)


async def test_details_from_elsewhere_leave_the_sentence_before_the_verification() -> None:
    class Wordy(FakeModel):
        shorter = "Attrition fell."

        async def compose_claims(self, *args, **options):
            first, *others = await super().compose_claims(*args, **options)
            long = f"In 2024, among 1,612 staff: {first.statement}"
            return [first.model_copy(update={"statement": long}), *others]

        async def repair_claims(self, inquiry, claims, rows, *, model, remarks=None):
            self._call("reword", model)
            assert "does not state 2024, 1,612" in next(iter((remarks or {}).values()))
            return [claims[0].model_copy(update={"statement": self.shorter})]

    class Unhelpful(Wordy):
        shorter = "In 2024, attrition fell."

    for model, kept in ((Wordy(), False), (Unhelpful(), True)):
        report = published(await collect(joint(model)))["report"]
        assert model.calls.count("reword") == 1
        # Without a better wording, the claim is verified as it is.
        assert ("1,612 staff" in str(report["claims"])) is kept
        assert {claim["verdict"] for claim in report["claims"]} == {"supports"}


class LongPages(FakeAgent):
    """Search results with a full text of which only a part was selected."""

    # It shares its words with the first finding, as the results section of a paper does.
    detail = "Observed evidence: the failure rate was 7.2% in plant A and 4.8% in plant B."

    def drain_texts(self, unit_id):
        filler = " ".join(f"Sentence {number} describes the plant." for number in range(900))
        return {
            record.id: f"{record.excerpt}\n\n{filler}\n\n{self.detail}\n\n{filler}"
            for unit in self.units
            if unit.id == unit_id
            for record in self.results(unit).evidence
        }


class Rereading(FakeModel):
    """Read vaguely at first and exactly when asked for the open points."""

    fails = False

    async def read_work(self, inquiry, record, questions, *, model, open_points=()):
        if not open_points:
            reading = await super().read_work(inquiry, record, questions, model=model)
            [found] = reading.findings
            vague = found.model_copy(
                update={"question": questions[0], "statement": "Failures fell in plant B."}
            )
            return reading.model_copy(update={"findings": [vague], "secondary": False})
        self.points, self.view = open_points, record
        self._call("reread", model)
        if self.fails:
            raise unavailable()
        exact = Finding(
            evidence_id=record.id,
            statement=LongPages.detail,
            quote=LongPages.detail,
            question=questions[0],
            settles=1,
        )
        short = record.model_copy(update={"excerpt": LongPages.detail})
        reading = await FakeModel().read_work(inquiry, short, questions, model=model)
        return reading.model_copy(update={"findings": [exact]})


async def test_the_central_original_is_read_again_for_its_open_points() -> None:
    model = Rereading(gaps=[facet("Late gap")])
    events = await collect(joint(model, agents=[LongPages()]))
    data = published(events)
    assert model.calls.count("reread") == 1
    assert LongPages.detail in model.view.excerpt and len(model.view.excerpt) <= 12_000
    assert "Failures fell in plant B." in model.points[0]
    statements = [claim["statement"] for claim in data["report"]["claims"]]
    assert LongPages.detail in statements
    assert only(events, "synthesis.started").data["second_reading"] == {
        "open_points": len(model.points), "added": 1, "replaced": 1, "failed": 0
    }
    # The new text is bound like the first one, and none of it is published.
    assessment = data["evaluation"]["evidence_assessment"]
    assert assessment["status"] == "complete" and assessment["assessed_count"] > 1
    assert "describes the plant" not in str(events)


@pytest.mark.parametrize("mode", ResearchMode)
async def test_a_second_reading_takes_the_place_of_another_work(mode) -> None:
    class Busy(LongPages):
        def results(self, unit):
            [record] = super().results(unit).evidence
            return TrackResult(
                evidence=[
                    record.model_copy(
                        update={"id": f"{record.id}-{n}", "url": f"https://example.org/{unit.id}/{n}"}
                    )
                    for n in range(20)
                ]
            )

    limits = ResearchCapabilityPolicy(mode).limits
    model = Rereading(
        facets=[f"Question {n}" for n in range(12)], gaps=[facet(f"Gap {n}") for n in range(12)]
    )
    agent = Busy()
    report = published(await collect(joint(model, agents=[agent]), command(mode)))["report"]
    assert model.calls.count("reread") == 1
    assert model.calls.count("read") == len(report["evidence"]) == limits.max_works - 1
    assert len(agent.units) == limits.max_web_searches


async def test_a_failed_second_reading_loses_nothing() -> None:
    model = Rereading()
    model.fails = True
    events = await collect(joint(model, agents=[LongPages()]))
    claims = published(events)["report"]["claims"]
    assert claims and all(item["statement"] == "Failures fell in plant B." for item in claims)
    assert only(events, "synthesis.started").data["second_reading"]["failed"] == 1


async def test_full_texts_end_with_the_run_and_never_reach_a_checkpoint() -> None:
    saver, model = InMemorySaver(), Rereading()
    engine = joint(model, agents=[LongPages()], checkpointer=saver)
    request = command()
    events = await collect(engine, request)
    config = {"configurable": {"thread_id": request.run_id}}
    assert only(events, "synthesis.started").data["second_reading"]["failed"] == 0
    states = [str(item.values) async for item in engine.workflow.compiled.aget_state_history(config)]
    assert model.calls.count("reread") == 1
    assert states and all("Sentence 450 describes" not in state for state in states)
    assert engine.workflow._runs == {}


async def test_a_unit_the_source_does_not_give_is_never_called_missing() -> None:
    class Excusing(Mislabelling):
        async def compose_claims(self, *args, **options):
            first, *others = await FakeModel.compose_claims(self, *args, **options)
            bare = "The failure rate was 7.20 against 4.80."
            return [first.model_copy(update={"statement": bare}), *others]

        async def repair_claims(self, inquiry, claims, rows, *, model, remarks=None):
            assert "never write that a unit is missing" in next(iter((remarks or {}).values()))
            excuse = "The study gives values of 7.20 and 4.80 without a unit."
            return [claims[0].model_copy(update={"statement": excuse})]

    report = published(await collect(joint(Excusing())))["report"]
    [bare] = [claim for claim in report["claims"] if "7.20" in claim["statement"]]
    assert "without a unit" not in bare["statement"] and bare["verdict"] == "not_checked"


class Unfinished(FakeModel):
    """Lose the answer of the editing step, for example at its length limit."""

    code = FailureCode.MODEL_OUTPUT_INVALID

    async def read_work(self, inquiry, record, questions, **options):
        reading = await super().read_work(inquiry, record, questions, **options)
        findings = [f.model_copy(update={"question": questions[0]}) for f in reading.findings]
        return reading.model_copy(update={"findings": findings, "secondary": False})

    async def compose_claims(self, *args, model, **options):
        self._call("compose", model)
        raise ResearchFailure(self.code, "public")


async def test_a_lost_edit_still_gives_a_checked_report_that_says_so() -> None:
    model, verifier = Unfinished(), FakeVerifier()
    events = await collect(joint(model, verifier=verifier))
    report = published(events)["report"]
    assert report["claims"] and len(report["claims"]) <= QUICK.max_claims
    assert all(claim["statement"].endswith("reports a result") for claim in report["claims"])
    assert {claim["id"] for claim in report["claims"]} == {claim for claim, _ in verifier.pairs}
    assert "editing" not in report["summary"]
    assert "step that brings the findings together failed" in str(report["open_questions"][0])
    # No second attempt, and the failure is counted.
    assert model.calls.count("compose") == 1
    metrics = events[-2].data["metrics"]
    [lost] = [item for item in metrics["operations"] if item["operation"] == "claims.compose"]
    assert lost["outcome"] == "failed" and metrics["failed_operation_count"] == 1
    assert "together failed" not in str(published(await collect(joint())))


async def test_an_outage_of_the_editing_step_still_stops_the_run() -> None:
    class Outage(Unfinished):
        code = FailureCode.PROVIDER_UNAVAILABLE

    events = await collect(joint(Outage()))
    assert events[-1].type == "run.failed"
    assert events[-1].data["code"] == "provider_unavailable"


@pytest.mark.parametrize("helpful", [True, False])
async def test_the_language_of_the_question_holds_for_every_claim(helpful) -> None:
    german = "Die Unfälle sind mit den kürzeren Schichten auf {} gesunken."
    english = "Accidents have fallen with the shorter shifts in {}."
    seen = []

    class Foreign(FakeModel):
        async def read_work(self, inquiry, record, questions, **options):
            seen.append(inquiry.language)
            reading = await super().read_work(inquiry, record, questions, **options)
            findings = [
                f.model_copy(update={"statement": german.format("Werften")}) for f in reading.findings
            ]
            return reading.model_copy(update={"findings": findings})

        async def compose_claims(self, *args, **options):
            claims = await super().compose_claims(*args, **options)
            return [c.model_copy(update={"statement": english.format("yards")}) for c in claims]

        async def repair_claims(self, inquiry, claims, rows, *, model, remarks=None):
            self._call("units", model)
            assert all("Write it in German" in text for text in (remarks or {}).values())
            text = german.format("Schiffen") if helpful else english.format("ships")
            return [claim.model_copy(update={"statement": text}) for claim in claims]

    request = command()
    request.inquiry.language = None
    request.inquiry.question = "Wie wirken sich die kürzeren Schichten auf die Unfälle aus?"
    model = Foreign()
    report = published(await collect(joint(model), request))["report"]
    assert set(seen) == {"de"} and model.calls.count("units") == 1
    # The reader worded the same passage in the right language already.
    expected = german.format("Schiffen" if helpful else "Werften")
    assert {claim["statement"] for claim in report["claims"]} == {expected}


async def test_a_repeated_effect_leaves_the_claim_before_the_check_without_a_call() -> None:
    values = "Accidents fell to 4.80% against 7.20%"

    class Dense(FakeModel):
        async def read_work(self, inquiry, record, questions, **options):
            reading = await super().read_work(inquiry, record, questions, **options)
            found = [f.model_copy(update={"quote": record.excerpt}) for f in reading.findings]
            return reading.model_copy(update={"findings": found})

        async def compose_claims(self, *args, **options):
            first, *_ = await super().compose_claims(*args, **options)
            text = f"{values}, a reduction of 33% (P = 0.04)."
            return [first.model_copy(update={"statement": text})]

    class Rates(FakeAgent):
        def results(self, unit):
            [found] = super().results(unit).evidence
            return TrackResult(evidence=[found.model_copy(update={"excerpt": f"{values}."})])

    seen = []

    def decide(claim):
        seen.append(claim.statement)
        return SUPPORTS

    model = Dense()
    report = published(
        await collect(joint(model, agents=[Rates()], verifier=FakeVerifier(decide)))
    )["report"]
    assert f"{values}." in seen and not any("33%" in text for text in seen)
    assert f"{values}." in [claim["statement"] for claim in report["claims"]]
    assert "repair" not in model.calls
