"""Opt-in live comparison through FastAPI, with no external database or public server."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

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
        content=result["report"]["markdown"],
        evaluation=result["evaluation"],
        metrics=result["metrics"],
    )
    score = score_observation(case, observation)
    result["failed_checks"] = score.failures
    return result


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
        default=[ModelCatalog.DEFAULT_ALIAS, "gemini-3.8-flash"],
    )
    parser.add_argument("--case", choices=CASES, default=CASE.id)
    args = parser.parse_args()
    case = CASES[args.case]
    if not args.live:
        parser.error("Pass --live to allow paid API requests.")
    # Import the server only after the explicit opt-in. Its entry point loads .env.
    from backend_server import create_app

    if not all(os.getenv(name) for name in ("OPENROUTER_API_KEY", "TAVILY_API_KEY")):
        parser.error("Configure OpenRouter and Tavily in backend/.env first.")

    OUTPUT.mkdir(exist_ok=True)
    failed = False
    # Use the normal provider adapters and an isolated in-memory repository.
    app = create_app(settings=AbundanceSettings(deployment_environment="test"))
    logging.disable(logging.CRITICAL)
    with TestClient(app) as client:
        for model in dict.fromkeys(args.models):
            sys.stdout.write(f"Starting {model}\n")
            sys.stdout.flush()
            result = collect(client, model, case)
            prefix = "" if case.id == CASE.id else f"{case.id}-"
            destination = OUTPUT / f"live-{prefix}{model}.json"
            destination.write_text(
                json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            metrics = result.get("metrics", {})
            sys.stdout.write(
                json.dumps(
                    {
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
                )
                + "\n"
            )
            sys.stdout.flush()
            failed |= bool(
                result.get("error")
                or result.get("failed_checks")
                or result.get("search_failures")
            )
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
