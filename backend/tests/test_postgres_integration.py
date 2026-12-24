import importlib.resources
import os

import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from typing_extensions import TypedDict

from abundance_research.application.contracts import ResearchCommand
from abundance_research.domain import Inquiry, ResearchMode
from abundance_research.migrations import migrate
from abundance_research.persistence import PostgresResearchRunRepository, RunFeedback


class CheckpointState(TypedDict):
    value: int


async def increment(state: CheckpointState) -> CheckpointState:
    return {"value": state["value"] + 1}


@pytest.mark.integration
async def test_postgres_migration_and_repository_round_trip() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is not configured")

    first = await migrate(database_url)
    second = await migrate(database_url)
    assert first == ["0001_research_platform.up.sql", "0002_claim_checks.up.sql"]
    assert second == []

    pool = AsyncConnectionPool(
        database_url,
        min_size=1,
        max_size=2,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    await pool.open(wait=True)
    try:
        repository = PostgresResearchRunRepository(pool)
        inquiry = Inquiry(question="Does PostgreSQL retain this report?")
        command = ResearchCommand(
            run_id="run-postgres-integration",
            inquiry=inquiry,
            model="mercury",
            mode=ResearchMode.BALANCED,
        )
        await repository.create(command)
        checks = [
            {"claim_id": "claim-1", "evidence_id": "e", "verdict": "contradicts", "has_exact_quote": True}
        ]
        await repository.complete(
            command.run_id,
            {
                "title": "Persisted report",
                "claims": [{"id": "claim-1", "evidence_ids": ["e"]}],
                "evidence": [{"id": "e"}],
            },
            {
                "claim_verification": {
                    "status": "complete",
                    "claim_count": 1,
                    "verified_claim_count": 1,
                    "pair_count": 1,
                    "verified_pair_count": 1,
                    "contradicted_claim_count": 1,
                }
            },
            claim_checks=checks,
        )
        await repository.record_metrics(command.run_id, {"duration_ms": 25})
        token = await repository.create_share(command.run_id)
        feedback_id = await repository.add_feedback(
            RunFeedback(run_id=command.run_id, claim_id="claim-1", rating=1)
        )

        builder = StateGraph(CheckpointState)
        builder.add_node("increment", increment)
        builder.add_edge(START, "increment")
        builder.add_edge("increment", END)
        graph = builder.compile(checkpointer=AsyncPostgresSaver(pool))
        config = {"configurable": {"thread_id": "postgres-checkpoint-integration"}}
        result = await graph.ainvoke({"value": 1}, config)
        snapshot = await graph.aget_state(config)

        stored = await repository.get(command.run_id)
        shared = await repository.get_shared(token)
        assert await repository.ready()
        assert stored is not None
        assert stored.report is not None
        assert stored.report["title"] == "Persisted report"
        assert stored.claim_checks == checks
        assert (await repository.list())[0].claim_checks == checks
        assert shared == stored.model_copy(update={"claim_checks": None})
        assert feedback_id.startswith("feedback-")
        assert result["value"] == 2
        assert snapshot.values["value"] == 2
    finally:
        await pool.close()


@pytest.mark.integration
async def test_claim_checks_migration_preserves_legacy_reports_and_rolls_back() -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is not configured")
    package = importlib.resources.files("abundance_research.migrations")
    up = package.joinpath("0002_claim_checks.up.sql").read_text(encoding="utf-8")
    down = package.joinpath("0002_claim_checks.down.sql").read_text(encoding="utf-8")
    async with await AsyncConnection.connect(database_url, row_factory=dict_row) as connection:
        # Exercise down only on a transaction-local copy of the pre-migration table.
        await connection.execute("SET LOCAL search_path = pg_temp")
        await connection.execute(
            "CREATE TEMP TABLE abundance_research_runs (id text, report jsonb, evaluation jsonb) ON COMMIT DROP"
        )
        await connection.execute(
            """INSERT INTO abundance_research_runs VALUES ('legacy', '{"title": "Original"}', '{}')"""
        )
        await connection.execute(up)
        cursor = await connection.execute("SELECT * FROM abundance_research_runs")
        legacy = {"id": "legacy", "report": {"title": "Original"}, "evaluation": {}}
        assert await cursor.fetchone() == {**legacy, "claim_checks": None}
        await connection.execute("UPDATE abundance_research_runs SET claim_checks = '[]'")
        await connection.execute(down)
        cursor = await connection.execute("SELECT * FROM abundance_research_runs")
        assert await cursor.fetchone() == legacy
