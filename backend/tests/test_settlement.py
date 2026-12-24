"""Independence of sources and objections, with cases of the live runs."""

from abundance_research.application.claim_verification import claim_content_sha256
from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.application.rendering import finalize_report
from abundance_research.application.settlement import (
    apply_verdicts,
    bind_claims,
    counter_claims,
    mark_secondary,
)
from abundance_research.domain import (
    AssessedEvidenceRelation,
    Claim,
    ClaimEvidenceVerification,
    ClaimVerdict,
    ClaimVerificationVerdict,
    Confidence,
    CounterEvidence,
    EvidenceAssessment,
    EvidenceRecord,
    ResearchReport,
    SourceKind,
    WorkReading,
)


def source(name: str, *, secondary: bool = False, **fields) -> EvidenceRecord:
    return EvidenceRecord(
        id=name,
        title=f"Work {name}",
        url=f"https://{name}.example.org/x",
        excerpt=f"Passage of {name}.",
        secondary=secondary,
        **fields,
    )


SOURCES = [source("study"), source("other"), source("blog", secondary=True)]


def claim(refs: list[str], objections: list[str] = ()) -> Claim:
    return Claim(
        id="c1",
        statement="Attrition fell.",
        evidence_ids=refs,
        quotes={ref: f"Passage of {ref}." for ref in refs},
        counter_evidence=[
            CounterEvidence(summary=f"By {ref}", evidence_ids=[ref]) for ref in objections
        ],
    )


def test_a_report_next_to_a_study_neither_supports_nor_objects() -> None:
    [bound] = bind_claims([claim(["blog", "study"], ["blog", "study", "other"])], SOURCES)
    assert bound.evidence_ids == ["study"] and list(bound.quotes) == ["study"]
    assert [item.evidence_ids for item in bound.counter_evidence] == [["other"]]


def test_a_report_alone_still_carries_a_claim() -> None:
    [bound] = bind_claims([claim(["blog"], ["study"])], SOURCES)
    assert bound.evidence_ids == ["blog"]
    assert [item.evidence_ids for item in bound.counter_evidence] == [["study"]]


def test_the_reader_marks_pages_about_research_by_others() -> None:
    def reading(name: str, reports: bool | None, primary: bool = False) -> WorkReading:
        assessment = EvidenceAssessment(
            evidence_id=name,
            relation=AssessedEvidenceRelation.CONTEXT,
            relevance=Confidence.HIGH,
            source_kind=SourceKind.OTHER,
            is_primary=primary,
            content_sha256="0" * 64,
            assessor_version="test",
        )
        return WorkReading(assessment=assessment, secondary=reports)

    marked = mark_secondary(
        [source("a"), source("b"), source("c")],
        [reading("a", True), reading("b", None), reading("c", True, primary=True)],
    )
    assert [bool(item.secondary) for item in marked] == [True, False, False]

    # A page whose title cites the work it repeats is not that work, whatever the reader says.
    title = "Modified Title: Example (1999) on crane crews"
    [upload, paper] = mark_secondary(
        [source("a").model_copy(update={"title": title}),
         source("b", metadata={"doi": "10.1000/b"}).model_copy(update={"title": title})],
        [reading("a", False, primary=True), reading("b", False, primary=True)],
    )  # fmt: skip
    assert upload.secondary and not paper.secondary


def test_second_hand_and_partial_sources_are_named_in_the_report() -> None:
    report = ResearchReport(
        inquiry_id="i", title="T", summary="S", confidence=Confidence.HIGH, claims=[claim(["x"])]
    )
    [published] = finalize_report(
        report, evidence=[source("x", secondary=True, metadata={"partial": True})], language="de"
    ).claims
    notes = " ".join(published.uncertainty_notes)
    assert published.confidence is Confidence.LOW
    assert "Die Originalarbeit wurde nicht ausgewertet." in notes
    assert "nur ein Abstract oder kurzer Text" in notes


def test_unread_sources_are_never_listed_as_read() -> None:
    report = ResearchReport(
        inquiry_id="i", title="T", summary="S", confidence=Confidence.HIGH, claims=[claim(["a"])]
    )
    sources = [source("a", read=True), source("b", read=True), source("c", read=False)]
    text = finalize_report(report, evidence=sources, language="de").markdown
    read, failed = text.split("### Gelesen, nicht zitiert")[1].split("### Gefunden, nicht ausgewertet")
    assert "Work b" in read and "Work c" not in read
    assert "Work c" in failed


def test_a_narrowing_finding_is_kept_apart_from_a_refutation() -> None:
    [bound] = bind_claims([claim(["study"], ["other"])], SOURCES)
    [counter] = bound.counter_evidence
    for narrows in (True, False):
        objection = counter.model_copy(update={"narrows": narrows})
        report = ResearchReport(
            inquiry_id="i",
            title="T",
            summary="S",
            confidence=Confidence.HIGH,
            claims=[bound.model_copy(update={"counter_evidence": [objection]})],
        )
        [published] = finalize_report(report, evidence=SOURCES, language="de").claims
        assert published.counter_evidence[0].evidence_ids == ["other"]
        assert any("widerlegt die Aussage nicht" in n for n in published.uncertainty_notes) is narrows


def test_a_sentence_that_is_claim_and_objection_is_checked_once() -> None:
    against = claim(["other"]).model_copy(update={"id": "c2", "statement": "Attrition rose."})
    counter = CounterEvidence(
        summary="Attrition rose.", evidence_ids=["other"], quotes={"other": "Passage of other."}
    )
    main = claim(["study"]).model_copy(update={"counter_evidence": [counter]})
    assert counter_claims([main, against], 5) == []
    report = ResearchReport(
        inquiry_id="i", title="T", summary="S", claims=[main, against], evidence=SOURCES
    )

    def settle(*verdicts: ClaimVerificationVerdict) -> list[CounterEvidence]:
        rows = [
            ClaimEvidenceVerification(
                claim_id="c2",
                evidence_id="other",
                verdict=verdict,
                quote="Passage of other.",
                claim_sha256=claim_content_sha256(against),
                evidence_sha256=evidence_content_sha256(SOURCES[1]),
                verifier_version="test",
            )
            for verdict in verdicts
        ]
        return apply_verdicts(report, rows)[0].counter_evidence

    assert settle(ClaimVerificationVerdict.SUPPORTS)[0].verdict is ClaimVerdict.SUPPORTS
    assert settle()[0].verdict is ClaimVerdict.NOT_CHECKED
    assert settle(ClaimVerificationVerdict.INSUFFICIENT) == []


def test_copies_of_one_study_neither_confirm_nor_contradict_each_other() -> None:
    title = "Night shifts and accidents among crane crews in northern harbours"
    page = source("study").model_copy(update={"title": title})
    file = source("file").model_copy(
        update={"title": "example 1999.pdf", "excerpt": f"{title}. Passage of file."}
    )
    evidence = [source("other"), page, file]
    [bound] = bind_claims([claim(["file", "other", "study"])], evidence)
    assert bound.evidence_ids == ["file", "other"] and set(bound.quotes) == {"file", "other"}
    [bound] = bind_claims([claim(["study"], ["file", "other"])], evidence)
    assert [item.evidence_ids for item in bound.counter_evidence] == [["other"]]
