"""Opt-in live comparison through FastAPI, with no external database or public server."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Literal

from fastapi.testclient import TestClient

from abundance_research.adapters import ModelCatalog
from abundance_research.domain import ResearchMode
from abundance_research.eval_harness import EvalCase, EvalObservation, score_observation
from abundance_research.settings import AbundanceSettings

CASE = EvalCase(
    id="coding-assistants",
    category="software-engineering",
    inquiry=(
        "Machen KI-Codeassistenten Entwickler produktiver? Vergleiche das Copilot-Experiment "
        "von Peng et al. mit der METR-Studie von 2025. Nenne die Messgrößen, die Ergebnisse "
        "und die Grenzen der Übertragbarkeit auf ein bestehendes Softwareprojekt."
    ),
    mode=ResearchMode.QUICK,
    focus_terms=["Copilot", "Peng", "METR", "2025"],
)
HYBRID_WORK = EvalCase(
    id="hybrid-work",
    category="workplace",
    inquiry=(
        "Was zeigte das randomisierte Experiment zu zwei Tagen Homeoffice bei Trip.com "
        "von Bloom, Han und Liang (Nature, 2024)? Vergleiche die Kündigungsquoten in "
        "beiden Gruppen, ordne die Leistungsbewertungen ein und erkläre die Grenzen "
        "der Übertragbarkeit. Berücksichtige Gegenbelege und nenne die Originalstudie."
    ),
    mode=ResearchMode.QUICK,
    focus_terms=["Trip.com", "Bloom", "Kündigung", "Leistungsbewertung"],
)
CASES = {case.id: case for case in (CASE, HYBRID_WORK)}
OUTPUT = Path(__file__).parent / "results"
SAMPLE = Path(__file__).resolve().parents[1] / "data/rag-sample.jsonl"


def collect(client: TestClient, alias: str, case: EvalCase = CASE) -> dict[str, Any]:
    """Collect only the public report and metrics from a full stream."""
    response = client.post(
        "/api/v1/research-runs/stream",
        json={"inquiry": case.inquiry, "model": alias, "mode": case.mode.value},
    )
    if response.status_code != 200:
        return {"error": f"http_{response.status_code}"}

    return score_stream(response.iter_lines(), case)


def score_stream(lines: Iterable[str], case: EvalCase) -> dict[str, Any]:
    """Score one completed public SSE stream against a preselected case."""
    result: dict[str, Any] = {"case": case.id, "searches": 0, "search_failures": 0}
    terminal = None
    for line in lines:
        if not line.startswith("data: "):
            continue
        event = json.loads(line[6:])
        kind = event["type"]
        data = event.get("data", {})
        if kind == "evidence.search.started":
            result["searches"] += 1
        elif kind == "evidence.search.failed":
            result["search_failures"] += 1
        elif kind == "report.completed":
            result["report"] = data["report"]
            result["evaluation"] = data["evaluation"]
        elif kind == "run.metrics":
            result["metrics"] = data["metrics"]
        elif kind == "run.failed":
            result["error"] = data.get("code", "failed")
        terminal = kind

    if terminal != "run.completed" or not {"report", "metrics"} <= result.keys():
        result.setdefault("error", "incomplete_stream")
        return result

    observation = EvalObservation(
        report=result["report"],
        evaluation=result["evaluation"],
        metrics=result["metrics"],
    )
    score = score_observation(case, observation)
    result["failed_checks"] = [
        *score.failures,
        *incomplete_reviews(result["evaluation"]),
    ]
    return result


def incomplete_reviews(evaluation: dict[str, Any]) -> list[str]:
    """Keep structural checks distinct from coverage of the two model reviews."""
    failures: list[str] = []
    for key, reviewed, total in (
        ("evidence_assessment", "assessed_count", "evidence_count"),
        ("claim_verification", "verified_pair_count", "pair_count"),
    ):
        review = evaluation.get(key)
        if (
            not isinstance(review, dict)
            or review.get("status") != "complete"
            or type(review.get(total)) is not int
            or review[total] <= 0
            or type(review.get(reviewed)) is not int
            or review[reviewed] != review[total]
        ):
            failures.append(f"incomplete_{key}")
    return failures


def provenance(result: dict[str, Any]) -> dict[str, Any]:
    """Count where the report's sources came from without exposing their content."""
    rows = [json.loads(line) for line in SAMPLE.read_text("utf-8").splitlines() if line]
    sample = {row["id"]: row for row in rows}
    report = result.get("report", {})
    cited = {
        name
        for claim in report.get("claims", [])
        for item in (claim, *claim.get("counter_evidence", []))
        for name in item.get("evidence_ids", [])
    }
    counts = {
        "with_passage": 0,
        "with_passage_cited": 0,
        "without_passage": 0,
        "without_passage_cited": 0,
        "linked": 0,
    }
    for record in report.get("evidence", []):
        # The public report locates a corpus passage but never repeats its text.
        passage = record.get("passage")
        group = "with_passage" if passage else "without_passage"
        counts[group] += 1
        counts[f"{group}_cited"] += record["id"] in cited
        if passage and (row := sample.get(passage["document_id"])):
            start, end = passage["start"], passage["end"]
            counts["linked"] += (
                type(start) is type(end) is int
                and 0 <= start < end <= len(row["text"])
                and (record["title"], record["url"]) == (row["title"], row["url"])
                and passage["text_basis"] == "paraphrase"
            )
    artifacts = result.get("metrics", {}).get("manifest", {}).get("artifacts", [])
    vectors = [
        item["version"] for item in artifacts if item["name"] == "local-corpus-vectors"
    ]
    return {**counts, "vectors": vectors[-1] if vectors else None}


def vector_version(embeddings: str) -> str:
    """Return the exact version the selected encoder will use."""
    from abundance_research.adapters.openrouter_embeddings import SPACE
    from abundance_research.adapters.passage_vectors import VERSION

    return SPACE.version if embeddings == "openrouter" else VERSION


def vectors_available(settings: AbundanceSettings) -> bool:
    """Verify the sample cache before spending tokens on planning."""
    from abundance_research.adapters.local_corpus import LocalCorpusEvidenceSource
    from abundance_research.bootstrap import build_evidence_sources

    for source in build_evidence_sources(settings, os.environ):
        if isinstance(source, LocalCorpusEvidenceSource):
            return source.vector_version() == vector_version(settings.rag_embeddings)
    return False


def vectors_confirmed(counts: dict[str, Any], embeddings: str) -> bool:
    """Require the requested encoder and a cited passage in the finished report."""
    return (
        counts["vectors"] == vector_version(embeddings)
        and counts["with_passage_cited"] > 0
    )


def main() -> int:
    """Require a deliberate live opt-in and keep credentials out of output."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="Allow billable model and search calls"
    )
    parser.add_argument(
        "--models",
        nargs="+",
        choices=ModelCatalog.aliases(),
        help="Web compares two models by default. Local and hybrid need exactly one.",
    )
    parser.add_argument("--case", choices=CASES, default=CASE.id)
    parser.add_argument(
        "--retrieval-mode", choices=("web", "local", "hybrid"), default="web"
    )
    parser.add_argument(
        "--embeddings",
        choices=("local", "openrouter"),
        help="Encoder for local or hybrid retrieval (default: local)",
    )
    parser.add_argument(
        "--require-vectors",
        action="store_true",
        help="Fail unless the requested vectors were active and a passage was cited",
    )
    args = parser.parse_args()
    case = CASES[args.case]
    if not args.live:
        parser.error("Pass --live to allow paid API requests.")
    web_only = args.retrieval_mode == "web"
    if web_only and (args.embeddings or args.require_vectors):
        parser.error(
            "--embeddings and --require-vectors need local or hybrid retrieval."
        )
    defaults = [ModelCatalog.DEFAULT_ALIAS, "gemini-3.8-flash"] if web_only else []
    models = list(dict.fromkeys(args.models or defaults))
    if not web_only and len(models) != 1:
        parser.error("Local and hybrid retrieval need exactly one model in --models.")
    embeddings: Literal["local", "openrouter"] = args.embeddings or "local"
    # Import the server only after the explicit opt-in. Its entry point loads .env.
    from backend_server import create_app

    if args.retrieval_mode == "local":
        if not os.getenv("OPENROUTER_API_KEY"):
            parser.error("Configure OpenRouter in backend/.env first.")
    elif not all(os.getenv(name) for name in ("OPENROUTER_API_KEY", "TAVILY_API_KEY")):
        parser.error("Configure OpenRouter and Tavily in backend/.env first.")

    OUTPUT.mkdir(exist_ok=True)
    failed = False
    # Use the normal provider adapters and an isolated in-memory repository.
    settings = AbundanceSettings(deployment_environment="test")
    if not web_only:
        # Always the bundled notes, and no hidden extra provider calls.
        settings = AbundanceSettings(
            deployment_environment="test",
            retrieval_mode=args.retrieval_mode,
            rag_corpus=SAMPLE,
            rag_embeddings=embeddings,
            provider_max_retries=0,
            verification_schema_retries=0,
        )
    if args.require_vectors and not vectors_available(settings):
        parser.error(
            "Build matching passage vectors first. No model or search call was made."
        )
    app = create_app(settings=settings)
    logging.disable(logging.CRITICAL)
    with TestClient(app) as client:
        for model in models:
            sys.stdout.write(f"Starting {model}\n")
            sys.stdout.flush()
            result = collect(client, model, case)
            prefix = "" if case.id == CASE.id else f"{case.id}-"
            if not web_only:
                prefix = f"{args.retrieval_mode}-{embeddings}-{case.id}-"
            destination = OUTPUT / f"live-{prefix}{model}.json"
            destination.write_text(
                json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            metrics = result.get("metrics", {})
            summary = {
                "case": case.id,
                "model": model,
                "duration_ms": metrics.get("duration_ms"),
                "usage": metrics.get("usage"),
                "error": result.get("error"),
                "searches": result.get("searches"),
                "search_failures": result.get("search_failures"),
                "failed_checks": result.get("failed_checks"),
                "evaluation": result.get("evaluation"),
            }
            if not web_only:
                counts = provenance(result)
                summary |= {
                    "retrieval_mode": args.retrieval_mode,
                    "embeddings": embeddings,
                    "embedding_usage": metrics.get("embedding_usage"),
                    "provenance": counts,
                }
                failed |= counts["linked"] != counts["with_passage"]
                if args.require_vectors:
                    summary["vectors_confirmed"] = vectors_confirmed(counts, embeddings)
                    failed |= not summary["vectors_confirmed"]
            sys.stdout.write(json.dumps(summary) + "\n")
            sys.stdout.flush()
            failed |= bool(
                result.get("error")
                or result.get("failed_checks")
                or result.get("search_failures")
            )
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
