"""Notices beside the indexes: the packed list, every search track, reports and the catalog.

Works, DOIs and dates are invented. Only the tests of the bundled list read real data.
"""

import json
import logging
import lzma
from hashlib import sha256
from itertools import permutations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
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
from test_audit_notices import export
from test_scholar import PAPERS
from test_tavily_web_agent import BODY, TITLE, FakeClient, lead, page, unit

from abundance_research import publication_notices as module
from abundance_research.adapters.tavily import TavilyWebAgent, _page_doi
from abundance_research.application.engine import AbundanceResearchEngine
from abundance_research.application.rendering import (
    finalize_report,
    public_report_payload,
)
from abundance_research.application.selection import WorkSelection
from abundance_research.application.works import (
    is_marked_retracted,
    page_dois,
    title_key,
)
from abundance_research.domain import (
    Claim,
    Confidence,
    EvidenceRecord,
    NoticeCheck,
    Origin,
    PublicationNotice,
    ResearchReport,
    SourceAssessment,
    SourceKind,
    TrackResult,
)
from abundance_research.publication_notices import (
    PublicationNotices,
    bundled_notices,
)
from abundance_research.scholar import scholar_router
from scripts.audit_notices import (
    CONCERN,
    CORRECTION,
    REINSTATEMENT,
    RETRACTION,
    read_notices,
)
from scripts.audit_notices import normalize_doi as audited_doi
from scripts.build_notices import pack

DAY = "2024-03-04"
RETRACTED = f"r\t{DAY}\t10.1234/note\t"


def register(**entries: str) -> PublicationNotices:
    """Map `fog="..."` to the DOI 10.1234/fog."""
    return PublicationNotices(
        {f"10.1234/{name}": entry for name, entry in entries.items()},
        as_of="2026-01-02",
        version="2026-01-02+test",
    )


# The packed list


def test_two_builds_are_identical_and_hold_nothing_but_the_status(tmp_path) -> None:
    rows = [
        ("10.1234/B", RETRACTION, "3/4/2024 0:00", "10.1234/note"),
        ("10.1234/a", RETRACTION, "3/4/2024 0:00", "10.1234/a"),
        ("10.1234/back", RETRACTION, "1/2/2023 0:00", "10.1234/x"),
        ("10.1234/back", REINSTATEMENT, "1/2/2024 0:00", "10.1234/y"),
        ("10.1234/late", RETRACTION, "1/2/2023 0:00", "unavailable"),
        ("10.1234/late", CORRECTION, "1/2/2024 0:00", "10.1234/z"),
        ("10.1234/hard", CONCERN, "1/2/2021 0:00", "10.1234/c"),
        ("10.1234/hard", CORRECTION, "1/2/2022 0:00", "10.1234/d"),
        ("10.1234/hard", RETRACTION, "1/2/2023 0:00", "10.1234/e"),
        ("10.1234/volume", RETRACTION, "1/2/2025 0:00", "10.1234/bulk", "One"),
        ("10.1234/volume", RETRACTION, "1/2/2025 0:00", "10.1234/bulk", "Two"),
    ]
    first, summary = pack(read_notices(*export(tmp_path / "a.csv", *rows)), "2026-01-02")
    path, digest = export(tmp_path / "a.csv", *rows)
    assert pack(read_notices(path, digest), "2026-01-02")[0] == first
    text = lzma.decompress(first).decode()
    assert "Private" not in text and summary["works"] == 6

    found = PublicationNotices.parse(first, expected=summary["content_sha256"])
    assert found.size == 6 and found.check.as_of == "2026-01-02"
    states = {
        name: (notice.status.value, notice.date, notice.uncertain, notice.excludes)
        for name in ("a", "b", "back", "late", "hard", "volume")
        if (notice := found.find(f"10.1234/{name}"))
    }
    assert states == {
        "a": ("retracted", DAY, False, True),
        "b": ("retracted", DAY, False, True),
        "back": ("reinstated", "2024-01-02", False, False),
        # Something followed the retraction, so its state is not certain.
        "late": ("retracted", "2023-01-02", True, False),
        "hard": ("retracted", "2023-01-02", False, True),
        "volume": ("unclear", None, True, False),
    }
    same, other, lost = (found.find(f"10.1234/{name}") for name in ("a", "b", "late"))
    assert same and other and lost
    assert [item.url for item in (same, other, lost)] == [
        "https://doi.org/10.1234/a", "https://doi.org/10.1234/note", None
    ]


def test_the_bundled_list_is_the_pinned_one() -> None:
    notices = bundled_notices()
    assert notices.check == NoticeCheck(available=True, as_of="2026-12-23")
    assert notices.size == 65_862
    assert notices.version == f"2026-12-23+{module.CONTENT_SHA256[:12]}"
    # Every key is spelled as the audit compares it.
    assert all(audited_doi(doi) == doi for doi in notices._entries)
    assert sum(entry.startswith("r") for entry in notices._entries.values()) == 63_363


@pytest.mark.parametrize("damage", ["missing", "changed", "cut"])
def test_an_unusable_list_is_reported_and_never_looks_like_a_clean_result(
    damage, tmp_path, monkeypatch, caplog
) -> None:
    folder = tmp_path / "resources"
    folder.mkdir()
    packed = lzma.compress(b'{"schema": 1, "works": 0, "as_of": "2026-01-02"}\n')
    if damage != "missing":
        (folder / module.RESOURCE).write_bytes(packed if damage == "changed" else packed[:20])
    monkeypatch.setattr(module, "files", lambda package: tmp_path)
    bundled_notices.cache_clear()
    try:
        with caplog.at_level(logging.WARNING):
            notices = bundled_notices()
    finally:
        bundled_notices.cache_clear()
    assert notices.check.public() == {"available": False}
    assert notices.observability_artifacts("")[0].version == "unavailable"
    assert "Retractions are not checked" in caplog.text and str(tmp_path) not in caplog.text


def test_a_list_with_a_false_count_is_refused() -> None:
    content = b'{"schema": 1, "works": 2, "as_of": "2026-01-02"}\n10.1234/a\tr\t\t\t\n'
    with pytest.raises(ValueError, match="format"):
        PublicationNotices.parse(lzma.compress(content), expected=sha256(content).hexdigest())


# Exact identity


@pytest.mark.parametrize(
    "name",
    [
        "10.1234/FOG",
        "doi:10.1234/fog",
        "https://doi.org/10.1234/Fog",
        "http://dx.doi.org/10.1234%2Ffog",
        "https://doi.org/10.1234/fog?utm_source=abc",
        "https://doi.org/10.1234/fog#reference",
        "https://www.doi.org/10.1234%2FFog?utm_source=abc&x=1#reference",
        "https://journal.example.org/doi/full/10.1234/fog",
        "https://journal.example.org/articles/10.1234/fog/full",
        "https://journal.example.org/content/pdf/10.1234/fog.pdf?download=1",
        "https://journals.plos.org/plosone/article?id=10.1234/fog",
    ],
)
def test_one_work_is_found_under_every_exact_name(name) -> None:
    notice = register(fog=RETRACTED).find(name)
    assert notice is not None and notice.excludes


@pytest.mark.parametrize(
    "name",
    [
        "10.1234/fog2",
        "10.1234/fo",
        "10.1234/fog.",
        "https://doi.org/10.1234/fog-reply",
        "https://journal.example.org/doi/10.1234/fog/suppl/table1",
        "https://blog.example.org/post?about=10.1234/fog",
        "https://blog.example.org/post#10.1234/fog",
        # Only the path of a link holds the DOI, and an encoded sign belongs to it.
        "https://doi.org/?doi=10.1234/fog",
        "https://doi.org/#10.1234/fog",
        "https://doi.org/10.1234/fog%3Futm_source=abc",
        "https://doi.org/10.1234/fog%23reference",
        "https://doi.org/10.1234%252Ffog",
        "https://doi.org/10.1234/fog%",
        "https://doi.org/10.1234/fog%ff",
        "https://doi.org/",
        "https://[doi.org/10.1234/fog",
        # Without a link there is no query. The whole text is the name.
        "10.1234/fog?utm_source=abc",
        "doi:10.1234/fog#reference",
        "title:10.1234 fog",
        "",
        None,
    ],
)
def test_a_similar_name_is_no_match(name) -> None:
    assert register(fog=RETRACTED).find(name) is None


def test_preprints_have_one_name() -> None:
    notices = PublicationNotices({"10.48550/arxiv.2401.00001": RETRACTED}, version="test")
    for name in ("arxiv:2401.00001", "https://arxiv.org/abs/2401.00001v3"):
        assert notices.find(name) is not None
    assert page_dois("https://www.biorxiv.org/content/10.1101/2024.01.02.123v2.full")[-1] == (
        "10.1101/2024.01.02.123"
    )


def test_percent_signs_of_the_list_and_of_links_both_match() -> None:
    encoded = "10.1002/1096-9098(200007)74:3%3c201::aid-x%3e3.0.co;2-5"
    plain = "10.1002/(sici)1-2(1999)3:4<5::aid-x>3.0.co;2-a"
    notices = PublicationNotices({encoded: RETRACTED, plain: RETRACTED}, version="test")
    assert notices.find(f"https://doi.org/{encoded}")
    assert notices.find("https://doi.org/10.1002/(SICI)1-2(1999)3:4%3C5::AID-X%3E3.0.CO;2-A")


@pytest.mark.parametrize(("sign", "code"), [("#", "%23"), ("?", "%3F")])
def test_a_sign_inside_a_name_is_kept_apart_from_the_end_of_a_link(sign, code) -> None:
    name, link = f"10.1234/a{sign}b", f"https://doi.org/10.1234/a{code}b"
    notices = PublicationNotices(
        {name: f"r\t{DAY}\t=\t", "10.1234/a": f"c\t{DAY}\t=\t"}, version="test"
    )
    for value in (name, f"doi:{name}", link, f"{link}?utm_source=abc#reference"):
        found = notices.find(value)
        assert found is not None and found.excludes and found.url == link
    other = notices.find(f"https://doi.org/{name}")
    assert other is not None and other.url == "https://doi.org/10.1234/a"


@pytest.mark.parametrize(
    ("title", "marked"),
    [
        (f"RETRACTED ARTICLE: {TITLE}", True),
        (f"Retracted: {TITLE}", True),
        (f"[Retracted] {TITLE}", True),
        (f"WITHDRAWN: {TITLE}", True),
        (f"{TITLE} (Retracted article. See vol. 5, pg 3, 2010)", True),
        ("Retracted papers continue to be cited in harbour research", False),
        ("Withdrawn-rat behaviour after two weeks", False),
        ("Why was the harbour study retracted?", False),
        (f"{TITLE} (with a note on retracted trials)", False),
    ],
)
def test_only_the_mark_of_a_publisher_counts(title, marked) -> None:
    assert is_marked_retracted(title) is marked
    if marked:
        assert title_key(title) == title_key(TITLE)


# Pages from the web


async def searched(*items) -> list[EvidenceRecord]:
    agent = TavilyWebAgent(client=FakeClient([list(items)]))
    return (await agent.search(unit(), max_results=9)).evidence


async def opened(item, target=None) -> EvidenceRecord:
    agent = TavilyWebAgent(client=FakeClient(extract=[[item], []]))
    return next(iter((await agent.open([target or lead()])).values()))


async def test_a_mark_counts_only_at_the_title_of_the_page_itself() -> None:
    journal = "https://link.springer.com/article/10.1234/fog"
    [marked] = await searched(page(url=journal, title=f"RETRACTED ARTICLE: {TITLE}"))
    assert marked.notice and marked.notice.excludes and marked.notice.source.value == "page"

    beside = f"{BODY} RETRACTED ARTICLE: Cranes and gulls in the northern harbour. [12]"
    [cites] = await searched(page(url=journal, raw_content=f"{TITLE}\n\n{beside}"))
    assert cites.notice is None
    # A headline on a news page is about the study.
    [news] = await searched(page(url="https://news.example.org/a", title=f"Retracted: {TITLE}"))
    assert news.notice is None

    assert (await opened(page(raw_content=f"RETRACTED ARTICLE: {TITLE}\n\n{BODY}"))).notice
    assert (await opened(page(raw_content=f"Retraction Note to: {TITLE}\n\n{BODY}"))).notice
    sidebar = f"Retracted: Cranes and gulls in the harbour\n\n{TITLE}\n\n{BODY}"
    record = await opened(page(raw_content=sidebar))
    assert record.notice is None and record.assessment.credibility is not Confidence.LOW


def test_the_doi_of_a_page_is_never_that_of_a_cited_work() -> None:
    host = "https://pmc.ncbi.nlm.nih.gov/articles/PMC1"
    own = f"J Fog. 2024;1:2. doi: 10.1234/fog.\n{TITLE}\n{BODY}"
    assert _page_doi(host, own) == "10.1234/fog"
    assert _page_doi(host, f"{own}\nhttps://doi.org/10.1234/FOG") == "10.1234/fog"
    assert _page_doi(host, f"{own}\nSee doi: 10.1234/other") is None
    assert _page_doi(host, f"{TITLE}\nComment on J Fog. 2020. doi: 10.1234/other") is None
    assert _page_doi(host, f"{TITLE}\n{'Text. ' * 800}doi: 10.1234/other") is None
    assert _page_doi("https://news.example.org/a", own) is None


# One decision for all copies and tracks


def record(name: str, url: str, title: str = TITLE, **fields) -> EvidenceRecord:
    return EvidenceRecord(
        **{
            "id": name,
            "title": title,
            "url": url,
            "excerpt": f"Text of {name}.",
            "assessment": SourceAssessment(source_kind=SourceKind.ACADEMIC),
            "origins": [Origin.WEB],
            "research_unit_id": "unit-1",
        }
        | fields
    )


COPY = record("copy", "https://uni.example.org/fog")
OTHER = record("other", "https://uni.example.org/tides", "How tides change the work of pilots at night")


def selection(*found, admitted=(), notices=None, excluded=()) -> WorkSelection:
    chosen = WorkSelection([unit()], admitted, notices=notices, excluded=excluded)
    chosen.add_results(
        {
            "unit-1": TrackResult(
                evidence=[item for item in found if isinstance(item, EvidenceRecord)],
                leads=[item for item in found if not isinstance(item, EvidenceRecord)],
            )
        }
    )
    return chosen


@pytest.mark.parametrize("found", list(permutations([COPY, lead(), OTHER])))
def test_a_doi_of_one_copy_takes_out_all_copies(found) -> None:
    chosen = selection(*found, notices=register(fog=RETRACTED))
    [work] = chosen.exclude_retracted()
    assert work.title == TITLE and work.notice.url == "https://doi.org/10.1234/note"
    assert set(work.origins) == {Origin.WEB, Origin.PASSAGES, Origin.CATALOG}
    assert [item.id for item in chosen.works_to_read(9)] == ["other"]
    assert chosen.leads_to_open(set(), 9) == []
    assert [item.title for item in chosen.unread()] == [OTHER.title]
    assert chosen.exclude_retracted() == []


@pytest.mark.parametrize(
    ("entry", "status", "uncertain"),
    [
        (f"c\t{DAY}\t=\t", "corrected", False),
        (f"i\t{DAY}\t=\t", "reinstated", False),
        (f"e\t{DAY}\t=\tc", "expression_of_concern", True),
        ("u\t\t\tp", "unclear", True),
        (f"r\t{DAY}\t=\to", "retracted", True),
        (f"r\t{DAY}\t=\tn", "retracted", True),
    ],
)
def test_every_other_state_stays_usable_and_visible(entry, status, uncertain) -> None:
    linked = COPY.model_copy(update={"metadata": {"doi": "10.1234/fog"}})
    chosen = selection(linked, notices=register(fog=entry))
    assert chosen.exclude_retracted() == []
    [work] = chosen.works_to_read(9)
    assert work.notice and work.notice.status.value == status
    assert work.notice.uncertain is uncertain


def test_an_old_mark_on_a_page_does_not_undo_a_reinstatement() -> None:
    marked = COPY.model_copy(
        update={"notice": PublicationNotice(status="retracted", source="page")}
    )
    chosen = selection(marked, lead(), notices=register(fog=f"i\t{DAY}\t=\t"))
    assert chosen.exclude_retracted() == []
    [work] = chosen.works_to_read(9)
    assert work.notice and (work.notice.status.value, work.notice.uncertain) == ("reinstated", True)
    # Without such an entry, the mark decides.
    assert selection(marked, notices=register()).exclude_retracted()


def test_a_work_that_was_read_is_withdrawn_and_stays_out() -> None:
    chosen = selection(lead(), admitted=[COPY], notices=register(fog=RETRACTED))
    [work] = chosen.exclude_retracted()
    assert work.evidence_id == "copy" and chosen.known_works() == []
    again = selection(COPY, OTHER, notices=register(), excluded=[work])
    assert again.exclude_retracted() == []
    assert [item.id for item in again.works_to_read(9)] == ["other"]


def joint(notices, agents, model=None, **options) -> AbundanceResearchEngine:
    options.setdefault("opener", FakeOpener())
    return AbundanceResearchEngine(
        model or FakeModel(), agents, verifier=FakeVerifier(), notices=notices, **options
    )


class Known(FakeAgent):
    """Every query of a track finds the same work and one work of its own."""

    def results(self, unit) -> TrackResult:
        found = super().results(unit)
        if self.origin is Origin.WEB:
            twin = record(f"twin-{unit.id}", f"https://journal.example.org/doi/10.1234/fog?u={unit.id}")
            return TrackResult(evidence=[*found.evidence, twin])
        twin = lead(unit_id=unit.id, origins=[self.origin])
        return TrackResult(leads=[*LeadAgent.results(self, unit).leads, twin])


@pytest.mark.parametrize("origin", [Origin.CATALOG, Origin.PASSAGES, Origin.WEB])
async def test_no_track_brings_a_retracted_work_into_a_report(origin) -> None:
    agents = [Known(origin)] if origin is Origin.WEB else [Known(origin), FakeAgent()]
    model, opener = FakeModel(), FakeOpener()
    events = await collect(joint(register(fog=RETRACTED), agents, model, opener=opener))
    report = published(events)["report"]
    [work] = only(events, "evidence.excluded").data["works"]
    assert work["title"] == TITLE and work["origins"] == [origin.value]
    assert work["notice"] == {
        "status": "retracted",
        "source": "retraction_watch",
        "date": DAY,
        "url": "https://doi.org/10.1234/note",
    }
    assert report["excluded"] == [work]
    assert report["notices"] == {"available": True, "as_of": "2026-01-02"}
    assert TITLE not in str([report["evidence"], report["claims"], report["summary"]])
    assert all(item.title != TITLE for item in opener.opened)
    assert "Excluded as retracted" in report["markdown"]
    artifacts = only(events, "run.metrics").data["metrics"]["manifest"]["artifacts"]
    assert {"kind": "dataset", "name": "publication-notices", "version": "2026-01-02+test"} in artifacts


async def test_a_retraction_found_in_the_second_round_removes_findings_and_objections() -> None:
    class Late(FakeAgent):
        """The catalog only knows the DOI once the follow-up asks for the work."""

        def results(self, unit) -> TrackResult:
            if self.origin is Origin.WEB:
                found = super().results(unit)
                copy = COPY.model_copy(update={"id": "copy", "research_unit_id": unit.id})
                return TrackResult(evidence=[*found.evidence, copy])
            leads = [lead(unit_id=unit.id, origins=[self.origin])] if unit.round == 2 else []
            return TrackResult(leads=leads)

    class Objecting(FakeModel):
        async def compose_claims(self, inquiry, plan, evidence, findings, **options):
            claims = await super().compose_claims(inquiry, plan, evidence, findings, **options)
            counter = objection("copy", COPY.excerpt)
            return [claim.model_copy(update={"counter_evidence": [counter]}) for claim in claims]

    model = Objecting(gaps=[facet("Late gap")])
    agents = [Late(Origin.CATALOG), Late()]
    events = await collect(joint(register(fog=RETRACTED), agents, model))
    announced = [e.data["evidence"]["id"] for e in events if e.type == "evidence.discovered"]
    [work] = only(events, "evidence.excluded").data["works"]
    assert "copy" in announced and work["evidence_id"] == "copy"
    report = published(events)["report"]
    assert report["claims"] and "copy" not in {item["id"] for item in report["evidence"]}
    assert all(not claim["counter_evidence"] for claim in report["claims"])
    assert "Text of copy" not in str(report)


async def test_only_retracted_works_give_no_report() -> None:
    class Only(FakeAgent):
        def results(self, unit) -> TrackResult:
            return TrackResult(evidence=[record("x", "https://doi.org/10.1234/fog")])

    events = await collect(joint(register(fog=RETRACTED), [Only()]))
    assert events[-1].type == "run.failed" and "zurückgezogene" in str(events[-1].message)


async def test_a_missing_list_is_named_in_the_report_and_marks_still_count() -> None:
    marked = {"notice": PublicationNotice(status="retracted", source="page")}

    class Marked(FakeAgent):
        def results(self, unit) -> TrackResult:
            page = record(f"m-{unit.id}", f"https://uni.example.org/{unit.id}", **marked)
            return TrackResult(evidence=[*super().results(unit).evidence, page])

    report = published(await collect(joint(PublicationNotices({}), [Marked()])))["report"]
    assert report["notices"] == {"available": False} and len(report["excluded"]) == 1
    assert "could not be checked" in report["markdown"]


async def test_runs_without_a_register_keep_their_old_form() -> None:
    report = published(await collect(joint(None, [FakeAgent()]), command()))["report"]
    assert not {"excluded", "notices"} & report.keys()
    assert all("notice" not in item for item in report["evidence"])


# Reports and catalog


@pytest.mark.parametrize(
    ("status", "uncertain", "confidence", "label"),
    [
        ("corrected", False, "high", "Korrigiert"),
        ("reinstated", False, "high", "wieder eingesetzt"),
        ("expression_of_concern", False, "medium", "Expression of Concern"),
        ("unclear", True, "medium", "ohne klare Zuordnung"),
        ("retracted", True, "low", "Zurückgezogen, unsicher"),
    ],
)
def test_a_notice_is_shown_at_its_source_and_caps_the_confidence(
    status, uncertain, confidence, label
) -> None:
    notice = PublicationNotice(
        status=status, source="retraction_watch", date=DAY, uncertain=uncertain,
        url="https://doi.org/10.1234/note",
    )
    strong = SourceAssessment(
        source_kind=SourceKind.PRIMARY, credibility=Confidence.HIGH, is_primary=True
    )
    source = record("s", "https://uni.example.org/fog", assessment=strong, notice=notice)
    claim = Claim(statement="Crews moved fewer containers.", evidence_ids=["s"], confidence="high")
    draft = ResearchReport(
        inquiry_id="i", title="T", summary="S", claims=[claim], evidence=[source], confidence="high"
    )
    report = finalize_report(draft, language="de")
    assert report.claims[0].confidence.value == confidence
    assert bool(report.claims[0].uncertainty_notes) is (confidence != "high")
    assert label in report.markdown and "https://doi.org/10.1234/note" in report.markdown
    [shown] = public_report_payload(report)["evidence"]
    assert shown["notice"]["status"] == status and ("uncertain" in shown["notice"]) is uncertain


def test_the_catalog_shows_the_status_without_hiding_or_moving_a_work(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SCHOLAR_CACHE_DIR", str(tmp_path / "cache"))
    (tmp_path / "sample.jsonl").write_text("\n".join(map(json.dumps, PAPERS)))
    entries = {"10.1000/test.1": RETRACTED, "10.1000/test.2": f"c\t{DAY}\t=\t"}

    def client(notices: PublicationNotices) -> TestClient:
        app = FastAPI()
        app.include_router(scholar_router(tmp_path, notices))
        return TestClient(app)

    known = client(PublicationNotices(entries, as_of="2026-01-02", version="v"))
    blind = client(PublicationNotices({}))
    search = {"q": "protein"}
    after, before = (c.get("/api/v1/scholar/search", params=search).json() for c in (known, blind))
    assert [item["id"] for item in after["items"]] == [item["id"] for item in before["items"]]
    states = {item["id"]: item.get("notice", {}).get("status") for item in after["items"]}
    assert states == {"W1": "retracted", "W2": "corrected", "W3": None}
    assert before["notices"] == {"available": False} and not any("notice" in i for i in before["items"])
    detail = known.get("/api/v1/scholar/paper", params={"id": "W3"}).json()
    assert [item["notice"]["status"] for item in detail["references"]] == ["retracted"]
    assert detail["notices"] == known.get("/api/v1/scholar/stats").json()["notices"]
