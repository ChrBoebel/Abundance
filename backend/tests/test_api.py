import logging
import runpy
from collections.abc import AsyncIterator

import uvicorn
from fastapi.testclient import TestClient
from pydantic import SecretStr

from abundance_research.application.contracts import ResearchCommand
from abundance_research.events import ResearchEvent
from abundance_research.observability import JsonLogFormatter
from abundance_research.persistence import InMemoryResearchRunRepository
from abundance_research.settings import AbundanceSettings
from backend_server import create_app


class FakeEngine:
    async def stream(self, command: ResearchCommand) -> AsyncIterator[ResearchEvent]:
        yield ResearchEvent(
            type="report.completed",
            data={
                "run_id": command.run_id,
                "content": "# Safe report",
                "report": {
                    "title": "Safe report",
                    "markdown": "# Safe report",
                    "claims": [{"id": "claim-1"}],
                },
                "evaluation": {"claim_evidence_coverage": 1.0},
            },
        )
        yield ResearchEvent(
            type="run.metrics",
            data={"run_id": command.run_id, "metrics": {"duration_ms": 12}},
        )
        yield ResearchEvent(type="run.completed", data={"run_id": command.run_id})


def test_stream_api_uses_domain_contract_and_monotonic_event_ids() -> None:
    repository = InMemoryResearchRunRepository()
    client = TestClient(create_app(lambda: FakeEngine(), repository=repository))

    response = client.post(
        "/api/v1/research-runs/stream",
        json={"inquiry": "What does the evidence show?"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-run-id"].startswith("run-")
    assert "id: 1\ndata:" in response.text
    assert "id: 2\ndata:" in response.text
    assert '"type":"run.accepted"' in response.text
    assert '"type":"report.completed"' in response.text
    run_id = response.headers["x-run-id"]
    stored = client.get(f"/api/v1/research-runs/{run_id}")
    assert stored.json()["status"] == "completed"
    assert stored.json()["metrics"]["duration_ms"] == 12

    shared = client.post(f"/api/v1/research-runs/{run_id}/shares")
    public = client.get(f"/api/v1/shared/{shared.json()['token']}")
    assert shared.status_code == 200
    assert public.status_code == 200
    assert public.headers["cache-control"] == "private, no-store"
    assert public.headers["x-robots-tag"] == "noindex, nofollow, noarchive"
    assert public.json()["report"]["title"] == "Safe report"
    assert set(public.json()) == {"report", "evaluation", "created_at"}

    feedback = client.post(
        f"/api/v1/research-runs/{run_id}/feedback",
        json={"run_id": run_id, "claim_id": "claim-1", "rating": 1},
    )
    assert feedback.status_code == 200


def test_stream_api_rejects_unknown_model_before_engine_execution() -> None:
    client = TestClient(create_app(lambda: FakeEngine()))

    response = client.post(
        "/api/v1/research-runs/stream",
        json={"inquiry": "Research this question", "model": "unreviewed/model"},
    )

    assert response.status_code == 422


def test_stream_api_enforces_configured_internal_token() -> None:
    token = "service-token-with-at-least-32-characters"
    settings = AbundanceSettings(internal_api_token=SecretStr(token))
    client = TestClient(create_app(lambda: FakeEngine(), settings=settings))
    payload = {"inquiry": "What does the evidence show?"}

    unauthorized = client.post("/api/v1/research-runs/stream", json=payload)
    authorized = client.post(
        "/api/v1/research-runs/stream",
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
    )

    assert unauthorized.status_code == 401
    assert authorized.status_code == 200


def test_readiness_returns_safe_configuration_failure() -> None:
    from abundance_research.application.errors import FailureCode, ResearchFailure

    def unavailable():
        raise ResearchFailure(FailureCode.CONFIGURATION, "Provider setup is incomplete")

    client = TestClient(create_app(unavailable))

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["detail"] == {
        "code": "configuration_error",
        "message": "Provider setup is incomplete",
    }


def test_http_logs_never_include_url_parameters_or_unmatched_paths(caplog) -> None:
    client = TestClient(create_app(lambda: FakeEngine()))
    marker = "synthetic-identifier-for-log-test"
    with caplog.at_level(logging.INFO):
        assert client.get(f"/api/v1/shared/{marker}").status_code == 404
        assert client.get(f"/unknown/{marker}").status_code == 404
        assert client.get(f"/health?example={marker}").status_code == 200
        logging.getLogger("uvicorn.access").info("example request %s", marker)

    formatter = JsonLogFormatter()
    assert all(marker not in formatter.format(record) for record in caplog.records)
    assert [
        (record.path, record.status_code)
        for record in caplog.records
        if record.name == "backend_server"
    ] == [
        ("/api/v1/shared/{token}", 404),
        ("<unmatched>", 404),
        ("/health", 200),
    ]


def test_http_error_log_uses_template_without_exception_payload(caplog) -> None:
    class FailingRepository(InMemoryResearchRunRepository):
        async def get_shared(self, token: str):
            raise RuntimeError(f"Failed lookup for {token}")

    client = TestClient(
        create_app(lambda: FakeEngine(), repository=FailingRepository()),
        raise_server_exceptions=False,
    )
    marker = "synthetic-identifier-for-log-test"
    assert client.get(f"/api/v1/shared/{marker}").status_code == 500
    error = next(record for record in caplog.records if record.name == "backend_server")
    assert error.path == "/api/v1/shared/{token}"
    assert error.status_code == 500
    assert error.levelno == logging.ERROR
    assert marker not in JsonLogFormatter().format(error)


def test_server_entrypoint_disables_duplicate_access_logs(monkeypatch) -> None:
    options = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: options.update(kwargs))
    runpy.run_module("backend_server", run_name="__main__")
    assert options["access_log"] is False
