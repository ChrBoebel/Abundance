"""Answers per question before and after the editor, with cases of the live runs."""

import pytest

from abundance_research.application.coverage import (
    claims_from_findings,
    complete_claims,
    describe_coverage,
    merge_readings,
    open_points,
    place_objections,
    unanswered,
    withhold_second_hand,
    work_to_reread,
)
from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.application.works import exact_titles
from abundance_research.domain import (
    AssessedEvidenceRelation,
    Claim,
    Confidence,
    CounterEvidence,
    EvidenceAssessment,
    EvidenceRecord,
    EvidenceRelation,
    Finding,
    FindingKind,
    ResearchFacet,
    SourceKind,
    WorkReading,
)

TITLE = "Shorter shifts in northern harbours reduce accidents without lowering output"
MISQUOTED = TITLE.replace("output", "productivity")
RATE, REACH, AGAINST = "How many accidents?", "How far does it transfer?", "What contradicts it?"
FACETS = [
    ResearchFacet(question=RATE, queries={}),
    ResearchFacet(question=REACH, queries={}),
    ResearchFacet(question=AGAINST, relation=EvidenceRelation.CHALLENGES, queries={}),
]


def source(name: str, title: str, secondary: bool) -> EvidenceRecord:
    return EvidenceRecord(
        id=name,
        title=title,
        url=f"https://{name}.example.org/x",
        excerpt=f"Text of {name}.",
        secondary=secondary,
        read=True,
    )


SOURCES = [source("study", TITLE, False), source("blog", "A blog", True), source("other", "Second", False)]


def finding(ref: str, statement: str, question: str = RATE, **labels) -> Finding:
    return Finding(
        evidence_id=ref, statement=statement, quote=f"Quote: {statement}", question=question, **labels
    )


def claim(found: Finding, **fields) -> Claim:
    return Claim(
        statement=found.statement,
        evidence_ids=[found.evidence_id],
        quotes={found.evidence_id: found.quote},
        **fields,
    )


WHOLE = finding("study", "Accidents fell from 8 to 5 percent.")
PART = finding("study", "Among crane crews, accidents fell from 9 to 4 percent.", subgroup=True)
LIMIT = finding("study", "The trial covered one harbour.", REACH, kind=FindingKind.LIMIT)
RETOLD = finding("blog", "Accidents fell by a third.")


def test_reports_give_way_to_an_original_that_answers_the_same_question() -> None:
    def kept(*findings: Finding) -> list[Finding]:
        return withhold_second_hand(findings, SOURCES, FACETS)

    assert kept(WHOLE, RETOLD) == [WHOLE]
    cited = finding("other", "Earlier work found the same.", own=False)
    assert kept(WHOLE, cited) == [WHOLE]
    # A subgroup is no answer, so the report stays. Without an original it does as well.
    assert kept(PART, RETOLD) == [PART, RETOLD]
    assert kept(LIMIT, RETOLD) == [LIMIT, RETOLD]
    # Reports may still point to limits and to independent counterevidence.
    limit = finding("blog", "Experts doubt it.", kind=FindingKind.LIMIT)
    against = finding("blog", "Another harbour saw no change.", AGAINST)
    first = finding("other", "No change in the south.", AGAINST)
    assert kept(WHOLE, limit, first, against) == [WHOLE, limit, first, against]


@pytest.mark.parametrize("title", [TITLE, MISQUOTED])
def test_the_identity_of_a_study_comes_from_the_study(title) -> None:
    named = finding("blog", f"The study is „{title}“.", REACH, kind=FindingKind.IDENTITY)
    assert withhold_second_hand([named], SOURCES, FACETS) == []
    assert withhold_second_hand([named], SOURCES[1:], FACETS) == [named]


def test_a_misquoted_title_is_corrected_only_if_it_means_a_study_that_was_read() -> None:
    assert exact_titles(f"See “{MISQUOTED}” (2024).", [TITLE]) == f"See “{TITLE}” (2024)."
    for text in (
        f"See “{TITLE}”.",
        "See “Longer shifts in southern harbours increase accidents and lower output”.",
        MISQUOTED,
    ):
        assert exact_titles(text, [TITLE]) == text
    yearly = "Global survey of harbour safety and accidents 2019"
    assert exact_titles(f"“{yearly}”", [yearly.replace("2019", "2020")]) == f"“{yearly}”"


def test_the_whole_sample_is_added_when_the_editor_only_took_a_subgroup() -> None:
    counter = CounterEvidence(summary="No change elsewhere", evidence_ids=["other"])
    part = claim(PART, counter_evidence=[counter])
    done = complete_claims([part], [WHOLE, PART], SOURCES, FACETS, 5)
    assert [item.statement for item in done] == [WHOLE.statement, PART.statement]
    assert done[0].quotes == {"study": WHOLE.quote}
    # The same result in other words is not repeated.
    reworded = claim(WHOLE).model_copy(update={"statement": "It fell to 5 from 8 percent."})
    assert complete_claims([reworded], [WHOLE], SOURCES, FACETS, 5) == [reworded]


def test_a_limit_is_added_only_without_any_objection() -> None:
    main = claim(WHOLE)
    assert complete_claims([main], [WHOLE, LIMIT], SOURCES, FACETS, 5)[-1].statement == LIMIT.statement
    counter = CounterEvidence(summary="No change elsewhere", evidence_ids=["other"])
    disputed = claim(WHOLE, counter_evidence=[counter])
    aside = LIMIT.model_copy(update={"question": RATE})
    assert complete_claims([disputed], [WHOLE, aside], SOURCES, FACETS, 5) == [disputed]


def test_completion_keeps_the_claim_budget_and_every_answer() -> None:
    retold = claim(RETOLD)
    done = complete_claims([retold, claim(LIMIT)], [WHOLE, LIMIT, RETOLD], SOURCES, FACETS, 2)
    assert [item.statement for item in done] == [WHOLE.statement, LIMIT.statement]
    # Nothing is given up if every claim answers something.
    reach = finding("study", "It also held in 2 other ports.", REACH)
    full = [claim(WHOLE), claim(reach)]
    assert complete_claims(full, [WHOLE, reach, LIMIT], SOURCES, FACETS, 2) == full
    # The editor may find that nothing fits the inquiry.
    assert complete_claims([], [WHOLE], SOURCES, FACETS, 2) == []


def test_coverage_shows_in_numbers_where_an_answer_is_missing() -> None:
    rows = describe_coverage([PART, RETOLD, LIMIT], SOURCES, FACETS, planned=2)
    assert rows[0] == {
        "facet": 1, "round": 1, "challenge": 0, "works": 2, "findings": 2, "own_results": 0,
        "subgroup_results": 1, "reported_results": 1, "limits": 0, "unit_issues": 0,
    }  # fmt: skip
    assert (rows[1]["limits"], rows[2]["round"], rows[2]["challenge"]) == (1, 2, 1)
    assert all(type(value) is int for row in rows for value in row.values())
    assert unanswered([PART, RETOLD, LIMIT], SOURCES, FACETS) == [RATE, REACH, AGAINST]
    assert unanswered([WHOLE], SOURCES, FACETS) == [REACH, AGAINST]


ABROAD = finding("other", "In 40 other ports, accidents rose by 9 percent.", AGAINST)


def objection(found: Finding, **fields) -> CounterEvidence:
    return CounterEvidence(
        summary=found.statement,
        evidence_ids=[found.evidence_id],
        quotes={found.evidence_id: found.quote},
        **fields,
    )


def test_two_studies_do_not_object_to_each_other_twice() -> None:
    main = claim(WHOLE, counter_evidence=[objection(ABROAD, narrows=True)])
    against = claim(ABROAD, counter_evidence=[objection(WHOLE), objection(PART)])
    first, second = place_objections([main, against], [WHOLE, PART, ABROAD], FACETS)
    assert [item.summary for item in first.counter_evidence] == [ABROAD.statement]
    # It comes from the search for counterevidence, so it is an objection already.
    assert second.counter_evidence == []
    # The same holds between two answers to the inquiry itself.
    both = [WHOLE, ABROAD.model_copy(update={"question": RATE})]
    first, second = place_objections([main, against], both, FACETS)
    assert first.counter_evidence and not second.counter_evidence


def test_one_study_objects_once_and_in_the_words_of_its_claim() -> None:
    weak = finding("other", "Accidents may differ elsewhere.", AGAINST)
    main = claim(WHOLE, counter_evidence=[objection(weak, narrows=True), objection(ABROAD)])
    reworded = claim(ABROAD).model_copy(update={"statement": "A rise of 9 percent in 40 ports."})
    first, _ = place_objections([main, reworded], [WHOLE, weak, ABROAD], FACETS)
    [kept] = first.counter_evidence
    assert (kept.summary, kept.narrows) == (reworded.statement, False)


def test_a_question_on_transfer_is_answered_by_the_limits_of_the_main_study() -> None:
    foreign = finding("other", "The ports abroad were small.", REACH, kind=FindingKind.LIMIT)
    main = claim(WHOLE, counter_evidence=[objection(ABROAD)])
    done = complete_claims([main, claim(ABROAD)], [WHOLE, ABROAD, foreign, LIMIT], SOURCES, FACETS, 2)
    # The objection keeps its place at the main claim, so its own claim can go.
    assert [item.statement for item in done] == [WHOLE.statement, LIMIT.statement]


VAGUE = finding("study", "The drop was significant among night crews (P < 0.05).", subgroup=True)
QUERIES = {FACETS[0].id: ["harbour accidents trial"]}


def reading(*findings: Finding) -> WorkReading:
    return WorkReading(
        assessment=EvidenceAssessment(
            evidence_id="study",
            relation=AssessedEvidenceRelation.CONTEXT,
            relevance=Confidence.HIGH,
            source_kind=SourceKind.ACADEMIC,
            is_primary=True,
            content_sha256="0" * 64,
            assessor_version="test",
        ),
        findings=list(findings),
    )


def test_open_points_name_only_what_the_original_left_open() -> None:
    def notes(*findings: Finding) -> list[str]:
        return [p.note for p in open_points(SOURCES[0], findings, SOURCES, FACETS, QUERIES)]

    assert notes(WHOLE, LIMIT) == []
    vague, whole, limits = notes(VAGUE)[0], notes(VAGUE)[1], notes(VAGUE)[-1]
    assert VAGUE.statement in vague and RATE in whole and "leaves open" in limits
    # A report on others is no reason to read the study again, and counterevidence
    # has to come from another work.
    assert notes(RETOLD) == [] and not any(AGAINST in note for note in notes(VAGUE))
    bare = finding("study", "The accident rate was 7.20 against 4.80.")
    assert bare.statement in notes(bare, LIMIT)[0]
    [point, *_] = open_points(SOURCES[0], [VAGUE], SOURCES, FACETS, QUERIES)
    # Passages are ranked in the language of the source.
    assert point.search == (VAGUE.quote,) and point.finding_id == VAGUE.id


def test_only_a_central_original_with_unread_text_is_read_again() -> None:
    other = finding("other", "Accidents fell from 7 to 6 percent.")

    def chosen(texts: dict[str, str], *findings: Finding) -> str | None:
        target = work_to_reread(texts, findings, SOURCES, FACETS, QUERIES)
        return target[0].id if target else None

    everything = {"study": "text", "blog": "text", "other": "text"}
    assert chosen(everything, WHOLE, VAGUE, other, RETOLD) == "study"
    assert chosen({"blog": "text"}, WHOLE, VAGUE, other, RETOLD) is None
    assert chosen(everything, WHOLE, LIMIT) is None
    assert chosen(everything) is None


def test_an_exact_finding_replaces_the_vague_one_and_nothing_else() -> None:
    points = open_points(SOURCES[0], [VAGUE], SOURCES, FACETS, QUERIES)
    wide = SOURCES[0].model_copy(update={"excerpt": "A longer text."})
    exact = finding(
        "study", "Among crews with over 6 night shifts, 4.1% against 8.0% (P = 0.02).", "",
        subgroup=True, settles=1,
    )

    def statements(*second: Finding) -> list[str]:
        merged = merge_readings(reading(WHOLE, VAGUE), reading(*second), points, wide)
        assert merged.assessment.content_sha256 == evidence_content_sha256(wide)
        assert all(item.question for item in merged.findings)
        return [item.statement for item in merged.findings]

    assert statements(exact) == [WHOLE.statement, exact.statement]
    # Neither a second vague sentence nor one about everybody takes its place.
    again = exact.model_copy(update={"statement": "It was significant for night crews."})
    everybody = exact.model_copy(update={"subgroup": False})
    assert statements(again) == statements(everybody) == [WHOLE.statement, VAGUE.statement]
    # A limit is simply added, and a repetition is not.
    limit = LIMIT.model_copy(update={"settles": 3})
    assert statements(limit, WHOLE) == [WHOLE.statement, VAGUE.statement, limit.statement]


EXPECTED = finding("other", "Crews expected 20 percent fewer accidents.", kind=FindingKind.EXPECTATION)
MEASURED = finding("other", "Accidents rose from 6 to 7 percent.")


def test_a_forecast_leaves_the_question_open_until_an_outcome_is_known() -> None:
    assert RATE in unanswered([EXPECTED], SOURCES, FACETS)
    [point, *_] = open_points(SOURCES[2], [WHOLE, EXPECTED], SOURCES, FACETS, QUERIES)
    assert "measured" in point.note and EXPECTED.statement in point.note
    assert point.search == (EXPECTED.quote,)
    known = [WHOLE, EXPECTED, MEASURED]
    notes = [p.note for p in open_points(SOURCES[2], known, SOURCES, FACETS, QUERIES)]
    assert not any(EXPECTED.statement in note for note in notes)


def test_the_study_without_a_measured_outcome_is_read_again_first() -> None:
    texts = {"study": "text", "other": "text"}

    def chosen(*findings: Finding) -> str:
        target = work_to_reread(texts, findings, SOURCES, FACETS, QUERIES)
        assert target
        return target[0].id

    assert chosen(WHOLE, VAGUE, EXPECTED) == "other"
    assert chosen(WHOLE, VAGUE, EXPECTED, MEASURED) == "study"


def test_a_cited_study_is_never_represented_by_its_forecast_alone() -> None:
    known = [WHOLE, LIMIT, EXPECTED, MEASURED]
    drafted = [claim(WHOLE), claim(EXPECTED), claim(LIMIT)]
    texts = [c.statement for c in complete_claims(drafted, known, SOURCES, FACETS, 3)]
    # Without a free place, the forecast makes room and nothing else does.
    assert sorted(texts) == sorted(f.statement for f in (WHOLE, LIMIT, MEASURED))
    assert [
        c.statement for c in complete_claims([claim(WHOLE), claim(LIMIT)], known, SOURCES, FACETS, 9)
    ] == [WHOLE.statement, LIMIT.statement]


def test_the_sentences_of_the_reader_replace_a_failed_edit() -> None:
    second = finding("study", "Accidents fell in winter from 9 to 7 percent.")
    known = [PART, WHOLE, second, RETOLD, EXPECTED, MEASURED, LIMIT]

    def texts(limit: int) -> list[str]:
        chosen = claims_from_findings(known, SOURCES, FACETS, limit)
        assert all(c.quotes and set(c.quotes) == set(c.evidence_ids) for c in chosen)
        return [c.statement for c in chosen]

    # One result of every original, the whole sample first, and a place for a limit.
    assert texts(9) == [WHOLE.statement, MEASURED.statement, LIMIT.statement]
    assert texts(2) == [WHOLE.statement, LIMIT.statement]
    assert claims_from_findings([RETOLD, EXPECTED], SOURCES, FACETS, 9) == []
