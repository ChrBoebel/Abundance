"""Runs stored before graph v14 stay readable.

The fixture was written by the code before the joint search. Do not regenerate it.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from abundance_research.application.rendering import public_report_payload
from abundance_research.domain import ResearchReport
from abundance_research.eval_harness import FocusReport
from abundance_research.evaluation import ReportEvaluation
from abundance_research.persistence import (
    InMemoryResearchRunRepository,
    StoredResearchRun,
)
from abundance_research.settings import AbundanceSettings
from backend_server import create_app

STORED = json.loads(
    (Path(__file__).parent / "fixtures/run-before-graph-v14.json").read_text(encoding="utf-8")
)
TOKEN = SecretStr("synthetic-service-token-for-workspace-only")
RUNS = "/api/v1/research-runs"


def client(**options) -> TestClient:
    repository = InMemoryResearchRunRepository()
    repository._runs[STORED["id"]] = StoredResearchRun.model_validate(STORED)  # noqa: SLF001
    settings = AbundanceSettings(internal_api_token=TOKEN, **options)
    return TestClient(create_app(settings=settings, repository=repository))


@pytest.mark.parametrize("mode", ["off", "on"])
def test_history_and_shares_return_an_old_report_unchanged(mode) -> None:
    api = client(claim_verification_mode=mode)
    path, headers = f"{RUNS}/{STORED['id']}", {"Authorization": f"Bearer {TOKEN.get_secret_value()}"}
    assert api.get(path).status_code == 401

    run = api.get(path, headers=headers).json()
    assert run["report"] == STORED["report"]
    assert run["evaluation"] == STORED["evaluation"]
    # Pair details are private and also hidden while verification is switched off.
    assert run.get("claim_checks") == (STORED["claim_checks"] if mode == "on" else None)

    token = api.post(f"{path}/shares", headers=headers).json()["token"]
    shared = api.get(f"/api/v1/shared/{token}")
    assert shared.json()["report"] == STORED["report"]
    assert "claim_checks" not in shared.text


def test_old_reports_gain_no_verdict_they_never_received() -> None:
    # Public reports omit the excerpt, which the domain model requires.
    report = json.loads(json.dumps(STORED["report"]))
    for item in report["evidence"]:
        item["excerpt"] = "Excerpt"
    parsed = ResearchReport.model_validate(report)
    assert [claim.verdict for claim in parsed.claims] == [None, None]
    assert parsed.tracks == []

    payload = public_report_payload(parsed)
    assert all("verdict" not in claim for claim in payload["claims"])
    assert "verdict" not in payload["claims"][0]["counter_evidence"][0]
    assert "secondary" not in payload["evidence"][0]
    assert payload["summary"] == STORED["report"]["summary"]


def test_evaluation_tools_still_read_old_results() -> None:
    evaluation = ReportEvaluation.model_validate(STORED["evaluation"])
    assert evaluation.claim_verification.supported_claim_count == 1
    assert evaluation.claim_verification.not_checked_claim_count == 0
    assert len(FocusReport.model_validate(STORED["report"]).claims) == 2
