import pytest

from abundance_research.application.rendering import (
    finalize_report,
    public_report_payload,
)
from abundance_research.application.report_contract import summary_from_claims
from abundance_research.application.wording import null_effect_note
from abundance_research.domain import (
    Claim,
    Confidence,
    CounterEvidence,
    EvidenceRecord,
    EvidenceRelation,
    ResearchReport,
)
from abundance_research.evaluation import evaluate_report


def source(key: str, **kwargs: object) -> EvidenceRecord:
    return EvidenceRecord.model_validate(
        {
            "id": key,
            "title": f"Source {key}",
            "url": f"https://{key}.example.org/results",
            "excerpt": f"Observation {key}",
            **kwargs,
        }
    )


def draft(*claims: Claim) -> ResearchReport:
    return ResearchReport(
        inquiry_id="inquiry",
        title="Results",
        summary="The effect is certain.",
        confidence=Confidence.HIGH,
        claims=list(claims),
    )


@pytest.mark.parametrize(
    "claims",
    [
        [],
        [Claim(statement="  ", evidence_ids=["a"], confidence=Confidence.HIGH)],
        [
            Claim(
                statement="Unsupported",
                evidence_ids=["unknown"],
                confidence=Confidence.HIGH,
            )
        ],
        [
            Claim(
                statement="No support",
                counter_evidence=[
                    CounterEvidence(summary="Opposes", evidence_ids=["a"])
                ],
            )
        ],
    ],
)
def test_no_support_withholds_the_unbound_summary(claims: list[Claim]) -> None:
    report = finalize_report(draft(*claims), evidence=[source("a")], language="de-DE")
    assert report.confidence is Confidence.LOW
    assert all(claim.confidence is Confidence.LOW for claim in report.claims)
    assert "Die Frage bleibt offen." in report.summary
    assert "The effect is certain" not in report.markdown
    assert "**Konfidenz:** Niedrig" in report.markdown
    assert evaluate_report(report).claim_evidence_coverage == 0


@pytest.mark.parametrize(
    "evidence, expected",
    [
        ([source("a")], Confidence.MEDIUM),
        (
            [source("a"), source("b", url="https://www.a.example.org/other")],
            Confidence.MEDIUM,
        ),
        ([source("a"), source("b", excerpt="  OBSERVATION  a ")], Confidence.MEDIUM),
        (
            [source("a"), source("b", assessment={"relevance": "low"})],
            Confidence.MEDIUM,
        ),
        ([source("a", assessment={"credibility": "low"})], Confidence.LOW),
        (
            [
                source(
                    "a",
                    assessment={
                        "is_primary": True,
                        "credibility": "high",
                        "relevance": "low",
                    },
                )
            ],
            Confidence.LOW,
        ),
        (
            [source("a", assessment={"is_primary": True, "credibility": "high"})],
            Confidence.HIGH,
        ),
        (
            [source("a"), source("b", relation=EvidenceRelation.CHALLENGES)],
            Confidence.HIGH,
        ),
    ],
)
def test_confidence_uses_distinct_usable_citations_and_ignores_search_direction(
    evidence: list[EvidenceRecord], expected: Confidence
) -> None:
    claim = Claim(
        statement="Effect observed",
        confidence=Confidence.HIGH,
        evidence_ids=["a", "a", "b", "missing"],
    )
    report = finalize_report(draft(claim), evidence=evidence)
    assert report.claims[0].confidence is report.confidence is expected
    assert report.claims[0].evidence_ids == [record.id for record in evidence]
    assert bool(report.claims[0].uncertainty_notes) is (expected is not Confidence.HIGH)
    assert report == finalize_report(report)
    assert claim.confidence is Confidence.HIGH


@pytest.mark.parametrize(
    "language,expected",
    [("de", "automatische Prüfung konnte"), ("en", "automated check could not establish")],
)
def test_an_academic_host_leaves_primary_status_open(language, expected):
    paper = source(
        "article",
        url="https://pmc.ncbi.nlm.nih.gov/articles/PMC123/",
        assessment={"source_kind": "academic", "is_primary": False},
    )
    claim = Claim(
        statement="Effect observed", confidence=Confidence.HIGH, evidence_ids=["article"]
    )
    report = finalize_report(draft(claim), evidence=[paper], language=language)
    assert report.claims[0].confidence is Confidence.MEDIUM
    assert expected in report.claims[0].uncertainty_notes[0]


def test_only_cited_objections_with_a_summary_count_as_counterevidence() -> None:
    claim = Claim(
        statement="Effect observed",
        confidence=Confidence.HIGH,
        evidence_ids=["a", "b"],
        counter_evidence=[
            CounterEvidence(
                summary="Potential confounder",
                evidence_ids=["missing"],
                impact=Confidence.HIGH,
            ),
            CounterEvidence(summary=" ", evidence_ids=["c"], impact=Confidence.HIGH),
        ],
    )
    evidence = [source("a"), source("b"), source("c")]
    raw = draft(claim)
    raw.evidence = evidence
    assert evaluate_report(raw).challenged_claim_ratio == 0
    assert evaluate_report(raw).broken_evidence_links == 1
    report = finalize_report(raw, language="de")
    assert report.confidence is Confidence.HIGH
    assert report.claims[0].counter_evidence == []
    assert report.claims[0].uncertainty_notes == [
        "Einwand ohne Quellenbeleg — Potential confounder"
    ]
    assert evaluate_report(report).challenged_claim_ratio == 0
    assert "**Gegenbelege:**" not in report.markdown

    claim.counter_evidence.append(
        CounterEvidence(
            summary="The trial failed",
            evidence_ids=["c", "missing", "c"],
            impact=Confidence.HIGH,
        )
    )
    report = finalize_report(draft(claim), evidence=evidence, language="de")
    assert report.confidence is report.claims[0].confidence is Confidence.MEDIUM
    assert evaluate_report(report).challenged_claim_ratio == 1
    assert report.claims[0].counter_evidence[0].evidence_ids == ["c"]
    assert "The trial failed [3]" in report.markdown
    assert "missing" not in str(public_report_payload(report))


def test_mixed_report_cannot_be_high_and_lower_draft_confidence_is_preserved() -> None:
    strong = Claim(
        statement="Corroborated", evidence_ids=["a", "b"], confidence=Confidence.HIGH
    )
    weak = Claim(statement="Unsupported", confidence=Confidence.HIGH)
    report = draft(strong, weak)
    evidence = [source("a"), source("b")]
    mixed = finalize_report(report, evidence=evidence)
    assert mixed.confidence is Confidence.MEDIUM
    assert [c.confidence for c in mixed.claims] == [Confidence.HIGH, Confidence.LOW]
    report.confidence = Confidence.LOW
    strong.confidence = Confidence.MEDIUM
    conservative = finalize_report(report, evidence=evidence)
    assert conservative.confidence is Confidence.LOW
    assert conservative.claims[0].confidence is Confidence.MEDIUM


@pytest.mark.parametrize(
    "first,second",
    [
        (
            "https://arxiv.org/pdf/2507.09089",
            "https://ar5iv.labs.arxiv.org/html/2507.09089",
        ),
        (
            "https://arxiv.org/abs/2507.09089v2",
            "https://doi.org/10.48550/arXiv.2507.09089",
        ),
        (
            "https://arxiv.org/pdf/cs/0401001v1.pdf",
            "https://export.arxiv.org/abs/cs/0401001",
        ),
        (
            "https://dx.doi.org/10.1234/AB%28c%29",
            "https://doi.org/10.1234/ab(c)#results",
        ),
        (
            "https://www.nature.com/articles/s41586-024-07500-2",
            "https://doi.org/10.1038/s41586-024-07500-2",
        ),
        (
            "https://www.nature.com/articles/s41586-024-07500-2.pdf#page=1",
            "https://dx.doi.org/10.1038/s41586-024-07500-2",
        ),
        (
            "https://www.nber.org/papers/w30292",
            "https://doi.org/10.3386/w30292",
        ),
        (
            "https://www.nber.org/system/files/working_papers/w30292/w30292.pdf",
            "https://doi.org/10.3386/w30292",
        ),
        (
            "https://www.nber.org/system/files/working_papers/w30292/revisions/w30292.rev0.pdf",
            "https://doi.org/10.3386/w30292",
        ),
        (
            "https://www.nber.org/system/files/working_papers/w21719/revisions/w21719.rev1.pdf",
            "https://doi.org/10.3386/w21719",
        ),
    ],
)
def test_paper_versions_remain_citable_but_do_not_corroborate_each_other(first, second):
    claim = Claim(
        statement="Effect", evidence_ids=["a", "b"], confidence=Confidence.HIGH
    )
    evidence = [source("a", url=first), source("b", url=second)]
    report = finalize_report(draft(claim), evidence=evidence)
    assert report.claims[0].evidence_ids == ["a", "b"]
    assert [r.url for r in report.evidence] == [first, second]
    assert report.claims[0].confidence is report.confidence is Confidence.MEDIUM
    assert evaluate_report(report).total_sources == 2
    assert evaluate_report(report).evidence_utilization == 1


@pytest.mark.parametrize(
    "doi,other",
    [
        (
            "10.1038/s41586-024-07500-2",
            "https://www.nature.com/articles/s41586-024-07501-2",
        ),
        (
            "10.1038/s41586-024-07500-2",
            "https://nature.com.example.org/articles/s41586-024-07500-2",
        ),
        (
            "10.1038/s41586-024-07500-2",
            "https://www.nature.com/articles/s41586-024-07500-2/figures/1",
        ),
        ("10.3386/w30292", "https://www.nber.org/papers/w30293"),
        ("10.3386/w30292", "https://nber.org.example.org/papers/w30292"),
        (
            "10.3386/w30292",
            "https://www.nber.org/system/files/working_papers/w30292/revisions/w30293.rev0.pdf",
        ),
        (
            "10.3386/w30292",
            "https://www.nber.org/system/files/working_papers/w30293/w30292.pdf",
        ),
    ],
)
def test_publisher_alias_requires_matching_host_path_and_identifier(doi, other):
    claim = Claim(
        statement="Effect", evidence_ids=["a", "b"], confidence=Confidence.HIGH
    )
    evidence = [source("a", url=f"https://doi.org/{doi}"), source("b", url=other)]
    assert (
        finalize_report(draft(claim), evidence=evidence).confidence is Confidence.HIGH
    )


def test_corroboration_requires_one_pair_to_meet_all_checks_together():
    title = "The effect of software tools in existing projects"
    evidence = [
        source("a", title=title),
        source("b", title="[PDF] THE EFFECT OF SOFTWARE TOOLS — IN EXISTING PROJECTS."),
        # Same host as a and exactly the same excerpt as b.
        source("c", url="https://a.example.org/other", excerpt="Observation b"),
    ]
    claim = Claim(
        statement="Effect", evidence_ids=["a", "b", "c"], confidence=Confidence.HIGH
    )
    assert (
        finalize_report(draft(claim), evidence=evidence).confidence is Confidence.MEDIUM
    )
    claim.evidence_ids.append("d")
    evidence.append(source("d", title="Independent follow-up"))
    assert (
        finalize_report(draft(claim), evidence=evidence).confidence is Confidence.HIGH
    )


def test_distinct_preprint_ids_may_corroborate_and_urls_are_not_matched_by_substring():
    a = source("a", url="https://arxiv.org/abs/2507.09089")
    claim = Claim(
        statement="Effect", evidence_ids=["a", "b"], confidence=Confidence.HIGH
    )
    for other in (
        "https://doi.org/10.48550/arXiv.2507.09088",
        "https://arxiv.org.example.net/pdf/2507.09089",
        "https://example.net/review?paper=2507.09089",
    ):
        report = finalize_report(draft(claim), evidence=[a, source("b", url=other)])
        assert report.confidence is Confidence.HIGH


@pytest.mark.parametrize(
    "statement, excerpt, expected",
    [
        (
            "Completion was 55.8% faster.",
            "They took 55.8% less time.",
            Confidence.MEDIUM,
        ),
        (
            "The rate improved by 7%.",
            "Seven events, up 7 percentage points.",
            Confidence.MEDIUM,
        ),
        (
            "They found no effect.",
            "The difference was not significant.",
            Confidence.MEDIUM,
        ),
        ("They took 19% longer.", "They took 19% longer.", Confidence.HIGH),
    ],
)
def test_a_measurement_warning_caps_even_a_primary_source(statement, excerpt, expected):
    record = source(
        "a", excerpt=excerpt, assessment={"credibility": "high", "is_primary": True}
    )
    claim = Claim(statement=statement, evidence_ids=["a"], confidence=Confidence.HIGH)
    result = finalize_report(draft(claim), evidence=[record])
    assert result.confidence is result.claims[0].confidence is expected
    assert result == finalize_report(result)
    assert claim.confidence is Confidence.HIGH


def test_a_low_quality_primary_record_cannot_clear_a_measurement_warning():
    claim = Claim(
        statement="Savings were 10%.",
        evidence_ids=["a", "b", "c"],
        confidence=Confidence.HIGH,
    )
    weak = source("c", assessment={"is_primary": True, "relevance": "low"})
    result = finalize_report(draft(claim), evidence=[source("a"), source("b"), weak])
    assert result.claims[0].confidence is Confidence.MEDIUM
    assert "primary source" in result.claims[0].uncertainty_notes[0]


@pytest.mark.parametrize("language", ["de", "en"])
def test_only_the_cited_passage_can_bring_up_an_equivalence_test(language):
    tested = "Equivalence tests showed no change in quality."
    other = "Costs were the same in both groups."
    article = source("a", excerpt=f"{tested} {other} The equivalence margin was 2 points.")

    def notes(statement, quote):
        claim = Claim(statement=statement, evidence_ids=["a"], quotes={"a": quote})
        [bound] = finalize_report(draft(claim), evidence=[article], language=language).claims
        assert bound.statement == statement
        return [note for note in bound.uncertainty_notes if "quivalen" in note]

    assert notes("There was no change in costs.", other) == []
    assert notes("There was no significant change in quality.", tested) == []
    assert notes("There was no change in quality.", tested) == [
        null_effect_note("There was no change in quality.", [tested], german=language == "de")
    ]


@pytest.mark.parametrize("language", ["de", "en"])
def test_the_caveat_marks_exactly_the_claims_with_the_equivalence_note(language):
    tested = "Equivalence tests showed no change in quality."
    claims = [
        Claim(statement="There was no change in quality.", evidence_ids=["a"], quotes={"a": tested}),
        # A caveat from elsewhere is neither trusted nor published.
        Claim(statement="Costs rose.", evidence_ids=["a"], caveat="equivalence_test"),
        Claim(statement="There was no change in quality.", evidence_ids=[], quotes={"a": tested}),
    ]
    report = finalize_report(draft(*claims), evidence=[source("a", excerpt=tested)], language=language)
    marked, *others = public_report_payload(report)["claims"]
    assert marked["caveat"] == "equivalence_test"
    assert sum("quivalen" in note for note in marked["uncertainty_notes"]) == 1
    # Clients of older reports see the same fields as before.
    assert all("caveat" not in claim for claim in others)
    assert Claim.model_validate({"statement": "An older claim."}).caveat is None
    assert "caveat" not in Claim.model_json_schema()["properties"]


def cites(statement, *ids, **quotes):
    return Claim(statement=statement, evidence_ids=list(ids), quotes=quotes)


TRIAL = "Hybrid schedules and staff turnover in a randomized trial"
CALLS = "Home working and calls per shift in a travel agency"


def test_a_summary_of_claims_names_the_source_at_every_change():
    evidence = [source("a", title=TRIAL), source("b", title=CALLS)]
    tested = "An equivalence test showed no change in reviews."
    claims = [
        cites("Es kündigten 7,2 % und 4,8 %.", "a"),
        cites("Danach wählten alle frei.", "b"),
        cites("Die Noten veränderten sich nicht.", "a", a=tested),
        cites("Beide nennen Pendelzeiten.", "b", "a"),
    ]
    text = summary_from_claims(claims, evidence, german=True)
    first, second, third, both = text.split("\n\n")
    assert first == f"Quelle „{TRIAL}“: Es kündigten 7,2 % und 4,8 %."
    assert second == f"Quelle „{CALLS}“: Danach wählten alle frei."
    assert third.startswith(f"Quelle „{TRIAL}“: Die Noten veränderten sich nicht. Zur Einordnung: ")
    assert both == f"Quellen „{TRIAL}“ und „{CALLS}“: Beide nennen Pendelzeiten."
    assert text.count("genau null") == 1 and tested not in text
    english = summary_from_claims(claims[:2], evidence, german=False)
    assert english.startswith(f"Source “{TRIAL}”: ")


def test_copies_of_one_work_are_no_change_of_source():
    evidence = [
        source("a", title=TRIAL, url="https://doi.org/10.1000/trial"),
        source("copy", title=f"{TRIAL} - PubMed", url="https://pubmed.ncbi.nlm.nih.gov/123/"),
        source("b", title=CALLS),
    ]
    claims = [cites("One.", "a"), cites("Two.", "copy")]
    assert summary_from_claims(claims, evidence, german=True) == "One.\n\nTwo."
    first, second, _ = summary_from_claims(
        [*claims, cites("Three.", "b")], evidence, german=True
    ).split("\n\n")
    assert (first, second) == (f"Quelle „{TRIAL}“: One.", f"Quelle „{TRIAL}“: Two.")
    assert summary_from_claims([], evidence, german=True) == ""


def test_unclear_and_equal_titles_are_neither_invented_nor_merged():
    evidence = [
        source("a", title="https://example.org/private/w1.pdf"),
        source("b", title="PMC1234567"),
        source("c", title="Annual report"),
        source("d", title="Annual Report"),
        source("e", title='The "quiet" office ' + "and its many effects " * 12),
    ]
    text = summary_from_claims([cites("Same.", key) for key in "abcde"], evidence, german=True)
    *equal, long = text.split("\n\n")
    assert equal == [
        "Quelle [ohne eindeutigen Titel] (1): Same.",
        "Quelle [ohne eindeutigen Titel] (2): Same.",
        "Quelle „Annual report“ (1): Same.",
        "Quelle „Annual Report“ (2): Same.",
    ]
    assert long.startswith("Quelle „The 'quiet' office and") and long.endswith(" …“: Same.")
    assert len(long) < 190
    assert not any(part in text for part in ("http", "example.org", "PMC", "w1.pdf"))


@pytest.mark.parametrize("title", ["Final manuscript.pdf", "Read doi.org/10.1000/final"])
def test_filenames_and_resolver_links_are_not_source_titles(title):
    sources = [source("a", title=title), source("b", title=CALLS)]
    text = summary_from_claims([cites("First.", "a"), cites("Next.", "b")], sources, german=False)
    assert text.startswith("Source [without a clear title]: First.")
    assert title not in text
