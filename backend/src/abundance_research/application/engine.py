"""Streaming application service backed by an Abundance LangGraph workflow."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from typing import Any, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver

from abundance_research.application.contracts import (
    ClaimVerificationModel,
    LeadOpener,
    NoticeRegister,
    ResearchCommand,
    ResearchModel,
    RetrievalAgent,
)
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.application.graph import (
    RESEARCH_GRAPH_VERSION,
    AbundanceResearchGraph,
    ResearchGraphState,
)
from abundance_research.application.policy import ResearchCapabilityPolicy
from abundance_research.events import ResearchEvent
from abundance_research.observability import (
    ArtifactKind,
    ArtifactRevision,
    ModelUsage,
    RunMetrics,
    RunOutcome,
    RunTelemetry,
    WebUsage,
    parse_operation_signal,
)

logger = logging.getLogger(__name__)


class AbundanceResearchEngine:
    """Expose stable product events while LangGraph executes internal stages."""

    def __init__(
        self,
        model: ResearchModel,
        agents: Sequence[RetrievalAgent],
        *,
        opener: LeadOpener | None = None,
        verifier: ClaimVerificationModel | None = None,
        verification_model_alias: str | None = None,
        reading_model_alias: str | None = None,
        notices: NoticeRegister | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
    ) -> None:
        """Compile the graph with explicit model roles and read-only search agents."""
        self.workflow = AbundanceResearchGraph(
            model,
            agents,
            opener=opener,
            verifier=verifier,
            verification_model_alias=verification_model_alias,
            reading_model_alias=reading_model_alias,
            notices=notices,
            checkpointer=checkpointer,
        )

        def reporters(components: Sequence[Any], method: str) -> tuple[Any, ...]:
            # One object can fill several roles. Ask it once.
            distinct = {id(item): item for item in components if item is not None}
            return tuple(
                item for item in distinct.values() if callable(getattr(item, method, None))
            )

        self._usage_reporters = reporters([model, verifier], "drain_usage")
        self._artifact_reporters = reporters([model, verifier], "observability_artifacts")
        self._search_usage_reporters = reporters([*agents, opener], "drain_usage")
        self._web_usage_reporters = reporters([*agents, opener], "drain_web_usage")
        self._evidence_reporters = reporters(
            [*agents, opener, notices], "observability_artifacts"
        )
        self._model_aliases = (reading_model_alias, verification_model_alias)

    async def stream(self, command: ResearchCommand) -> AsyncGenerator[ResearchEvent, None]:
        """Execute one graph run and translate only custom product events."""
        policy = ResearchCapabilityPolicy(command.mode)
        initial_state: ResearchGraphState = {
            "command": command.to_payload(),
        }
        config: RunnableConfig = {
            "configurable": {"thread_id": command.run_id},
            "run_name": "Abundance research",
            "tags": ["abundance", f"mode:{command.mode.value}"],
            # LangGraph reserves metadata.run_id for resuming a checkpoint.
            # A command always starts an independent run.
            "metadata": {"research_run_id": command.run_id},
        }
        artifacts = [
            ArtifactRevision(
                kind=ArtifactKind.GRAPH,
                name="abundance-research",
                version=RESEARCH_GRAPH_VERSION,
            )
        ]
        artifact_model_aliases = list(
            dict.fromkeys(
                alias
                for alias in (command.model, *self._model_aliases)
                if alias is not None
            )
        )
        for reporter in self._artifact_reporters:
            for model_alias in artifact_model_aliases:
                try:
                    artifacts.extend(reporter.observability_artifacts(model_alias))
                except Exception:
                    logger.warning(
                        "Runtime artifact discovery failed",
                        extra={"run_id": command.run_id},
                    )
        artifacts = list(
            {
                (artifact.kind, artifact.name, artifact.version): artifact
                for artifact in artifacts
            }.values()
        )
        telemetry = RunTelemetry(
            run_id=command.run_id,
            inquiry_id=command.inquiry.id,
            requested_model=command.model,
            mode=command.mode.value,
            graph_version=RESEARCH_GRAPH_VERSION,
            artifacts=artifacts,
        )
        self.workflow.begin_run(command.run_id, policy.limits)

        unit_ids: list[str] = []

        def collect_usage(reporters: Sequence[Any], keys: Sequence[str]) -> ModelUsage:
            usage = ModelUsage()
            for reporter in reporters:
                for key in keys:
                    try:
                        usage = usage.add(reporter.drain_usage(key))
                    except Exception:
                        logger.warning(
                            "Could not collect model usage", extra={"run_id": command.run_id}
                        )
            return usage

        def drain_usage() -> tuple[ModelUsage, ModelUsage]:
            # Models account per inquiry, paid search steps per research unit.
            models = collect_usage(self._usage_reporters, [command.inquiry.id])
            embeddings = collect_usage(self._search_usage_reporters, unit_ids)
            return models.add(embeddings), embeddings

        def drain_web_usage() -> WebUsage | None:
            total: WebUsage | None = None
            for reporter in self._web_usage_reporters:
                for unit_id in unit_ids:
                    try:
                        part = WebUsage.model_validate(
                            reporter.drain_web_usage(unit_id), from_attributes=True
                        )
                    except Exception:
                        logger.warning(
                            "Could not collect web usage", extra={"run_id": command.run_id}
                        )
                        continue
                    total = part if total is None else total.add(part)
            return total

        def evidence_artifacts() -> list[ArtifactRevision]:
            # Sources load on first use and may fall back. Ask them at the end
            # so that the manifest names what they really used.
            found: list[ArtifactRevision] = []
            for reporter in self._evidence_reporters:
                try:
                    found.extend(reporter.observability_artifacts(command.model))
                except Exception:
                    logger.warning(
                        "Evidence artifact discovery failed", extra={"run_id": command.run_id}
                    )
            return found

        def finish_metrics(
            outcome: RunOutcome,
            *,
            failure_code: str | None = None,
        ) -> RunMetrics:
            usage, embedding_usage = drain_usage()
            return telemetry.finish(
                outcome,
                usage=usage,
                embedding_usage=embedding_usage,
                web_usage=drain_web_usage(),
                failure_code=failure_code,
                artifacts=evidence_artifacts(),
            )

        report: ResearchEvent | None = None
        completed: ResearchEvent | None = None
        try:
            chunks = self.workflow.compiled.astream(
                initial_state, config=config, stream_mode="custom", version="v2"
            )
            # astream is an async generator, typed as AsyncIterator by LangGraph.
            # Close it synchronously with the consumer even when paused at yield.
            async with aclosing(cast(AsyncGenerator[dict[str, Any], None], chunks)):
                async for chunk in chunks:
                    if chunk.get("type") != "custom":
                        continue
                    payload = chunk["data"]
                    operation_span = parse_operation_signal(payload)
                    if operation_span is not None:
                        telemetry.record_operation(operation_span)
                        continue
                    event = ResearchEvent.model_validate(payload)
                    # The final checkpoint can still fail after the node writes
                    # both events. Publish only once the graph exits cleanly.
                    if event.type == "report.completed":
                        report = event
                    elif event.type == "run.completed":
                        completed = event
                    else:
                        if event.type == "evidence.search.started":
                            unit_ids.append(event.data["unit_id"])
                        telemetry.record_event(event)
                        yield event
            if report is None or completed is None:
                raise RuntimeError("Research graph omitted its terminal events")
        except asyncio.CancelledError:
            cancelled_metrics = (
                finish_metrics(RunOutcome.CANCELLED)
                if not telemetry.finished
                else None
            )
            logger.info(
                "Research run cancelled",
                extra={
                    "run_id": command.run_id,
                    "duration_ms": (
                        cancelled_metrics.duration_ms
                        if cancelled_metrics is not None
                        else None
                    ),
                },
            )
            raise
        except ResearchFailure as exc:
            metrics = finish_metrics(RunOutcome.FAILED, failure_code=exc.code.value)
            yield ResearchEvent(
                type="run.metrics",
                message="Laufmetriken erfasst",
                data={"run_id": command.run_id, "metrics": metrics.model_dump(mode="json")},
            )
            logger.warning(
                "Research run failed: %s",
                exc.code.value,
                extra={"run_id": command.run_id, "failure_code": exc.code.value},
            )
            yield ResearchEvent(
                type="run.failed",
                message=exc.public_message,
                data={"run_id": command.run_id, **exc.public_data(command.run_id)},
            )
        except Exception as exc:
            metrics = finish_metrics(RunOutcome.FAILED, failure_code=FailureCode.INTERNAL.value)
            yield ResearchEvent(
                type="run.metrics",
                message="Laufmetriken erfasst",
                data={"run_id": command.run_id, "metrics": metrics.model_dump(mode="json")},
            )
            logger.error(
                "Unexpected research failure (%s)",
                type(exc).__name__,
                extra={"run_id": command.run_id},
            )
            failure = ResearchFailure(
                FailureCode.INTERNAL,
                "Die Recherche konnte nicht abgeschlossen werden.",
            )
            yield ResearchEvent(
                type="run.failed",
                message=failure.public_message,
                data={"run_id": command.run_id, **failure.public_data(command.run_id)},
            )
        else:
            telemetry.record_event(report)
            telemetry.record_event(completed)
            metrics = finish_metrics(RunOutcome.COMPLETED)
            logger.info(
                "Research run completed",
                extra={"run_id": command.run_id, "duration_ms": metrics.duration_ms},
            )
            yield report
            yield ResearchEvent(
                type="run.metrics",
                message="Laufmetriken erfasst",
                data={"run_id": command.run_id, "metrics": metrics.model_dump(mode="json")},
            )
            yield completed
        finally:
            self.workflow.finish_run(command.run_id)
            if not telemetry.finished:
                drain_usage()
                drain_web_usage()
