"""Opt-in live comparison through FastAPI, with no external database or public server."""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, Literal

from fastapi.testclient import TestClient
from pydantic import SecretStr

from abundance_research.adapters import ModelCatalog
from abundance_research.application.works import WorkIndex, work_key
from abundance_research.domain import Origin, ResearchMode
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
# The bundled notes cover the studies of the first two cases, but none on this topic.
CLASS_SIZE = EvalCase(
    id="class-size",
    category="education",
    inquiry=(
        "Was zeigte das randomisierte Tennessee-STAR-Experiment zu Klassengröße und "
        "Schulleistungen? Vergleiche die Auswertung von Krueger (1999) mit der Kritik von "
        "Hanushek (1999), nenne Zuteilung, Messgrößen und Ergebnisse und erkläre die "
        "Grenzen der Übertragbarkeit. Berücksichtige auch Studien, die keinen Effekt "
        "kleinerer Klassen fanden."
    ),
    mode=ResearchMode.QUICK,
    focus_terms=["STAR", "Krueger", "Hanushek", "Klassen"],
)
CASES = {case.id: case for case in (CASE, HYBRID_WORK, CLASS_SIZE)}
OUTPUT = Path(__file__).parent / "results"
SAMPLE = Path(__file__).resolve().parents[1] / "data/rag-sample.jsonl"
# The only license that lets passage text leave the machine (ADR 0005).
RELEASED = "original-note"
CHECK_FIELDS = ("claim_id", "evidence_id", "verdict", "has_exact_quote")
# Acceptance for one joint run on a fixed question (ADR 0005).
MIN_CHECKED_PAIRS = 0.9
MIN_CONFIRMED = 3
MIN_WORKS = 3
MIN_USED_WORKS = 0.5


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
    trace = JointTrace()
    terminal = None
    for line in lines:
        if not line.startswith("data: "):
            continue
        event = json.loads(line[6:])
        kind = event["type"]
        data = event.get("data", {})
        trace.add(kind, data)
        if kind == "evidence.search.started":
            result["searches"] += 1
        elif kind == "evidence.search.failed":
            result["search_failures"] += 1
        elif kind == "report.completed":
            result["report"] = data["report"]
            result["evaluation"] = data["evaluation"]
            leaked = drop_quotes(result["report"])
            if isinstance(checks := data.get("claim_checks"), list):
                result["claim_checks"] = [
                    {key: row.get(key) for key in CHECK_FIELDS} for row in checks
                ]
        elif kind == "run.metrics":
            result["metrics"] = data["metrics"]
        elif kind == "run.failed":
            result["error"] = data.get("code", "failed")
        terminal = kind

    if trace.searches:
        result["trace"] = trace.payload()
    if terminal != "run.completed" or not {"report", "metrics"} <= result.keys():
        result.setdefault("error", "incomplete_stream")
        return result

    observation = EvalObservation(
        report=result["report"],
        evaluation=result["evaluation"],
        metrics=result["metrics"],
    )
    score = score_observation(case, observation)
    joint = "tracks" in result["report"]
    result["failed_checks"] = [
        *score.failures,
        *(acceptance_failures(result) if joint else incomplete_reviews(result["evaluation"])),
        *(["private_quotes_exposed"] if leaked else []),
    ]
    return result


# Counts of the synthesis for this comparison only. `record_run` does not publish them.
SYNTHESIS = (
    "finding_count",
    "withheld_finding_count",
    "unassigned_finding_count",
    "weakened_finding_count",
)
DROPPED = ("invalid_range", "unusable_quote", "not_reported", "over_limit")
SECOND_READING = ("open_points", "added", "replaced", "failed")
COVERAGE = (
    "facet",
    "round",
    "challenge",
    "works",
    "findings",
    "own_results",
    "subgroup_results",
    "reported_results",
    "limits",
    "unit_issues",
)


class JointTrace:
    """Keep counts and queries of the search tracks, but no text and no internal IDs."""

    def __init__(self) -> None:
        """Start without searches or rounds."""
        self.searches: dict[str, dict[str, Any]] = {}
        self.rounds: dict[int, dict[str, int]] = {}
        self.synthesis: dict[str, Any] = {}

    def add(self, kind: str, data: dict[str, Any]) -> None:
        """Read one event. Events from before the joint search have no origin."""
        if kind == "evidence.search.started" and data.get("origin"):
            self.searches[data["unit_id"]] = {
                **{key: data[key] for key in ("origin", "round", "relation", "query")},
                "hits": 0,
                "leads": 0,
                "failed": True,  # Until the search reports its result.
            }
        elif kind == "evidence.search.completed" and data.get("unit_id") in self.searches:
            self.searches[data["unit_id"]].update(
                hits=data["hit_count"], leads=data["lead_count"], failed=False
            )
        elif kind == "evidence.opening.completed":
            self._round(data).update(leads=data["lead_count"], opened=data["opened_count"])
        elif kind == "review.completed":
            row = self._round(data)
            row["followUps"] = data["follow_up_count"]
            # A failed review has no count, and a skipped one has neither field.
            for source, target in (("gap_count", "gaps"), ("gap_review_failed", "gapReviewFailed")):
                if data.get(source) is not None:
                    row[target] = data[source]
        elif kind == "synthesis.started":
            self.synthesis = synthesis_counts(data)

    def _round(self, data: dict[str, Any]) -> dict[str, int]:
        empty = {"leads": 0, "opened": 0, "followUps": 0}
        return self.rounds.setdefault(data["round"], empty)

    def payload(self) -> dict[str, Any]:
        """Return searches in start order and rounds in ascending order."""
        return {
            "searches": list(self.searches.values()),
            "rounds": [{"round": key, **self.rounds[key]} for key in sorted(self.rounds)],
            **({"synthesis": self.synthesis} if self.synthesis else {}),
        }


def _counts(value: object, keys: Sequence[str]) -> dict[str, int]:
    """Copy named counts and leave out everything else."""
    row = value if isinstance(value, dict) else {}
    return {key: row[key] for key in keys if type(row.get(key)) is int and row[key] >= 0}


def second_reading(value: dict[str, Any]) -> dict[str, int] | None:
    """Copy the counts of a second reading, or nothing if a known one is unreadable."""
    counts = _counts(value, SECOND_READING)
    complete = len(counts) == sum(key in value for key in SECOND_READING)
    return counts if complete and {"open_points", "failed"} <= counts.keys() else None


def synthesis_counts(data: dict[str, Any]) -> dict[str, Any]:
    """Copy the agreed counts. A list or group with an unreadable part stays missing."""
    result: dict[str, Any] = _counts(data, SYNTHESIS)
    dropped, coverage = data.get("dropped_findings"), data.get("coverage")
    if isinstance(dropped, dict) and len(reasons := _counts(dropped, DROPPED)) == len(dropped):
        result["dropped_findings"] = reasons
    second = data.get("second_reading")
    # A failed reading has no result, so the counts of its findings stay missing.
    if isinstance(second, dict) and (counts := second_reading(second)):
        result["second_reading"] = counts
    if isinstance(coverage, list):
        rows = [_counts(row, COVERAGE) for row in coverage]
        if all(len(row) == len(COVERAGE) for row in rows):
            result["coverage"] = rows
    return result


def drop_quotes(report: dict[str, Any]) -> bool:
    """Remove private quotes that a faulty server sent and tell whether there were any."""
    items = [
        item
        for claim in report.get("claims", [])
        for item in (claim, *claim.get("counter_evidence", []))
    ]
    return any([item.pop("quotes", None) is not None for item in items])


def acceptance_failures(result: dict[str, Any]) -> list[str]:
    """Check the criteria of ADR 0005 that a single run can prove.

    Without verification nothing is confirmed. Then every claim must say so.
    """
    report = result["report"]
    review = result["evaluation"].get("claim_verification") or {}
    pairs, checked = review.get("pair_count", 0), review.get("verified_pair_count", 0)
    confirmed = [item for item in report["claims"] if item.get("verdict") == "supports"]
    supporting = {
        (row["claim_id"], row["evidence_id"])
        for row in result.get("claim_checks", [])
        if row["verdict"] == "supports" and row["has_exact_quote"] is True
    }
    index = WorkIndex()
    works = {
        item["id"]: index.resolve(
            work_key(url=item["url"], title=item["title"]),
            url=item["url"],
            title=item["title"],
        )
        for item in report["evidence"]
    }
    cited = {
        works[name]
        for claim in confirmed
        for name in claim["evidence_ids"]
        if (claim["id"], name) in supporting and name in works
    }
    duplicate = ["duplicate_work"] if len(set(works.values())) < len(works) else []
    if review.get("status") == "disabled":
        return [*(["unchecked_claim_not_marked"] if not all_unchecked(result) else []), *duplicate]
    bound = {claim for claim, _ in supporting}
    used = sum(item.get("used") is True for item in report["evidence"])
    problems = {
        "missing_claim_checks": "claim_checks" not in result,
        "too_few_checked_pairs": not pairs or checked / pairs < MIN_CHECKED_PAIRS,
        "unbound_confirmed_claim": any(item["id"] not in bound for item in confirmed),
        "too_few_confirmed_claims": len(confirmed) < MIN_CONFIRMED,
        "too_few_supporting_works": len(cited) < MIN_WORKS,
        "too_few_used_works": not works or used / len(works) < MIN_USED_WORKS,
    }
    return [*(name for name, failed in problems.items() if failed), *duplicate]


def all_unchecked(result: dict[str, Any]) -> bool:
    """Confirm that a run without verification presents nothing as checked."""
    return not result.get("claim_checks") and all(
        item.get("verdict") == "not_checked"
        for claim in result["report"]["claims"]
        for item in (claim, *claim.get("counter_evidence", []))
    )


def track_failures(result: dict[str, Any], *, strict: bool) -> list[str]:
    """Require a row for every track and at least one original opened from a lead."""
    tracks = result["report"].get("tracks", [])
    # `opened_count` of a track also counts pages that the web search returned.
    rounds = result.get("trace", {}).get("rounds", [])
    problems = {
        "missing_track": {row["origin"] for row in tracks} != {item.value for item in Origin},
        "no_opened_original": not any(row["opened"] for row in rounds),
        "unavailable_track": strict and any(row["status"] == "unavailable" for row in tracks),
    }
    return [name for name, failed in problems.items() if failed]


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
    # A later entry replaces an earlier one after a fallback to word search.
    versions = {item["name"]: item["version"] for item in artifacts}
    return {
        **counts,
        "vectors": versions.get("local-corpus-vectors"),
        "corpus_vectors": versions.get("local-corpus-vectors-2"),
    }


def vector_version(embeddings: str) -> str:
    """Return the exact version the selected encoder will use."""
    from abundance_research.adapters.openrouter_embeddings import SPACE
    from abundance_research.adapters.passage_vectors import VERSION

    return SPACE.version if embeddings == "openrouter" else VERSION


def expected_vectors(embeddings: str, corpus: Path | None) -> list[str]:
    """List the notes first. The additional corpus always uses the local model."""
    return [vector_version(embeddings), *([vector_version("local")] if corpus else [])]


def vectors_available(settings: AbundanceSettings) -> bool:
    """Verify the cached vectors of every corpus before spending tokens on planning."""
    from abundance_research import bootstrap

    versions = bootstrap.build_passages(settings, os.environ).vector_versions()
    return versions == expected_vectors(settings.rag_embeddings, settings.rag_corpus)


def vectors_confirmed(counts: dict[str, Any], embeddings: str, corpus: Path | None) -> bool:
    """Require the requested encoders and a cited passage in the finished report."""
    versions = [counts["vectors"], *([counts["corpus_vectors"]] if corpus else [])]
    return versions == expected_vectors(embeddings, corpus) and counts["with_passage_cited"] > 0


def corpus_size(path: Path) -> dict[str, int]:
    """Count searchable documents. A text that only repeats its title is not indexed."""
    counts = {"notes": 0, "abstracts": 0}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                row = json.loads(line)
                if row["text"].split() != row["title"].split():
                    counts["notes" if row["license"] == RELEASED else "abstracts"] += 1
    return counts


def catalog_size(client: TestClient) -> int:
    """Ask the running server for its catalog, which it shares with the research run."""
    response = client.get("/api/v1/scholar/stats")
    return int(response.json()["size"]) if response.status_code == 200 else 0


def destination(name: str) -> Path:
    """Never overwrite the result of an earlier paid run."""
    path = OUTPUT / f"live-{name}.json"
    number = 2
    while path.exists():
        path = OUTPUT / f"live-{name}-{number}.json"
        number += 1
    return path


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
        help="Encoder for the bundled notes (default: local)",
    )
    parser.add_argument(
        "--corpus",
        type=Path,
        help="Additional JSONL corpus, for example abstracts. It uses local vectors "
        "and gives leads only. The bundled notes are always searched.",
    )
    parser.add_argument(
        "--verify-claims",
        action="store_true",
        help="Check every claim against its sources. Without it, all claims are "
        "reported as not checked.",
    )
    parser.add_argument(
        "--require-vectors",
        action="store_true",
        help="Fail unless all requested vectors and tracks were active and a passage was cited",
    )
    parser.add_argument(
        "--no-retries",
        action="store_true",
        help="Do not repeat refused model calls in web mode, as in the other modes",
    )
    args = parser.parse_args()
    case = CASES[args.case]
    if not args.live:
        parser.error("Pass --live to allow paid API requests.")
    web_only = args.retrieval_mode == "web"
    if web_only and (args.embeddings or args.require_vectors or args.corpus):
        parser.error(
            "--embeddings, --corpus and --require-vectors need local or hybrid retrieval."
        )
    if args.corpus and not args.corpus.is_file():
        parser.error("The file in --corpus does not exist.")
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
    # Use the normal provider adapters and an isolated in-memory repository. The
    # server returns the checked pairs only to a client with this one-time token.
    token = secrets.token_hex(32)
    options: dict[str, Any] = {
        "deployment_environment": "test",
        "retrieval_mode": args.retrieval_mode,
        "claim_verification_mode": "on" if args.verify_claims else "off",
        "internal_api_token": SecretStr(token),
    }
    if not web_only:
        # No hidden extra provider calls.
        options |= {
            "rag_corpus": args.corpus,
            "rag_embeddings": embeddings,
            "provider_max_retries": 0,
        }
    elif args.no_retries:
        options["provider_max_retries"] = 0
    settings = AbundanceSettings(**options)
    if args.require_vectors and not vectors_available(settings):
        parser.error(
            "Build matching passage vectors first. No model or search call was made."
        )
    app = create_app(settings=settings)
    logging.disable(logging.CRITICAL)
    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:
        setup: dict[str, Any] = {
            "retrieval_mode": args.retrieval_mode,
            "claim_verification_mode": settings.claim_verification_mode,
        }
        if web_only and args.no_retries:
            setup["provider_max_retries"] = 0
        if not web_only:
            extra = corpus_size(args.corpus) if args.corpus else {"notes": 0, "abstracts": 0}
            scope = {"catalog": catalog_size(client), **extra}
            scope["notes"] += corpus_size(SAMPLE)["notes"]
            setup |= {"embeddings": embeddings, "scope": scope}
            if args.require_vectors and not scope["catalog"]:
                parser.error("Build the catalog first. No model or search call was made.")
        for model in models:
            sys.stdout.write(f"Starting {model}\n")
            sys.stdout.flush()
            result = {**collect(client, model, case), "setup": setup}
            if args.retrieval_mode == "hybrid" and "report" in result:
                result.setdefault("failed_checks", []).extend(
                    track_failures(result, strict=args.require_vectors)
                )
            prefix = "" if case.id == CASE.id else f"{case.id}-"
            if not web_only:
                prefix = f"{args.retrieval_mode}-{embeddings}-{case.id}-"
            path = destination(f"{prefix}{model}")
            path.write_text(
                json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            metrics = result.get("metrics", {})
            summary = {
                "case": case.id,
                "model": model,
                "file": path.name,
                "setup": setup,
                "duration_ms": metrics.get("duration_ms"),
                "usage": metrics.get("usage"),
                "web_usage": metrics.get("web_usage"),
                "error": result.get("error"),
                "searches": result.get("searches"),
                "search_failures": result.get("search_failures"),
                "failed_checks": result.get("failed_checks"),
                "evaluation": result.get("evaluation"),
            }
            if not web_only:
                counts = provenance(result)
                summary |= {
                    "tracks": result.get("report", {}).get("tracks"),
                    "embedding_usage": metrics.get("embedding_usage"),
                    "provenance": counts,
                }
                failed |= counts["linked"] != counts["with_passage"]
                if args.require_vectors:
                    summary["vectors_confirmed"] = vectors_confirmed(
                        counts, embeddings, args.corpus
                    )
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
