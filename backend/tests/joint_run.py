"""One small, consistent result of a joint live run for tests of the evidence tools."""

from copy import deepcopy
from typing import Any

from abundance_research.adapters.openrouter_embeddings import SPACE
from abundance_research.adapters.passage_vectors import VERSION

PRIVATE = "PRIVATE"
START = "2026-12-24T10:00:00+00:00"
USAGE = {
    "input_tokens": 100,
    "output_tokens": 20,
    "total_tokens": 120,
    "model_calls": 9,
    "priced_calls": 9,
    "cost_usd": 0.02,
}


def _source(number: int, title: str, url: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": f"evidence-{PRIVATE}-{number}",
        "title": title,
        "url": url,
        "relation": "supports",
        "source_kind": "academic",
        "is_primary": True,
        "published_at": None,
        "origins": ["web"],
        "cited": True,
        "used": True,
        "secondary": False,
        **fields,
    }


def unchecked_result() -> dict[str, Any]:
    """Return the same run with claim verification switched off."""
    result = joint_result()
    del result["claim_checks"]
    for claim in result["report"]["claims"]:
        for item in (claim, *claim["counter_evidence"]):
            item["verdict"] = "not_checked"
    for source in result["report"]["evidence"]:
        source["used"] = False
    summary = result["evaluation"]["claim_verification"]
    summary |= {
        "status": "disabled",
        "verified_claim_count": 0,
        "verified_pair_count": 0,
        "supported_claim_count": 0,
        "unverifiable_claim_count": 3,
        "not_checked_claim_count": 3,
    }
    return result


def joint_result() -> dict[str, Any]:
    """Return a run with four works, three confirmed claims and all three tracks."""
    evidence = [
        _source(
            1,
            "The Impact of AI on Developer Productivity: Evidence from GitHub Copilot",
            "https://arxiv.org/abs/2302.06590",
            origins=["passages", "catalog"],
            passage={
                "text_basis": "paraphrase",
                "document_id": "note-peng-2023",
                "start": 0,
                "end": 40,
            },
        ),
        _source(2, "Second", "https://example.org/two?page=2&access_token=PRIVATE#x"),
        _source(3, "Third", "https://user:PRIVATE@example.org/three"),
        _source(4, "Fourth", "https://example.org/four", used=False, secondary=True),
    ]
    ids = [item["id"] for item in evidence]
    claims = [
        {
            "id": f"claim-{PRIVATE}-{number}",
            "statement": f"Statement {number}",
            "evidence_ids": cited,
            "counter_evidence": counter,
            "confidence": "medium",
            "uncertainty_notes": [PRIVATE],
            "verdict": "supports",
        }
        for number, (cited, counter) in enumerate(
            [
                ([ids[0]], []),
                ([ids[1], ids[3]], []),
                (
                    [ids[2]],
                    [
                        {
                            "summary": PRIVATE,
                            "evidence_ids": [ids[1]],
                            "impact": "low",
                            "verdict": "supports",
                        }
                    ],
                ),
            ],
            1,
        )
    ]
    verdicts = ["supports", "supports", "insufficient", "supports"]
    pairs = [(claim["id"], key) for claim in claims for key in claim["evidence_ids"]]
    origins = ("catalog", "passages", "web")
    return deepcopy(
        {
            "case": "hybrid-work",
            "searches": 3,
            "search_failures": 0,
            "failed_checks": [],
            "setup": {"scope": {"catalog": 1000, "abstracts": 500, "notes": 16}},
            "report": {
                "inquiry_id": PRIVATE,
                "title": PRIVATE,
                "summary": PRIVATE,
                "markdown": PRIVATE,
                "claims": claims,
                "evidence": evidence,
                "open_questions": [],
                "tracks": [
                    {
                        "origin": origin,
                        "status": "ok",
                        "query_count": 1,
                        "hit_count": 4,
                        "opened_count": int(origin == "catalog"),
                        "cited_count": 2,
                        "used_count": 1,
                    }
                    for origin in origins
                ],
            },
            "evaluation": {
                "total_claims": 3,
                "total_sources": 4,
                "claim_evidence_coverage": 1.0,
                "challenged_claim_ratio": 0.33,
                "primary_source_ratio": 1.0,
                "broken_evidence_links": 0,
                "open_question_count": 0,
                "evidence_assessment": {
                    "status": "complete",
                    "assessed_count": 4,
                    "evidence_count": 4,
                    "failure_code": None,
                },
                "claim_verification": {
                    "status": "complete",
                    "claim_count": 3,
                    "verified_claim_count": 3,
                    "pair_count": 4,
                    "verified_pair_count": 4,
                    "supported_claim_count": 3,
                    "contradicted_claim_count": 0,
                    "insufficient_claim_count": 0,
                    "unverifiable_claim_count": 0,
                    "not_checked_claim_count": 0,
                    "failure_code": None,
                },
            },
            "claim_checks": [
                {
                    "claim_id": claim,
                    "evidence_id": key,
                    "verdict": verdict,
                    "has_exact_quote": True,
                }
                for (claim, key), verdict in zip(pairs, verdicts, strict=True)
            ],
            "metrics": {
                "duration_ms": 90000,
                "event_count": 30,
                "evidence_count": 4,
                "claim_count": 3,
                "model": "deepseek-v4.1-flash-1214",
                "mode": "quick",
                "usage": USAGE,
                "embedding_usage": {**dict.fromkeys(USAGE, 1), "cost_usd": 0.00001},
                "web_usage": {
                    "search_calls": 1,
                    "extract_calls": 1,
                    "fallback_searches": 0,
                    "failed_calls": 0,
                    "urls_requested": 1,
                    "urls_extracted": 1,
                    "credits": 2.5,
                    "unreported_calls": 1,
                },
                "operations": [
                    {
                        "span_id": PRIVATE,
                        "operation": name,
                        "model": model,
                        "started_at": f"2026-12-24T10:00:0{second}.500000+00:00",
                        "duration_ms": 900,
                        "outcome": "succeeded",
                        "failure_code": PRIVATE,
                    }
                    for second, (name, model) in enumerate(
                        [
                            ("plan.create", "deepseek-v4.1-flash-1214"),
                            ("evidence.search", None),
                            ("evidence.open", None),
                            ("claim.verify", "deepseek-v4-flash"),
                            ("report.write", "deepseek-v4.1-flash-1214"),
                        ]
                    )
                ],
                "manifest": {
                    "run_id": PRIVATE,
                    "graph_version": "research-graph-v14",
                    "started_at": START,
                    "artifacts": [
                        {"name": "local-corpus-vectors", "version": SPACE.version},
                        {"name": "local-corpus-vectors-2", "version": VERSION},
                    ],
                },
            },
            "trace": {
                "searches": [
                    {
                        "origin": origin,
                        "round": 1,
                        "relation": "supports",
                        "query": "hybrid work trial",
                        "hits": 4,
                        "leads": 2,
                        "failed": False,
                    }
                    for origin in origins
                ],
                "rounds": [{"round": 1, "leads": 4, "opened": 1, "gaps": 1, "followUps": 0}],
            },
        }
    )
