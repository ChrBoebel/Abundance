"""Bind synthesis to admitted records before any optional shadow verification."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from itertools import combinations
from urllib.parse import unquote, urlsplit

from abundance_research.application.evidence_assessment import evidence_content_sha256
from abundance_research.application.measurements import measurement_cautions
from abundance_research.domain import (
    Claim,
    Confidence,
    CounterEvidence,
    EvidenceRecord,
    ResearchReport,
)

_NO_SUPPORT = "No admitted evidence directly supports this claim."
_ARXIV_WORK = re.compile(
    r"(?:(?:abs|pdf|html)/|10\.48550/arxiv\.)"
    r"(?P<work>\d{4}\.\d{4,5}|[a-z][a-z.-]*/\d{7})(?:v\d+)?(?:\.pdf)?/?",
    re.ASCII,
)
_NATURE_ARTICLE = re.compile(
    r"/articles/(?P<work>s\d{5}-\d{3}-\d{5}-[0-9x])(?:\.pdf)?/?", re.ASCII
)
_NBER_PAPER = re.compile(r"/papers/(?P<work>w\d{4,5})/?", re.ASCII)
_NBER_PDF = re.compile(
    r"/system/files/working_papers/(?P<work>w\d{4,5})/"
    r"(?:(?P=work)|revisions/(?P=work)\.rev\d+)\.pdf",
    re.ASCII,
)


def _references(ids: list[str], records: dict[str, EvidenceRecord]) -> list[str]:
    return list(dict.fromkeys(ref for ref in ids if ref in records))


def _usable(record: EvidenceRecord) -> bool:
    # Only admission-time signals are available here. Search intent and
    # optional semantic assessments must never decide a claim's confidence.
    quality = record.assessment
    return Confidence.LOW not in (quality.credibility, quality.relevance)


def _publication_id(record: EvidenceRecord) -> str | None:
    """Group explicit resolver links and versions without changing their citations."""
    host = record.source_host
    if host not in {
        "arxiv.org",
        "export.arxiv.org",
        "ar5iv.labs.arxiv.org",
        "doi.org",
        "dx.doi.org",
        "nature.com",
        "nber.org",
    }:
        return None
    path = unquote(urlsplit(record.url).path)
    if host == "nature.com":
        match = _NATURE_ARTICLE.fullmatch(path)
        return "10.1038/" + match["work"] if match else None
    if host == "nber.org":
        match = _NBER_PAPER.fullmatch(path) or _NBER_PDF.fullmatch(path)
        return "10.3386/" + match["work"] if match else None
    path = path.lstrip("/").casefold()
    if host in {"doi.org", "dx.doi.org"} and not path.startswith("10.48550/arxiv."):
        return path if re.fullmatch(r"10\.[0-9]{4,9}/\S+", path) else None
    match = _ARXIV_WORK.fullmatch(path)
    return "arxiv:" + match["work"] if match else None


def _specific_title(record: EvidenceRecord) -> str | None:
    """Use only substantial exact titles as an additional copy signal."""
    title = unicodedata.normalize("NFC", record.title.casefold())
    title = re.sub(r"^\s*\[(?:pdf|\d{4}\.\d{4,5}(?:v\d+)?)\]", "", title)
    terms = re.findall(r"\w+", title)
    return " ".join(terms) if len(terms) >= 6 else None


def _has_corroboration(records: list[EvidenceRecord]) -> bool:
    # A primary document may be the only source for its own results. For
    # other records require a pair that passes every diversity test together.
    if any(
        record.assessment.is_primary
        and record.assessment.credibility is Confidence.HIGH
        for record in records
    ):
        return True
    fingerprints = [
        (
            r.source_host,
            evidence_content_sha256(r),
            _publication_id(r),
            _specific_title(r),
        )
        for r in records
        if r.source_host
    ]
    return any(
        host_a != host_b
        and text_a != text_b
        and (work_a is None or work_a != work_b)
        and (title_a is None or title_a != title_b)
        for (host_a, text_a, work_a, title_a), (
            host_b,
            text_b,
            work_b,
            title_b,
        ) in combinations(fingerprints, 2)
    )


def _bind_claim(
    claim: Claim, records: dict[str, EvidenceRecord], german: bool
) -> Claim:
    ids = _references(claim.evidence_ids, records)
    # The OpenRouter adapter may already have supplied the English default.
    notes = [
        note.strip()
        for note in claim.uncertainty_notes
        if note.strip() and note != _NO_SUPPORT
    ]
    counters: list[CounterEvidence] = []
    for counter in claim.counter_evidence:
        summary = counter.summary.strip()
        if not summary:
            continue
        refs = _references(counter.evidence_ids, records)
        if refs:
            counters.append(
                counter.model_copy(update={"summary": summary, "evidence_ids": refs})
            )
        else:
            prefix = "Einwand ohne Quellenbeleg" if german else "Uncited objection"
            notes.append(f"{prefix} — {summary}")

    cited = [records[ref] for ref in ids]
    usable = [record for record in cited if _usable(record)]
    confidence = claim.confidence
    if not ids:
        confidence = Confidence.LOW
        notes.append(
            "Für diese Aussage fehlt ein Quellenbeleg." if german else _NO_SUPPORT
        )
    elif not usable:
        confidence = Confidence.LOW
        notes.append(
            "Alle zitierten Quellen haben eine geringe Relevanz oder Glaubwürdigkeit."
            if german
            else "All cited sources have low relevance or credibility."
        )
    elif confidence is Confidence.HIGH:
        if any(counter.impact is Confidence.HIGH for counter in counters):
            confidence = Confidence.MEDIUM
            notes.append(
                "Ein gewichtiger Gegenbeleg schränkt die Aussage ein."
                if german
                else "A material counterargument limits confidence in this claim."
            )
        elif not _has_corroboration(
            [record for record in usable if record.text_basis != "paraphrase"]
        ):
            confidence = Confidence.MEDIUM
            notes.append(
                "Eine belastbare Primärquelle oder eine weitere eigenständige Quelle fehlt."
                if german
                else "A credible primary source or distinct corroborating source is missing."
            )

    if any(record.text_basis == "paraphrase" for record in cited):
        notes.append(
            "Mindestens ein Beleg ist eine redaktionelle Paraphrase, kein Wortlaut der verlinkten Quelle."
            if german
            else "At least one citation is an editorial paraphrase, not the wording of the linked source."
        )

    if cited:
        cautions = measurement_cautions(
            claim.statement,
            [record.excerpt for record in cited],
            german=german,
            check_original=not any(record.assessment.is_primary for record in usable),
        )
        notes.extend(cautions)
        # A concrete measurement warning conflicts with an unqualified high
        # rating. This is independent of the later shadow verifier.
        if cautions and confidence is Confidence.HIGH:
            confidence = Confidence.MEDIUM

    return claim.model_copy(
        update={
            "evidence_ids": ids,
            "counter_evidence": counters,
            "confidence": confidence,
            "uncertainty_notes": list(dict.fromkeys(notes)),
        }
    )


def enforce_report_contract(
    report: ResearchReport,
    *,
    inquiry_id: str,
    evidence: Sequence[EvidenceRecord],
    language: str = "en",
) -> ResearchReport:
    """Bind references and cap confidence without ever promoting a draft."""
    german = language.casefold().split("-")[0] == "de"
    records = {record.id: record for record in evidence}
    claims = [
        _bind_claim(claim, records, german)
        for claim in report.claims
        if claim.statement.strip()
    ]
    # A mixed report can remain useful, but high confidence requires all its
    # individual claims to qualify. An empty or entirely weak report stays low.
    confidence = report.confidence
    if all(claim.confidence is Confidence.LOW for claim in claims):
        confidence = Confidence.LOW
    elif confidence is Confidence.HIGH and any(
        c.confidence is not Confidence.HIGH for c in claims
    ):
        confidence = Confidence.MEDIUM

    summary = report.summary
    if not any(_usable(records[ref]) for claim in claims for ref in claim.evidence_ids):
        summary = (
            "Für die Kernaussagen fehlen belastbare Quellenbelege. Die Frage bleibt offen."
            if german
            else "The findings lack reliable supporting citations. The question remains open."
        )
    return report.model_copy(
        update={
            "inquiry_id": inquiry_id,
            "claims": claims,
            "evidence": list(evidence),
            "summary": summary,
            "confidence": confidence,
            "markdown": "",
        }
    )
