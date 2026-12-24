"""Persistence ports and PostgreSQL adapters for durable research runs."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Protocol
from uuid import uuid4

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from pydantic import (
    BaseModel,
    Field,
    StrictBool,
    ValidationError,
    ValidationInfo,
    field_validator,
)

from abundance_research.application.claim_verification import aggregate_claim_verdicts
from abundance_research.application.contracts import ResearchCommand
from abundance_research.domain import (
    ClaimVerificationSummary,
    ClaimVerificationVerdict,
    VerificationStatus,
)


class _ClaimCheck(BaseModel):
    """Allow only the four workspace fields, even when reading an older snapshot."""

    claim_id: str = Field(min_length=1)
    evidence_id: str = Field(min_length=1)
    verdict: ClaimVerificationVerdict
    has_exact_quote: StrictBool


def validated_claim_checks(
    value: object,
    report: dict[str, Any] | None,
    evaluation: dict[str, Any] | None,
) -> list[dict[str, Any]] | None:
    """Omit inconsistent optional detail without preventing access to the report."""
    if not isinstance(value, list) or report is None or evaluation is None:
        return None
    try:
        summary = ClaimVerificationSummary.model_validate(evaluation["claim_verification"])
        if summary.status not in {VerificationStatus.PARTIAL, VerificationStatus.COMPLETE}:
            return None
        claims = report["claims"]
        records = report["evidence"]
        if not isinstance(claims, list) or not isinstance(records, list):
            return None
        evidence = {record["id"] for record in records}
        claim_ids = {claim["id"] for claim in claims}
        if (
            len(evidence) != len(records)
            or len(records) != evaluation.get("total_sources", len(records))
            or len(claims) != summary.claim_count
            or len(claims) != evaluation.get("total_claims", len(claims))
            or len(claim_ids) != len(claims)
            or any(not isinstance(key, str) or not key.strip() for key in evidence | claim_ids)
            or any(not isinstance(claim["evidence_ids"], list) for claim in claims)
        ):
            return None
        expected = {
            (claim["id"], evidence_id)
            for claim in claims
            for evidence_id in claim["evidence_ids"]
        }
        if any(evidence_id not in evidence for _, evidence_id in expected):
            return None
        checks = [_ClaimCheck.model_validate(row) for row in value]
    except (KeyError, TypeError, ValidationError):
        return None
    pairs = {(row.claim_id, row.evidence_id) for row in checks}
    if (
        len(checks) != len(pairs)
        or not pairs <= expected
        or len(expected) != summary.pair_count
        or len(pairs) != summary.verified_pair_count
        or len({row.claim_id for row in checks}) != summary.verified_claim_count
        or (pairs == expected) != (summary.status is VerificationStatus.COMPLETE)
        or any(
            not row.has_exact_quote
            and row.verdict in {ClaimVerificationVerdict.SUPPORTS, ClaimVerificationVerdict.CONTRADICTS}
            for row in checks
        )
    ):
        return None
    verdicts = aggregate_claim_verdicts(claim_ids, ((row.claim_id, row.verdict) for row in checks))
    counts = Counter(verdicts.values())
    if (
        counts[ClaimVerificationVerdict.SUPPORTS] != summary.supported_claim_count
        or counts[ClaimVerificationVerdict.CONTRADICTS] != summary.contradicted_claim_count
        or counts[ClaimVerificationVerdict.INSUFFICIENT] != summary.insufficient_claim_count
        or counts[ClaimVerificationVerdict.UNVERIFIABLE] != summary.unverifiable_claim_count
    ):
        return None
    return [row.model_dump(mode="json") for row in checks]


class StoredResearchRun(BaseModel):
    """Stable stored representation returned by run and share APIs."""

    id: str
    inquiry: dict[str, Any]
    model: str
    mode: str
    status: str
    report: dict[str, Any] | None = None
    evaluation: dict[str, Any] | None = None
    claim_checks: list[dict[str, Any]] | None = Field(default=None, exclude=True)
    metrics: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime | None = None

    @field_validator("claim_checks", mode="before")
    @classmethod
    def validate_private_checks(cls, value: object, info: ValidationInfo) -> list[dict[str, Any]] | None:
        """Validate stored rows against the report and its aggregate on read."""
        return validated_claim_checks(value, info.data.get("report"), info.data.get("evaluation"))

    def workspace_payload(self, *, include_claim_checks: bool) -> dict[str, Any]:
        """Opt into private pair details only for an authenticated workspace request."""
        payload = self.model_dump(mode="json")
        if include_claim_checks and self.status == "completed" and self.claim_checks is not None:
            payload["claim_checks"] = self.claim_checks
        return payload


class RunFeedback(BaseModel):
    """One explicit user judgment attached to a report or claim."""

    run_id: str
    claim_id: str | None = Field(default=None, max_length=100)
    rating: int = Field(ge=-1, le=1)
    note: str | None = Field(default=None, max_length=2000)


class ResearchRunRepository(Protocol):
    """Persistence boundary used by the HTTP streaming application."""

    async def create(self, command: ResearchCommand) -> None: ...

    async def complete(
        self,
        run_id: str,
        report: dict[str, Any],
        evaluation: dict[str, Any],
        *,
        claim_checks: list[dict[str, Any]] | None = None,
    ) -> None: ...

    async def record_metrics(self, run_id: str, metrics: dict[str, Any]) -> None: ...

    async def fail(self, run_id: str, error: dict[str, Any]) -> None: ...

    async def cancel(self, run_id: str) -> None: ...

    async def get(self, run_id: str) -> StoredResearchRun | None: ...

    async def list(self, *, limit: int = 50) -> list[StoredResearchRun]: ...

    async def add_feedback(self, feedback: RunFeedback) -> str: ...

    async def create_share(self, run_id: str) -> str: ...

    async def get_shared(self, token: str) -> StoredResearchRun | None: ...

    async def ready(self) -> bool: ...


class InMemoryResearchRunRepository:
    """Concurrency-safe development and test repository."""

    def __init__(self) -> None:
        self._runs: dict[str, StoredResearchRun] = {}
        self._feedback: dict[tuple[str, str], tuple[str, RunFeedback]] = {}
        self._shares: dict[str, str] = {}
        self._lock = asyncio.Lock()

    async def create(self, command: ResearchCommand) -> None:
        async with self._lock:
            self._runs[command.run_id] = StoredResearchRun(
                id=command.run_id,
                inquiry=command.inquiry.model_dump(mode="json"),
                model=command.model,
                mode=command.mode.value,
                status="running",
            )

    async def complete(
        self,
        run_id: str,
        report: dict[str, Any],
        evaluation: dict[str, Any],
        *,
        claim_checks: list[dict[str, Any]] | None = None,
    ) -> None:
        async with self._lock:
            current = self._runs[run_id]
            self._runs[run_id] = current.model_copy(
                update={
                    "status": "completed",
                    "report": report,
                    "evaluation": evaluation,
                    "claim_checks": validated_claim_checks(claim_checks, report, evaluation),
                    "completed_at": datetime.now(timezone.utc),
                }
            )

    async def record_metrics(self, run_id: str, metrics: dict[str, Any]) -> None:
        async with self._lock:
            current = self._runs[run_id]
            self._runs[run_id] = current.model_copy(update={"metrics": metrics})

    async def fail(self, run_id: str, error: dict[str, Any]) -> None:
        async with self._lock:
            current = self._runs[run_id]
            self._runs[run_id] = current.model_copy(
                update={
                    "status": "failed",
                    "error": error,
                    "completed_at": datetime.now(timezone.utc),
                }
            )

    async def cancel(self, run_id: str) -> None:
        async with self._lock:
            current = self._runs.get(run_id)
            if current is not None and current.status == "running":
                self._runs[run_id] = current.model_copy(
                    update={"status": "cancelled", "completed_at": datetime.now(timezone.utc)}
                )

    async def get(self, run_id: str) -> StoredResearchRun | None:
        async with self._lock:
            return self._runs.get(run_id)

    async def list(self, *, limit: int = 50) -> list[StoredResearchRun]:
        async with self._lock:
            values = sorted(self._runs.values(), key=lambda item: item.created_at, reverse=True)
            return values[:limit]

    async def add_feedback(self, feedback: RunFeedback) -> str:
        async with self._lock:
            run = self._runs.get(feedback.run_id)
            if run is None or run.status != "completed" or run.report is None:
                raise KeyError(feedback.run_id)
            if feedback.claim_id and not _report_has_claim(run.report, feedback.claim_id):
                raise KeyError(feedback.claim_id)
            key = (feedback.run_id, feedback.claim_id or "")
            existing = self._feedback.get(key)
            feedback_id = existing[0] if existing else f"feedback-{uuid4().hex}"
            self._feedback[key] = (feedback_id, feedback)
        return feedback_id

    async def create_share(self, run_id: str) -> str:
        async with self._lock:
            run = self._runs.get(run_id)
            if run is None or run.status != "completed":
                raise KeyError(run_id)
            token = secrets.token_urlsafe(32)
            self._shares[_token_digest(token)] = run_id
            return token

    async def get_shared(self, token: str) -> StoredResearchRun | None:
        async with self._lock:
            run_id = self._shares.get(_token_digest(token))
            run = self._runs.get(run_id) if run_id is not None else None
            return run.model_copy(update={"claim_checks": None}) if run else None

    async def ready(self) -> bool:
        return True


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _report_has_claim(report: dict[str, Any], claim_id: str) -> bool:
    claims = report.get("claims")
    return isinstance(claims, list) and any(
        isinstance(claim, dict) and claim.get("id") == claim_id for claim in claims
    )


class PostgresResearchRunRepository:
    """Parameterized PostgreSQL implementation of the research-run boundary."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def create(self, command: ResearchCommand) -> None:
        async with self._pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO abundance_research_runs (id, inquiry, model, mode, status)
                VALUES (%s, %s, %s, %s, 'running')
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    command.run_id,
                    Jsonb(command.inquiry.model_dump(mode="json")),
                    command.model,
                    command.mode.value,
                ),
            )

    async def complete(
        self,
        run_id: str,
        report: dict[str, Any],
        evaluation: dict[str, Any],
        *,
        claim_checks: list[dict[str, Any]] | None = None,
    ) -> None:
        checks = validated_claim_checks(claim_checks, report, evaluation)
        async with self._pool.connection() as connection:
            await connection.execute(
                """
                UPDATE abundance_research_runs
                SET status = 'completed', report = %s, evaluation = %s, claim_checks = %s,
                    completed_at = CURRENT_TIMESTAMP
                WHERE id = %s
                """,
                (Jsonb(report), Jsonb(evaluation), Jsonb(checks) if checks is not None else None, run_id),
            )

    async def record_metrics(self, run_id: str, metrics: dict[str, Any]) -> None:
        async with self._pool.connection() as connection:
            await connection.execute(
                "UPDATE abundance_research_runs SET metrics = %s WHERE id = %s",
                (Jsonb(metrics), run_id),
            )

    async def fail(self, run_id: str, error: dict[str, Any]) -> None:
        await self._finish_with_status(run_id, "failed", error)

    async def cancel(self, run_id: str) -> None:
        await self._finish_with_status(run_id, "cancelled", None)

    async def _finish_with_status(
        self,
        run_id: str,
        status: str,
        error: dict[str, Any] | None,
    ) -> None:
        async with self._pool.connection() as connection:
            await connection.execute(
                """
                UPDATE abundance_research_runs
                SET status = %s, error = %s, completed_at = CURRENT_TIMESTAMP
                WHERE id = %s AND status = 'running'
                """,
                (status, Jsonb(error) if error is not None else None, run_id),
            )

    async def get(self, run_id: str) -> StoredResearchRun | None:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                "SELECT * FROM abundance_research_runs WHERE id = %s",
                (run_id,),
            )
            row = await cursor.fetchone()
        return StoredResearchRun.model_validate(row) if row else None

    async def list(self, *, limit: int = 50) -> list[StoredResearchRun]:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                "SELECT * FROM abundance_research_runs ORDER BY created_at DESC LIMIT %s",
                (limit,),
            )
            rows = await cursor.fetchall()
        return [StoredResearchRun.model_validate(row) for row in rows]

    async def add_feedback(self, feedback: RunFeedback) -> str:
        feedback_id = f"feedback-{uuid4().hex}"
        async with self._pool.connection() as connection:
            lookup = await connection.execute(
                "SELECT status, report FROM abundance_research_runs WHERE id = %s",
                (feedback.run_id,),
            )
            run = await lookup.fetchone()
            if run is None or run["status"] != "completed" or run["report"] is None:
                raise KeyError(feedback.run_id)
            if feedback.claim_id and not _report_has_claim(run["report"], feedback.claim_id):
                raise KeyError(feedback.claim_id)
            cursor = await connection.execute(
                """
                INSERT INTO abundance_research_feedback
                    (id, run_id, claim_id, rating, note)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (run_id, claim_id) DO UPDATE
                SET rating = EXCLUDED.rating, note = EXCLUDED.note,
                    created_at = CURRENT_TIMESTAMP
                RETURNING id
                """,
                (
                    feedback_id,
                    feedback.run_id,
                    feedback.claim_id or "",
                    feedback.rating,
                    feedback.note,
                ),
            )
            row = await cursor.fetchone()
        if row is None:
            raise KeyError(feedback.run_id)
        return str(row["id"])

    async def create_share(self, run_id: str) -> str:
        token = secrets.token_urlsafe(32)
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                INSERT INTO abundance_research_shares (token_digest, run_id)
                SELECT %s, id FROM abundance_research_runs
                WHERE id = %s AND status = 'completed'
                RETURNING run_id
                """,
                (_token_digest(token), run_id),
            )
            row = await cursor.fetchone()
        if row is None:
            raise KeyError(run_id)
        return token

    async def get_shared(self, token: str) -> StoredResearchRun | None:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                SELECT run.id, run.inquiry, run.model, run.mode, run.status,
                       run.report, run.evaluation, run.metrics, run.error,
                       run.created_at, run.completed_at
                FROM abundance_research_runs AS run
                JOIN abundance_research_shares AS share ON share.run_id = run.id
                WHERE share.token_digest = %s AND share.revoked_at IS NULL
                """,
                (_token_digest(token),),
            )
            row = await cursor.fetchone()
        return StoredResearchRun.model_validate(row) if row else None

    async def ready(self) -> bool:
        async with self._pool.connection() as connection:
            cursor = await connection.execute(
                """
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'abundance_research_runs'
                        AND column_name = 'claim_checks'
                ) AS ready
                """
            )
            row = await cursor.fetchone()
        return bool(row and row["ready"])
