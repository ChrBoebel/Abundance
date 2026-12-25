"""LangGraph workflow for the joint multi-agent research run."""

from __future__ import annotations

import asyncio
import operator
import time
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Annotated, Any, TypedDict, TypeVar

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Overwrite, Send, StreamWriter
from pydantic import BaseModel, ValidationError

from abundance_research.application.claim_verification import (
    PartialClaimVerifications,
    evaluate_claim_verifications,
    unavailable_verification_summary,
)
from abundance_research.application.contracts import (
    ClaimVerificationModel,
    LeadOpener,
    NoticeRegister,
    ReportText,
    ResearchCommand,
    ResearchModel,
    RetrievalAgent,
)
from abundance_research.application.coverage import (
    OpenPoint,
    claims_from_findings,
    complete_claims,
    count_dropped,
    describe_coverage,
    merge_readings,
    original_titles,
    place_objections,
    withhold_second_hand,
    work_to_reread,
)
from abundance_research.application.errors import FailureCode, ResearchFailure
from abundance_research.application.evidence_assessment import (
    evaluate_evidence_assessments,
)
from abundance_research.application.focus import focus, widen
from abundance_research.application.policy import (
    ResearchCapabilityPolicy,
    ResearchLimits,
)
from abundance_research.application.quantities import (
    MissingUnit,
    foreign_numbers,
    keeps_core,
    without_restated_change,
)
from abundance_research.application.rendering import (
    finalize_report,
    public_report_payload,
)
from abundance_research.application.report_contract import summary_from_claims
from abundance_research.application.selection import WorkSelection
from abundance_research.application.settlement import (
    apply_verdicts,
    bind_claims,
    bind_findings,
    claim_unit_issue,
    confirmed_only,
    counter_claims,
    mark_secondary,
    order_evidence,
    summarize_tracks,
    unedited_question,
    unread_question,
)
from abundance_research.application.wording import (
    is_other_language,
    language_name,
    language_of,
    without_unstated_scope,
)
from abundance_research.application.works import exact_titles
from abundance_research.domain import (
    AssessedEvidenceRelation,
    Claim,
    ClaimEvidenceVerification,
    ClaimVerdict,
    ClaimVerificationSummary,
    Confidence,
    EvidenceAssessmentSummary,
    EvidenceRecord,
    ExcludedWork,
    Finding,
    Lead,
    Origin,
    ResearchFacet,
    ResearchPlan,
    ResearchReport,
    ResearchUnit,
    TrackResult,
    VerificationStatus,
    WorkReading,
)
from abundance_research.evaluation import evaluate_report
from abundance_research.events import ResearchEvent, ResearchStage
from abundance_research.observability import (
    OperationKind,
    OperationOutcome,
    OperationSpan,
    operation_signal_payload,
)

RESEARCH_GRAPH_VERSION = "research-graph-v21"
OperationResult = TypeVar("OperationResult")
Row = TypeVar("Row", bound=BaseModel)


class ResearchGraphState(TypedDict, total=False):
    """JSON-serializable state persisted between workflow supersteps."""

    command: dict[str, Any]
    plan: dict[str, Any]
    round: int
    facets: list[dict[str, Any]]
    units: list[dict[str, Any]]
    unit: dict[str, Any]
    work: dict[str, Any]
    unit_results: Annotated[list[dict[str, Any]], operator.add]
    attempted_leads: list[str]
    evidence: list[dict[str, Any]]
    pending_works: list[str]
    excluded_works: list[dict[str, Any]]
    readings: Annotated[list[dict[str, Any]], operator.add]
    evidence_assessments: list[dict[str, Any]]
    evidence_assessment_summary: dict[str, Any]
    second_reading: dict[str, int]
    # True if the editing step failed and the claims are the reader's sentences.
    unedited: bool
    claims: list[dict[str, Any]]
    claim_verifications: list[dict[str, Any]]
    claim_verification_summary: dict[str, Any]
    report: dict[str, Any]
    evaluation: dict[str, Any]


_CLEAN_STATE: dict[str, Any] = {
    "plan": {},
    "round": 1,
    "facets": [],
    "units": [],
    # An empty list alone would append to these two channels via operator.add.
    "unit_results": Overwrite([]),
    "readings": Overwrite([]),
    "attempted_leads": [],
    "evidence": [],
    "pending_works": [],
    "excluded_works": [],
    "evidence_assessments": [],
    "evidence_assessment_summary": {},
    "second_reading": {},
    "unedited": False,
    "claims": [],
    "claim_verifications": [],
    "claim_verification_summary": {},
    "report": {},
    "evaluation": {},
}


@dataclass(slots=True)
class _RunResources:
    """Gates, clock and page texts of one run, kept outside the serializable state."""

    limits: ResearchLimits
    started: float = field(default_factory=lambda: time.monotonic())
    gates: dict[str, asyncio.Semaphore] = field(init=False)
    # Full public texts by evidence ID. A resumed run has none and reads nothing twice.
    texts: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.gates = {
            "local": asyncio.Semaphore(self.limits.local_concurrency),
            "web": asyncio.Semaphore(self.limits.web_concurrency),
            "model": asyncio.Semaphore(self.limits.model_concurrency),
        }


def _emit(writer: StreamWriter, event: ResearchEvent) -> None:
    """Write one framework-independent product event to the custom stream."""
    writer(event.model_dump(mode="json", exclude_none=True))


def _component_name(component: Any, fallback: str) -> str:
    """Return a stable adapter name without leaking its concrete class."""
    name = getattr(component, "name", None)
    return name if isinstance(name, str) and name else fallback


def _validated(rows: Sequence[Any], schema: type[Row]) -> list[Row]:
    """Contain malformed adapter responses within the operation that made them."""
    try:
        # model_validate accepts existing instances unchanged by default.
        # Validate a snapshot to catch in-place edits after construction.
        return [
            schema.model_validate(row.model_dump(warnings=False) if isinstance(row, BaseModel) else row)
            for row in rows
        ]
    except (TypeError, ValidationError) as exc:
        raise ResearchFailure(
            FailureCode.MODEL_OUTPUT_INVALID,
            "Ein Rechercheschritt lieferte ein ungültiges Ergebnis.",
            cause=exc,
        ) from exc


def _dump(rows: Sequence[BaseModel]) -> list[dict[str, Any]]:
    return [row.model_dump(mode="json") for row in rows]


def _as_failure(exc: Exception, message: str) -> ResearchFailure:
    """Hide unexpected provider exceptions behind a safe public failure."""
    if isinstance(exc, ResearchFailure):
        return exc
    return ResearchFailure(
        FailureCode.PROVIDER_UNAVAILABLE, message, retryable=True, cause=exc
    )


class AbundanceResearchGraph:
    """Compile deterministic research stages around explicit application ports.

    Models propose queries, findings, claims and prose. Code decides which
    searches run, what is read, how often a stage repeats and what is published.
    """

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
        """Bind model roles, one agent per search track and optional reviewers."""
        if not agents:
            raise ValueError("At least one retrieval agent is required")
        self._agents: dict[Origin, RetrievalAgent] = {agent.origin: agent for agent in agents}
        if len(self._agents) != len(agents):
            raise ValueError("Every search track needs exactly one retrieval agent")
        self._model = model
        self._opener = opener
        self._verifier = verifier
        self._verification_model_alias = verification_model_alias
        self._reading_model_alias = reading_model_alias
        self._notices = notices
        self._runs: dict[str, _RunResources] = {}
        self.compiled = self._compile(checkpointer)

    def begin_run(self, run_id: str, limits: ResearchLimits) -> None:
        """Allocate run-local gates and start the clock."""
        if run_id in self._runs:
            raise ValueError(f"Research run {run_id!r} is already active")
        self._runs[run_id] = _RunResources(limits)

    def finish_run(self, run_id: str) -> None:
        """Release ephemeral run resources after success, failure, or cancellation."""
        self._runs.pop(run_id, None)

    def _gate(self, command: ResearchCommand, name: str) -> AbstractAsyncContextManager[None]:
        run = self._runs.get(command.run_id)
        if run is None:
            raise RuntimeError("Research run resources are not initialized")
        return run.gates[name]

    def _collect_texts(self, command: ResearchCommand, component: Any, unit_id: str) -> None:
        """Take over page texts, so that they end with the run."""
        drain = getattr(component, "drain_texts", None)
        if callable(drain):
            self._runs[command.run_id].texts.update(drain(unit_id))

    def _within_soft_limits(self, command: ResearchCommand) -> bool:
        """Decide whether optional work may still start."""
        run = self._runs[command.run_id]
        if time.monotonic() - run.started >= run.limits.max_seconds:
            return False
        peek = getattr(self._model, "peek_usage", None)
        if not callable(peek):
            return True
        usage = peek(command.inquiry.id)
        return usage.cost_usd is None or usage.cost_usd < run.limits.max_cost_usd

    async def _observe_operation(
        self,
        writer: StreamWriter,
        *,
        kind: OperationKind,
        operation: str,
        stage: ResearchStage,
        component: str,
        invoke: Callable[[], Awaitable[OperationResult]],
        model: str | None = None,
        count_results: Callable[[OperationResult], int] | None = None,
    ) -> OperationResult:
        """Measure one logical external call and emit only privacy-safe metadata."""
        started_at = datetime.now(timezone.utc)
        started = time.perf_counter()
        try:
            result = await invoke()
        except ResearchFailure as exc:
            writer(
                operation_signal_payload(
                    OperationSpan(
                        kind=kind,
                        operation=operation,
                        stage=stage.value,
                        component=component,
                        model=model,
                        started_at=started_at,
                        duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
                        outcome=OperationOutcome.FAILED,
                        failure_code=exc.code.value,
                        retryable=exc.retryable,
                    )
                )
            )
            raise
        except Exception:
            writer(
                operation_signal_payload(
                    OperationSpan(
                        kind=kind,
                        operation=operation,
                        stage=stage.value,
                        component=component,
                        model=model,
                        started_at=started_at,
                        duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
                        outcome=OperationOutcome.FAILED,
                        failure_code=FailureCode.PROVIDER_UNAVAILABLE.value,
                        retryable=True,
                    )
                )
            )
            raise
        result_count = count_results(result) if count_results is not None else None
        writer(
            operation_signal_payload(
                OperationSpan(
                    kind=kind,
                    operation=operation,
                    stage=stage.value,
                    component=component,
                    model=model,
                    started_at=started_at,
                    duration_ms=max(0, int((time.perf_counter() - started) * 1000)),
                    outcome=OperationOutcome.SUCCEEDED,
                    result_count=result_count,
                )
            )
        )
        return result

    def _compile(
        self,
        checkpointer: BaseCheckpointSaver[Any] | None,
    ) -> CompiledStateGraph:
        builder = StateGraph(ResearchGraphState)
        builder.add_node("scope_inquiry", self._scope_inquiry)
        builder.add_node("create_plan", self._create_plan)
        builder.add_node("search_track", self._search_track)
        builder.add_node("select_works", self._select_works)
        builder.add_node("read_work", self._read_work)
        builder.add_node("find_gaps", self._find_gaps)
        builder.add_node("read_again", self._read_again)
        builder.add_node("compose_claims", self._compose_claims)
        builder.add_node("verify_claims", self._verify_claims)
        builder.add_node("write_report", self._write_report)
        builder.add_node("publish_report", self._publish_report)
        builder.add_edge(START, "scope_inquiry")
        builder.add_edge("scope_inquiry", "create_plan")
        builder.add_conditional_edges("create_plan", self._dispatch_searches, ["search_track"])
        builder.add_edge("search_track", "select_works")
        builder.add_conditional_edges(
            "select_works", self._dispatch_reading, ["read_work", "find_gaps"]
        )
        builder.add_edge("read_work", "find_gaps")
        builder.add_conditional_edges(
            "find_gaps", self._continue_research, ["search_track", "read_again"]
        )
        builder.add_edge("read_again", "compose_claims")
        builder.add_edge("compose_claims", "verify_claims")
        builder.add_edge("verify_claims", "write_report")
        builder.add_edge("write_report", "publish_report")
        builder.add_edge("publish_report", END)
        return builder.compile(checkpointer=checkpointer, name="abundance-research")

    async def _scope_inquiry(
        self, state: ResearchGraphState, writer: StreamWriter
    ) -> dict[str, Any]:
        command = ResearchCommand.from_payload(state["command"])
        _emit(
            writer,
            ResearchEvent(
                type="inquiry.scoping",
                stage=ResearchStage.INQUIRY,
                message="Prüfe den Rechercheauftrag",
                data={"run_id": command.run_id},
            ),
        )
        # A caller can reuse a checkpoint thread. Clear downstream results
        # before any fallible work so a failed run cannot inherit a report.
        # One language for all steps. Sources in another one would otherwise decide.
        language = command.inquiry.language or language_of(command.inquiry.question)
        inquiry = command.inquiry.model_copy(update={"language": language})
        return {**_CLEAN_STATE, "command": replace(command, inquiry=inquiry).to_payload()}

    async def _create_plan(
        self, state: ResearchGraphState, writer: StreamWriter
    ) -> dict[str, Any]:
        command = ResearchCommand.from_payload(state["command"])
        policy = ResearchCapabilityPolicy(command.mode)

        async def create_plan() -> ResearchPlan:
            proposal = await self._model.create_plan(
                command.inquiry.model_copy(deep=True), model=command.model
            )
            if proposal.inquiry_id != command.inquiry.id:
                raise ResearchFailure(
                    FailureCode.MODEL_OUTPUT_INVALID,
                    "Der Rechercheplan gehört nicht zum aktuellen Auftrag.",
                )
            return proposal

        plan = await self._observe_operation(
            writer,
            kind=OperationKind.MODEL,
            operation="plan.create",
            stage=ResearchStage.PLANNING,
            component=_component_name(self._model, "research-model"),
            model=command.model,
            invoke=create_plan,
            count_results=lambda result: (
                len(result.facets)
                or len(result.research_questions) + len(result.falsification_questions)
            ),
        )
        facets = policy.authorize_facets(plan)
        units = policy.plan_units(facets, list(self._agents), round=1)
        _emit(
            writer,
            ResearchEvent(
                type="plan.created",
                stage=ResearchStage.PLANNING,
                message="Rechercheplan erstellt",
                data={"run_id": command.run_id, "plan": plan.model_dump(mode="json")},
            ),
        )
        self._announce_searches(writer, command, units, round=1)
        return {
            "plan": plan.model_dump(mode="json"),
            "facets": _dump(facets),
            "units": _dump(units),
        }

    @staticmethod
    def _announce_searches(
        writer: StreamWriter,
        command: ResearchCommand,
        units: Sequence[ResearchUnit],
        *,
        round: int,
    ) -> None:
        _emit(
            writer,
            ResearchEvent(
                type="evidence.collection.started",
                stage=ResearchStage.EVIDENCE,
                message=(
                    "Durchsuche alle Wege gleichzeitig"
                    if round == 1
                    else "Suche gezielt nach fehlenden Belegen"
                ),
                data={
                    "run_id": command.run_id,
                    "unit_count": len(units),
                    "round": round,
                    "origins": list(dict.fromkeys(unit.origin.value for unit in units)),
                },
            ),
        )

    def _dispatch_searches(self, state: ResearchGraphState) -> list[Send]:
        return [
            Send("search_track", {"command": state["command"], "unit": unit})
            for unit in state["units"]
            if unit["round"] == state["round"]
        ]

    async def _search_track(
        self, state: ResearchGraphState, writer: StreamWriter
    ) -> dict[str, Any]:
        """Run one query of one track. A failure never affects the other tracks."""
        command = ResearchCommand.from_payload(state["command"])
        unit = ResearchUnit.model_validate(state["unit"])
        agent = self._agents[unit.origin]
        limit = ResearchCapabilityPolicy(command.mode).limits.max_results_per_unit
        scope = {
            "run_id": command.run_id,
            "unit_id": unit.id,
            "origin": unit.origin.value,
            "round": unit.round,
        }

        async def search() -> TrackResult:
            found = await agent.search(unit.model_copy(deep=True), max_results=limit)
            # Validate a copy, so an adapter cannot change the result later.
            result = _validated([found], TrackResult)[0]
            # The dispatched unit owns these fields, even if an adapter omits
            # them. Text and leads share one result limit.
            evidence = [
                record.model_copy(
                    update={
                        "research_unit_id": unit.id,
                        "relation": unit.relation,
                        "origins": [unit.origin],
                    }
                )
                for record in result.evidence[:limit]
            ]
            leads = [
                lead.model_copy(update={"unit_id": unit.id, "origins": [unit.origin]})
                for lead in result.leads[: limit - len(evidence)]
            ]
            return TrackResult(evidence=evidence, leads=leads)

        async with self._gate(command, "web" if unit.origin is Origin.WEB else "local"):
            _emit(
                writer,
                ResearchEvent(
                    type="evidence.search.started",
                    stage=ResearchStage.EVIDENCE,
                    message="Durchsuche Quellen",
                    data={**scope, "query": unit.question, "relation": unit.relation.value},
                ),
            )
            try:
                result = await self._observe_operation(
                    writer,
                    kind=OperationKind.SEARCH,
                    operation="evidence.search",
                    stage=ResearchStage.EVIDENCE,
                    component=_component_name(agent, unit.origin.value),
                    invoke=search,
                    count_results=lambda found: len(found.evidence) + len(found.leads),
                )
            except Exception as exc:
                failure = _as_failure(exc, "Dieser Suchweg ist nicht verfügbar.")
                _emit(
                    writer,
                    ResearchEvent(
                        type="evidence.search.failed",
                        stage=ResearchStage.EVIDENCE,
                        message=failure.public_message,
                        data={**scope, **failure.public_data(command.run_id)},
                    ),
                )
                return {"unit_results": [{"unit_id": unit.id, "failed": True}]}
            finally:
                self._collect_texts(command, agent, unit.id)
        _emit(
            writer,
            ResearchEvent(
                type="evidence.search.completed",
                stage=ResearchStage.EVIDENCE,
                message="Suche abgeschlossen",
                data={
                    **scope,
                    "hit_count": len(result.evidence),
                    "lead_count": len(result.leads),
                },
            ),
        )
        return {
            "unit_results": [
                {"unit_id": unit.id, "failed": False, "result": result.model_dump(mode="json")}
            ]
        }

    async def _select_works(
        self, state: ResearchGraphState, writer: StreamWriter
    ) -> dict[str, Any]:
        """Merge copies, open originals and admit the works of this round."""
        command = ResearchCommand.from_payload(state["command"])
        limits = ResearchCapabilityPolicy(command.mode).limits
        round_number = state["round"]
        admitted = _validated(state["evidence"], EvidenceRecord)
        earlier = _validated(state["excluded_works"], ExcludedWork)
        selection = WorkSelection(
            _validated(state["units"], ResearchUnit),
            admitted,
            notices=self._notices,
            excluded=earlier,
        )
        selection.add_results(
            {
                row["unit_id"]: TrackResult.model_validate(row["result"])
                for row in state["unit_results"]
                if not row["failed"]
            }
        )

        # Before the titles are screened, so that no step is paid for such a work.
        retracted = selection.exclude_retracted()
        attempted = set(state["attempted_leads"])
        budget = limits.max_opened - len(attempted)
        if round_number == 1:
            # Keep room for originals that only the follow-up round will find.
            budget -= limits.max_opened // 4
        await self._screen_works(command, writer, state, selection)
        leads = selection.leads_to_open(attempted, budget) if self._opener else []
        if leads:
            opened = await self._open_leads(command, writer, leads, state)
            selection.add_opened(opened, leads)
            attempted.update(lead.key for lead in leads)
            retracted += selection.exclude_retracted()
        if retracted:
            _emit(
                writer,
                ResearchEvent(
                    type="evidence.excluded",
                    stage=ResearchStage.EVIDENCE,
                    message="Zurückgezogene Arbeiten ausgeschlossen",
                    data={
                        "run_id": command.run_id,
                        "round": round_number,
                        "works": [work.public() for work in retracted],
                    },
                ),
            )

        limit = limits.first_round_works if round_number == 1 else limits.max_works
        if round_number > 1 and self._to_reread(command, state):
            # The missing part of a central study is worth more than one more page.
            limit -= 1
        selected = selection.works_to_read(limit - len(admitted))
        if not selection.known_works() and not selected:
            self._fail_without_evidence(only_retracted=bool(selection.excluded))
        for record in selected:
            _emit(
                writer,
                ResearchEvent(
                    type="evidence.discovered",
                    stage=ResearchStage.EVIDENCE,
                    message="Evidenz aufgenommen",
                    data={
                        "run_id": command.run_id,
                        "round": round_number,
                        "evidence": {
                            "id": record.id,
                            "title": record.title,
                            "url": record.url,
                            "relation": record.relation.value,
                            "source_kind": record.assessment.source_kind.value,
                            "is_primary": record.assessment.is_primary,
                            "published_at": (
                                record.published_at.isoformat() if record.published_at else None
                            ),
                            "origins": [origin.value for origin in record.origins],
                            **({"notice": record.notice.public()} if record.notice else {}),
                        },
                    },
                ),
            )
        _emit(
            writer,
            ResearchEvent(
                type="evidence.review.started",
                stage=ResearchStage.REVIEW,
                message="Lese die Quellen und prüfe Gegenbelege",
                data={
                    "run_id": command.run_id,
                    "round": round_number,
                    "evidence_count": len(selected),
                },
            ),
        )
        return {
            "evidence": _dump([*selection.known_works(), *selected]),
            "pending_works": [record.id for record in selected],
            "attempted_leads": sorted(attempted),
            "excluded_works": _dump(list(selection.excluded.values())),
        }

    async def _screen_works(
        self,
        command: ResearchCommand,
        writer: StreamWriter,
        state: ResearchGraphState,
        selection: WorkSelection,
    ) -> None:
        """Leave out unrelated titles before paying for their text.

        If the screening fails, the order by search rank still applies.
        """
        candidates = selection.unread()
        if not candidates or not self._within_soft_limits(command):
            return
        model = self._reading_model_alias or command.model
        async with self._gate(command, "model"):
            try:
                screening = await self._observe_operation(
                    writer,
                    kind=OperationKind.MODEL,
                    operation="works.screen",
                    stage=ResearchStage.EVIDENCE,
                    component=_component_name(self._model, "research-model"),
                    model=model,
                    invoke=lambda: self._model.screen_works(
                        command.inquiry.model_copy(deep=True),
                        _validated(state["facets"], ResearchFacet),
                        candidates,
                        model=model,
                    ),
                    count_results=lambda result: len(result.studies) + len(result.reports),
                )
            except Exception:
                return
        # A first round without any work could not report what is missing.
        if screening.studies or screening.reports or state["round"] > 1:
            selection.screen(screening)

    async def _open_leads(
        self,
        command: ResearchCommand,
        writer: StreamWriter,
        leads: Sequence[Lead],
        state: ResearchGraphState,
    ) -> dict[str, EvidenceRecord]:
        limits = ResearchCapabilityPolicy(command.mode).limits
        opener = self._opener
        assert opener is not None
        # A long original answers several facets, in the language of its text.
        questions = list(
            dict.fromkeys(
                text
                for unit in _validated(state["units"], ResearchUnit)
                if unit.origin is not Origin.CATALOG
                for text in (unit.question, unit.intent)
                if text
            )
        )

        async def open_originals() -> dict[str, EvidenceRecord]:
            found = await opener.open(
                [lead.model_copy(deep=True) for lead in leads],
                # Both rounds share this budget equally.
                max_fallbacks=limits.max_title_searches // 2,
                questions=questions,
            )
            keys = [lead.key for lead in leads if lead.key in found]
            return dict(zip(keys, _validated([found[key] for key in keys], EvidenceRecord), strict=True))

        async with self._gate(command, "web"):
            try:
                opened = await self._observe_operation(
                    writer,
                    kind=OperationKind.SEARCH,
                    operation="evidence.open",
                    stage=ResearchStage.EVIDENCE,
                    component=_component_name(opener, "lead-opener"),
                    invoke=open_originals,
                    count_results=len,
                )
            except Exception:
                # The operation already carries the failure. Search results that
                # include public text remain usable.
                opened = {}
        for unit_id in {lead.unit_id for lead in leads}:
            self._collect_texts(command, opener, unit_id)
        _emit(
            writer,
            ResearchEvent(
                type="evidence.opening.completed",
                stage=ResearchStage.EVIDENCE,
                message="Originale zu lokalen Funden geöffnet",
                data={
                    "run_id": command.run_id,
                    "round": state["round"],
                    "lead_count": len(leads),
                    "opened_count": len(opened),
                },
            ),
        )
        return opened

    def _fail_without_evidence(self, *, only_retracted: bool) -> None:
        if only_retracted:
            raise ResearchFailure(
                FailureCode.PROVIDER_UNAVAILABLE,
                "Alle nutzbaren Funde sind zurückgezogene Arbeiten. Ein Bericht wäre nicht belegt.",
            )
        if Origin.WEB not in self._agents:
            # The same corpus returns the same result. Do not suggest a retry
            # that would only pay for another plan.
            raise ResearchFailure(
                FailureCode.PROVIDER_UNAVAILABLE,
                "Aus dem lokalen Korpus konnte keine passende Belegstelle aufgenommen werden.",
            )
        raise ResearchFailure(
            FailureCode.PROVIDER_UNAVAILABLE,
            "Es konnte keine belastbare Evidenz aufgenommen werden.",
            retryable=True,
        )

    def _dispatch_reading(self, state: ResearchGraphState) -> list[Send] | str:
        pending = set(state["pending_works"])
        works = [record for record in state["evidence"] if record["id"] in pending]
        return [
            Send(
                "read_work",
                {"command": state["command"], "facets": state["facets"], "work": record},
            )
            for record in works
        ] or "find_gaps"

    async def _read_work(
        self, state: ResearchGraphState, writer: StreamWriter
    ) -> dict[str, Any]:
        """Extract findings from one work. An unreadable work stays without findings."""
        command = ResearchCommand.from_payload(state["command"])
        record = EvidenceRecord.model_validate(state["work"])
        questions = [facet["question"] for facet in state["facets"]]
        model = self._reading_model_alias or command.model

        async def read() -> WorkReading:
            reading = await self._model.read_work(
                command.inquiry.model_copy(deep=True),
                record.model_copy(deep=True),
                questions,
                model=model,
            )
            return bind_findings(record, _validated([reading], WorkReading)[0])

        async with self._gate(command, "model"):
            try:
                reading = await self._observe_operation(
                    writer,
                    kind=OperationKind.MODEL,
                    operation="evidence.read",
                    stage=ResearchStage.REVIEW,
                    component=_component_name(self._model, "research-model"),
                    model=model,
                    invoke=read,
                    count_results=lambda result: len(result.findings),
                )
            except Exception as exc:
                failure = _as_failure(exc, "Der Modellanbieter ist nicht verfügbar.")
                return {
                    "readings": [
                        {
                            "evidence_id": record.id,
                            "failure_code": failure.code.value,
                            "retryable": failure.retryable,
                        }
                    ]
                }
        return {
            "readings": [
                {"evidence_id": record.id, "reading": reading.model_dump(mode="json")}
            ]
        }

    def _to_reread(
        self, command: ResearchCommand, state: ResearchGraphState
    ) -> tuple[EvidenceRecord, list[OpenPoint]] | None:
        queries: dict[str, list[str]] = {}
        for unit in state["units"]:
            queries.setdefault(unit["facet_id"], []).append(unit["question"])
        return work_to_reread(
            self._runs[command.run_id].texts,
            self._findings(state),
            _validated(state["evidence"], EvidenceRecord),
            _validated(state["facets"], ResearchFacet),
            queries,
        )

    async def _read_again(
        self, state: ResearchGraphState, writer: StreamWriter
    ) -> dict[str, Any]:
        """Read the central original once more for what its first reading left open.

        It takes the place of one other work, sends no request to the web and may
        fail without losing anything.
        """
        command = ResearchCommand.from_payload(state["command"])
        limits = ResearchCapabilityPolicy(command.mode).limits
        if len(state["readings"]) >= limits.max_works or not self._within_soft_limits(command):
            return {}
        target = self._to_reread(command, state)
        if target is None:
            return {}
        record, points = target
        text = self._runs[command.run_id].texts[record.id]
        passages = await asyncio.to_thread(
            focus, text, [item for point in points for item in point.search]
        )
        view = record.model_copy(update={"excerpt": passages.text})
        wider = record.model_copy(update={"excerpt": widen(text, record.excerpt, passages)})
        model = self._reading_model_alias or command.model
        first = next(
            item for item in self._readings(state) if item.assessment.evidence_id == record.id
        )

        async def read() -> WorkReading:
            reading = await self._model.read_work(
                command.inquiry.model_copy(deep=True),
                view.model_copy(deep=True),
                [facet["question"] for facet in state["facets"]],
                model=model,
                open_points=[point.note for point in points],
            )
            return bind_findings(wider, _validated([reading], WorkReading)[0])

        async with self._gate(command, "model"):
            try:
                second = await self._observe_operation(
                    writer,
                    kind=OperationKind.MODEL,
                    operation="evidence.reread",
                    stage=ResearchStage.REVIEW,
                    component=_component_name(self._model, "research-model"),
                    model=model,
                    invoke=read,
                    count_results=lambda result: len(result.findings),
                )
            except Exception:
                return {"second_reading": {"open_points": len(points), "failed": 1}}
        merged = merge_readings(first, second, points, wider)
        kept = {finding.id for finding in merged.findings}
        evidence = [wider if item["id"] == record.id else item for item in state["evidence"]]
        return {
            "evidence": _dump(_validated(evidence, EvidenceRecord)),
            "readings": Overwrite(
                [
                    row | {"reading": merged.model_dump(mode="json")}
                    if row["evidence_id"] == record.id and "reading" in row
                    else row
                    for row in state["readings"]
                ]
            ),
            "evidence_assessments": [
                merged.assessment.model_dump(mode="json")
                if item["evidence_id"] == record.id
                else item
                for item in state["evidence_assessments"]
            ],
            "second_reading": {
                "open_points": len(points),
                "added": len(kept - {finding.id for finding in first.findings}),
                "replaced": sum(finding.id not in kept for finding in first.findings),
                "failed": 0,
            },
        }

    async def _find_gaps(
        self, state: ResearchGraphState, writer: StreamWriter
    ) -> dict[str, Any]:
        """Measure the reading and request at most one follow-up round."""
        command = ResearchCommand.from_payload(state["command"])
        policy = ResearchCapabilityPolicy(command.mode)
        evidence = _validated(state["evidence"], EvidenceRecord)
        readings = self._readings(state)
        failures = [row for row in state["readings"] if "failure_code" in row]
        if not readings and failures:
            raise ResearchFailure(
                FailureCode(failures[0]["failure_code"]),
                "Keine der gefundenen Quellen konnte ausgewertet werden.",
                retryable=any(row["retryable"] for row in failures),
            )
        assessments, summary = evaluate_evidence_assessments(
            evidence, [reading.assessment for reading in readings]
        )
        read = {assessment.evidence_id for assessment in assessments}
        evidence = [
            record.model_copy(update={"read": record.id in read})
            for record in mark_secondary(evidence, readings)
        ]
        if failures and summary.failure_code is None:
            summary = summary.model_copy(update={"failure_code": failures[0]["failure_code"]})

        round_number = state["round"]
        facets = _validated(state["facets"], ResearchFacet)
        follow_up: list[ResearchFacet] = []
        # Both fields stay out if no review ran, because nothing is known then.
        review: dict[str, Any] = {}
        # Repeating a search in the same offline corpus cannot close a gap.
        if round_number == 1 and Origin.WEB in self._agents and self._within_soft_limits(command):
            gaps = await self._request_gaps(
                command, writer, state, evidence, policy.limits.max_gaps
            )
            review = {"gap_review_failed": gaps is None}
            follow_up = policy.authorize_gaps(gaps or [], facets)
            if gaps is not None:
                review["gap_count"] = len(follow_up)
        _emit(
            writer,
            ResearchEvent(
                type="evidence.assessment.completed",
                stage=ResearchStage.REVIEW,
                message=f"{summary.assessed_count} von {summary.evidence_count} Quellen ausgewertet",
                data={"run_id": command.run_id, "summary": summary.model_dump(mode="json")},
            ),
        )
        _emit(
            writer,
            ResearchEvent(
                type="review.completed",
                stage=ResearchStage.REVIEW,
                message=(
                    "Fehlende Belege benannt"
                    if follow_up
                    else "Auswertung der Quellen abgeschlossen"
                    if not review.get("gap_review_failed")
                    else "Die Suche nach Beleglücken ist ausgefallen"
                ),
                data={
                    "run_id": command.run_id,
                    "round": round_number,
                    **review,
                    "follow_up_count": len(follow_up) * len(self._agents),
                },
            ),
        )
        update: dict[str, Any] = {
            "evidence": _dump(evidence),
            "evidence_assessments": _dump(assessments),
            "evidence_assessment_summary": summary.model_dump(mode="json"),
            "pending_works": [],
        }
        if follow_up:
            units = policy.plan_units(follow_up, list(self._agents), round=2)
            self._announce_searches(writer, command, units, round=2)
            update |= {
                "round": 2,
                "facets": [*state["facets"], *_dump(follow_up)],
                "units": [*state["units"], *_dump(units)],
            }
        return update

    async def _request_gaps(
        self,
        command: ResearchCommand,
        writer: StreamWriter,
        state: ResearchGraphState,
        evidence: Sequence[EvidenceRecord],
        max_gaps: int,
    ) -> list[ResearchFacet] | None:
        facets = _validated(state["facets"], ResearchFacet)

        async def find() -> list[ResearchFacet]:
            gaps = await self._model.find_gaps(
                command.inquiry.model_copy(deep=True),
                ResearchPlan.model_validate(state["plan"]),
                [record.model_copy(deep=True) for record in evidence],
                withhold_second_hand(self._findings(state), evidence, facets),
                max_gaps=max_gaps,
                model=command.model,
            )
            return _validated(gaps, ResearchFacet)

        try:
            return await self._observe_operation(
                writer,
                kind=OperationKind.MODEL,
                operation="evidence.gaps",
                stage=ResearchStage.REVIEW,
                component=_component_name(self._model, "research-model"),
                model=command.model,
                invoke=find,
                count_results=len,
            )
        except Exception:
            # The evidence at hand still supports a report without this review.
            return None

    def _continue_research(self, state: ResearchGraphState) -> list[Send] | str:
        searched = {row["unit_id"] for row in state["unit_results"]}
        return [
            send for send in self._dispatch_searches(state) if send.arg["unit"]["id"] not in searched
        ] or "read_again"

    @staticmethod
    def _readings(state: ResearchGraphState) -> list[WorkReading]:
        return [
            WorkReading.model_validate(row["reading"])
            for row in state["readings"]
            if "reading" in row
        ]

    def _findings(self, state: ResearchGraphState) -> list[Finding]:
        """Return findings in source order, without works judged irrelevant."""
        by_work = {
            reading.assessment.evidence_id: reading.findings
            for reading in self._readings(state)
            if reading.assessment.relation is not AssessedEvidenceRelation.IRRELEVANT
        }
        return [
            finding for record in state["evidence"] for finding in by_work.get(record["id"], [])
        ]

    async def _compose_claims(
        self, state: ResearchGraphState, writer: StreamWriter
    ) -> dict[str, Any]:
        command = ResearchCommand.from_payload(state["command"])
        policy = ResearchCapabilityPolicy(command.mode)
        evidence = _validated(state["evidence"], EvidenceRecord)
        facets = _validated(state["facets"], ResearchFacet)
        found = self._findings(state)
        findings = withhold_second_hand(found, evidence, facets)
        _emit(
            writer,
            ResearchEvent(
                type="synthesis.started",
                stage=ResearchStage.SYNTHESIS,
                message="Formuliere Aussagen aus den Befunden",
                data={
                    "run_id": command.run_id,
                    "finding_count": len(findings),
                    # It shows whether an answer was already missing before the editor.
                    "coverage": describe_coverage(
                        findings, evidence, facets, len(state["plan"]["facets"])
                    ),
                    "withheld_finding_count": len(found) - len(findings),
                    "unassigned_finding_count": sum(
                        finding.question not in {facet.question for facet in facets}
                        for finding in findings
                    ),
                    "dropped_findings": count_dropped(self._readings(state)),
                    **(
                        {"second_reading": state["second_reading"]}
                        if state.get("second_reading")
                        else {}
                    ),
                    "weakened_finding_count": sum(
                        reading.weakened for reading in self._readings(state)
                    ),
                },
            ),
        )
        if not findings:
            return {"claims": []}

        async def compose() -> list[Claim]:
            claims = await self._model.compose_claims(
                command.inquiry.model_copy(deep=True),
                # Follow-up questions count as much as those of the first plan.
                ResearchPlan.model_validate({**state["plan"], "facets": state["facets"]}),
                [record.model_copy(deep=True) for record in evidence],
                [finding.model_copy(deep=True) for finding in findings],
                max_claims=policy.limits.max_claims,
                model=command.model,
            )
            return bind_claims(_validated(claims, Claim), evidence)

        unedited = False
        try:
            claims = await self._observe_operation(
                writer,
                kind=OperationKind.MODEL,
                operation="claims.compose",
                stage=ResearchStage.SYNTHESIS,
                component=_component_name(self._model, "research-model"),
                model=command.model,
                invoke=compose,
                count_results=len,
            )
        except ResearchFailure as exc:
            if exc.code is not FailureCode.MODEL_OUTPUT_INVALID:
                raise
            # The findings are read and bound. An unusable answer must not discard them.
            unedited = True
            claims = claims_from_findings(findings, evidence, facets, policy.limits.max_claims)
        titles = original_titles(evidence)
        claims = policy.bound_claims(
            [
                self._plain_wording(claim, exact_titles(claim.statement, titles), evidence)
                for claim in complete_claims(
                    claims, findings, evidence, facets, policy.limits.max_claims
                )
            ]
        )
        claims = await self._settle_wording(command, writer, claims, evidence, findings)
        # Last, because an objection may repeat the final wording of a claim.
        return {
            "claims": _dump(place_objections(claims, findings, facets)),
            "unedited": unedited,
        }

    @staticmethod
    def _plain_wording(
        claim: Claim, statement: str, evidence: Sequence[EvidenceRecord]
    ) -> Claim:
        """Set a statement without qualifiers that no source uses and without repetition."""
        source = " ".join(
            f"{record.title}. {record.excerpt}"
            for record in evidence
            if record.id in claim.evidence_ids
        )
        plain = without_restated_change(without_unstated_scope(statement, source))
        return claim.model_copy(update={"statement": plain})

    async def _settle_wording(
        self,
        command: ResearchCommand,
        writer: StreamWriter,
        claims: list[Claim],
        evidence: Sequence[EvidenceRecord],
        findings: Sequence[Finding],
    ) -> list[Claim]:
        """Ask once for a wording in the right language, with right units and no extra details.

        A claim that keeps a wrong unit is published with a note and never verified,
        because the source can contain the same mistake and would seem to confirm it.
        A claim that keeps its extra details is verified as it is.
        """
        language = command.inquiry.language
        remarks: dict[str, str] = {}
        bare: dict[str, MissingUnit] = {}
        overloaded: dict[str, str] = {}
        for claim in claims:
            if issue := claim_unit_issue(claim.statement, claim.evidence_ids, evidence):
                remarks[claim.id] = issue.explain(german=False)
                if isinstance(issue, MissingUnit):
                    bare[claim.id] = issue
                    remarks[claim.id] += (
                        " Give this unit."
                        if issue.percent_in_source
                        else " Leave these values out and never write that a unit is missing."
                    )
            elif len(claim.quotes) == 1:
                # One passage has to establish the whole sentence. A sample size or a
                # year from another page has made correct results fail.
                [passage] = claim.quotes.values()
                if extra := foreign_numbers(claim.statement, passage):
                    overloaded[claim.id] = passage
                    remarks[claim.id] = (
                        f"The passage does not state {', '.join(extra)}. Leave out these details "
                        "and keep the result with all its other figures."
                    )
        foreign = {c.id for c in claims if is_other_language(c.statement, language)}
        for claim in claims:
            if claim.id in foreign:
                overloaded.setdefault(claim.id, " ".join(claim.quotes.values()))
                remarks[claim.id] = " ".join(
                    [
                        remarks.get(claim.id, ""),
                        f"The sentence has the wrong language. Write it in {language_name(language)}.",
                    ]
                ).strip()

        def in_language(settled: list[Claim]) -> list[Claim]:
            # The reader may have worded the same finding in the right language.
            own = {
                (f.evidence_id, f.quote): f.statement
                for f in findings
                if not is_other_language(f.statement, language)
            }
            return [
                claim.model_copy(update={"statement": known})
                if claim.id in foreign
                and is_other_language(claim.statement, language)
                and len(claim.quotes) == 1
                and (known := own.get(next(iter(claim.quotes.items()))))
                else claim
                for claim in settled
            ]

        if not remarks or not self._within_soft_limits(command):
            return in_language(claims)

        async def reword() -> dict[str, str]:
            proposed = await self._model.repair_claims(
                command.inquiry.model_copy(deep=True),
                [claim.model_copy(deep=True) for claim in claims if claim.id in remarks],
                [],
                model=command.model,
                remarks=remarks,
            )
            asked = {claim.id: claim for claim in claims if claim.id in remarks}
            worded = {
                claim.id: self._plain_wording(
                    asked[claim.id], claim.statement.strip(), evidence
                ).statement
                for claim in _validated(proposed, Claim)
                if claim.id in asked and claim.statement.strip()
            }
            return {
                ref: statement
                for ref, statement in worded.items()
                if not claim_unit_issue(statement, asked[ref].evidence_ids, evidence)
                and (ref not in bare or bare[ref].settled_by(statement))
                and not is_other_language(statement, language)
                and (
                    ref not in overloaded
                    or keeps_core(statement, asked[ref].statement, overloaded[ref])
                )
            }

        try:
            statements = await self._observe_operation(
                writer,
                kind=OperationKind.MODEL,
                operation="claims.units",
                stage=ResearchStage.SYNTHESIS,
                component=_component_name(self._model, "research-model"),
                model=command.model,
                invoke=reword,
                count_results=len,
            )
        except Exception:
            return in_language(claims)
        return in_language(
            [
                claim.model_copy(update={"statement": statements.get(claim.id, claim.statement)})
                for claim in claims
            ]
        )

    async def _verify_claims(
        self, state: ResearchGraphState, writer: StreamWriter
    ) -> dict[str, Any]:
        """Check every pair, repair unsupported claims once and settle verdicts."""
        command = ResearchCommand.from_payload(state["command"])
        limits = ResearchCapabilityPolicy(command.mode).limits
        evidence = _validated(state["evidence"], EvidenceRecord)
        claims = _validated(state["claims"], Claim)
        draft = ResearchReport(
            inquiry_id=command.inquiry.id, title="", summary="", claims=claims, evidence=evidence
        )
        if self._verifier is None:
            # Without a trusted check no claim may look confirmed.
            settled = draft.model_copy(update={"claims": apply_verdicts(draft, [])})
            summary = unavailable_verification_summary(settled, status=VerificationStatus.DISABLED)
            return {
                "claims": _dump(settled.claims),
                "claim_verification_summary": summary.model_dump(mode="json"),
            }

        _emit(
            writer,
            ResearchEvent(
                type="claim.verification.started",
                stage=ResearchStage.VERIFICATION,
                message="Prüfe jede Aussage gegen ihre Belege",
                data={"run_id": command.run_id, "claim_count": len(claims)},
            ),
        )
        rows: list[ClaimEvidenceVerification] = []
        failure: FailureCode | None = None
        # The source of a wrong unit would confirm it. Such claims stay unchecked.
        sound = [
            claim
            for claim in claims
            if not claim_unit_issue(claim.statement, claim.evidence_ids, evidence)
        ]
        settled_claims = {claim.id: claim for claim in apply_verdicts(draft, [])}
        if sound:
            room = limits.first_pass_pairs - sum(len(claim.evidence_ids) for claim in sound)
            objections = [
                item
                for item in counter_claims(sound, room)
                if not claim_unit_issue(item.statement, item.evidence_ids, evidence)
            ]
            checked = draft.model_copy(update={"claims": [*sound, *objections]})
            rows, failure = await self._verify(command, writer, checked)
            answered = apply_verdicts(checked, rows)[: len(sound)]
            spent = sum(len(claim.evidence_ids) for claim in [*sound, *objections])
            answered, rows, failure = await self._repair(
                command, writer, draft, answered, rows, failure, limits.max_pairs - spent
            )
            settled_claims |= {claim.id: claim for claim in answered}
        claims = [settled_claims[claim.id] for claim in claims]
        # Report exactly the pairs that remain in the published claims.
        settled = draft.model_copy(update={"claims": claims})
        if claims and not rows and failure is not None:
            bound, summary = rows, unavailable_verification_summary(
                settled, status=VerificationStatus.UNAVAILABLE, failure_code=failure.value
            )
        else:
            bound, summary = evaluate_claim_verifications(
                settled, PartialClaimVerifications(rows, failure) if failure else rows
            )
        _emit(
            writer,
            ResearchEvent(
                type="claim.verification.completed",
                stage=ResearchStage.VERIFICATION,
                message="Gegenprüfung abgeschlossen",
                data={"run_id": command.run_id, "summary": summary.model_dump(mode="json")},
            ),
        )
        return {
            "claims": _dump(claims),
            "claim_verifications": _dump(bound),
            "claim_verification_summary": summary.model_dump(mode="json"),
        }

    async def _verify(
        self,
        command: ResearchCommand,
        writer: StreamWriter,
        report: ResearchReport,
    ) -> tuple[list[ClaimEvidenceVerification], FailureCode | None]:
        """Return only verdicts bound to these exact claims and passages."""
        verifier = self._verifier
        assert verifier is not None
        model = self._verification_model_alias or command.model

        async def verify() -> tuple[list[ClaimEvidenceVerification], FailureCode | None]:
            rows = await verifier.verify_claims(
                command.inquiry.model_copy(deep=True), report.model_copy(deep=True), model=model
            )
            code = rows.failure_code if isinstance(rows, PartialClaimVerifications) else None
            bound, _ = evaluate_claim_verifications(
                report, _validated(rows, ClaimEvidenceVerification)
            )
            return bound, code

        try:
            return await self._observe_operation(
                writer,
                kind=OperationKind.MODEL,
                operation="claim.verify",
                stage=ResearchStage.VERIFICATION,
                component=_component_name(verifier, "claim-verification"),
                model=model,
                invoke=verify,
                count_results=lambda result: len(result[0]),
            )
        except Exception as exc:
            return [], _as_failure(exc, "Die Gegenprüfung ist nicht verfügbar.").code

    async def _repair(
        self,
        command: ResearchCommand,
        writer: StreamWriter,
        draft: ResearchReport,
        claims: list[Claim],
        rows: list[ClaimEvidenceVerification],
        failure: FailureCode | None,
        remaining_pairs: int,
    ) -> tuple[list[Claim], list[ClaimEvidenceVerification], FailureCode | None]:
        """Narrow unsupported claims once. Keep a new wording only if it is supported."""
        weak = [
            claim
            for claim in claims
            if claim.verdict in {ClaimVerdict.INSUFFICIENT, ClaimVerdict.CONTRADICTS}
        ]
        if not weak or remaining_pairs <= 0 or not self._within_soft_limits(command):
            return claims, rows, failure

        async def repair() -> list[Claim]:
            ids = {claim.id for claim in weak}
            proposed = await self._model.repair_claims(
                command.inquiry.model_copy(deep=True),
                [claim.model_copy(deep=True) for claim in weak],
                [row.model_copy(deep=True) for row in rows if row.claim_id in ids],
                model=command.model,
            )
            before = {claim.id: claim for claim in weak}
            statements = {
                claim.id: self._plain_wording(
                    before[claim.id], claim.statement.strip(), draft.evidence
                ).statement
                for claim in _validated(proposed, Claim)
                if claim.id in before
            }
            # Only the wording may change. Take citations from the checked claim.
            return [
                claim.model_copy(
                    update={"statement": statements[claim.id], "evidence_ids": claim.evidence_ids[:1]}
                )
                for claim in weak
                if claim.evidence_ids
                and statements.get(claim.id)
                and statements[claim.id] != claim.statement
                and not is_other_language(statements[claim.id], command.inquiry.language)
                and not claim_unit_issue(
                    statements[claim.id], claim.evidence_ids[:1], draft.evidence
                )
            ][:remaining_pairs]

        try:
            repaired = await self._observe_operation(
                writer,
                kind=OperationKind.MODEL,
                operation="claims.repair",
                stage=ResearchStage.VERIFICATION,
                component=_component_name(self._model, "research-model"),
                model=command.model,
                invoke=repair,
                count_results=len,
            )
        except Exception:
            return claims, rows, failure
        if not repaired:
            return claims, rows, failure
        attempt = draft.model_copy(update={"claims": repaired})
        checked, _ = await self._verify(command, writer, attempt)
        accepted = {
            claim.id: claim
            for claim in apply_verdicts(attempt, checked)
            if claim.verdict is ClaimVerdict.SUPPORTS
        }
        return (
            [accepted.get(claim.id, claim) for claim in claims],
            [
                *(row for row in rows if row.claim_id not in accepted),
                *(row for row in checked if row.claim_id in accepted),
            ],
            failure,
        )

    async def _write_report(
        self, state: ResearchGraphState, writer: StreamWriter
    ) -> dict[str, Any]:
        """Let the model summarize confirmed claims, then bind the final report."""
        command = ResearchCommand.from_payload(state["command"])
        plan = ResearchPlan.model_validate(state["plan"])
        claims = _validated(state["claims"], Claim)
        confirmed = [claim for claim in claims if claim.verdict is ClaimVerdict.SUPPORTS]
        unconfirmed = [claim for claim in claims if claim not in confirmed]
        searched = [facet["question"] for facet in state["facets"]]
        _emit(
            writer,
            ResearchEvent(
                type="report.writing.started",
                stage=ResearchStage.REPORT,
                message="Schreibe die Zusammenfassung aus bestätigten Aussagen",
                data={"run_id": command.run_id, "confirmed_claim_count": len(confirmed)},
            ),
        )
        german = (command.inquiry.language or "de")[:2] == "de"
        text = ReportText(title=plan.objective[:300], summary="")
        if confirmed:
            try:
                text = await self._observe_operation(
                    writer,
                    kind=OperationKind.MODEL,
                    operation="report.write",
                    stage=ResearchStage.REPORT,
                    component=_component_name(self._model, "research-model"),
                    model=command.model,
                    invoke=lambda: self._model.write_report(
                        command.inquiry.model_copy(deep=True),
                        # The writer may repeat objections as facts.
                        [claim.model_copy(deep=True) for claim in confirmed_only(confirmed)],
                        [claim.model_copy(deep=True) for claim in unconfirmed],
                        searched,
                        model=command.model,
                    ),
                )
            except Exception:
                # The checked claims are paid for and complete without prose.
                pass
        evidence = order_evidence(_validated(state["evidence"], EvidenceRecord), claims)
        # A failed writer and a draft with no usable sentence share the same fallback.
        # Without confirmed claims the report contract explains what is missing.
        summary = exact_titles(text.summary, original_titles(evidence)) or summary_from_claims(
            confirmed, evidence, german=german
        )
        report = finalize_report(
            ResearchReport(
                inquiry_id=command.inquiry.id,
                title=text.title,
                summary=summary,
                claims=[*confirmed, *unconfirmed],
                evidence=evidence,
                open_questions=[
                    *([unedited_question(german)] if state["unedited"] else []),
                    *text.open_questions,
                    *unread_question(evidence, german=german),
                ],
                tracks=summarize_tracks(
                    list(self._agents),
                    _validated(state["units"], ResearchUnit),
                    state["unit_results"],
                    evidence,
                    claims,
                ),
                excluded=_validated(state["excluded_works"], ExcludedWork),
                notices=None if self._notices is None else self._notices.check,
                confidence=Confidence.HIGH,
            ),
            inquiry_id=command.inquiry.id,
            evidence=evidence,
            language=command.inquiry.language or "de",
        )
        return {"report": report.model_dump(mode="json")}

    async def _publish_report(
        self,
        state: ResearchGraphState,
        writer: StreamWriter,
    ) -> dict[str, Any]:
        """Publish the bound report together with privacy-safe quality metrics."""
        command = ResearchCommand.from_payload(state["command"])
        report = ResearchReport.model_validate(state["report"])
        assessment_summary = EvidenceAssessmentSummary.model_validate(
            state["evidence_assessment_summary"]
        )
        verification_summary = ClaimVerificationSummary.model_validate(
            state["claim_verification_summary"]
        )
        evaluation = evaluate_report(report).model_copy(
            update={
                "evidence_assessment": assessment_summary,
                "claim_verification": verification_summary,
            }
        )
        data: dict[str, Any] = {
            "run_id": command.run_id,
            "content": report.markdown,
            "report": public_report_payload(report),
            "evaluation": evaluation.model_dump(mode="json"),
        }
        # These are the already bound pairs, never inferred from aggregate
        # counts. Keep private details outside both shareable objects.
        if command.include_claim_checks and verification_summary.status in {
            VerificationStatus.COMPLETE,
            VerificationStatus.PARTIAL,
        }:
            data["claim_checks"] = [
                {
                    "claim_id": row["claim_id"],
                    "evidence_id": row["evidence_id"],
                    "verdict": row["verdict"],
                    "has_exact_quote": row["quote"] is not None,
                }
                for row in state["claim_verifications"]
            ]
        _emit(
            writer,
            ResearchEvent(
                type="report.completed",
                stage=ResearchStage.REPORT,
                message="Recherchebericht abgeschlossen",
                data=data,
            ),
        )
        _emit(
            writer,
            ResearchEvent(
                type="run.completed",
                message="Recherche abgeschlossen",
                data={
                    "run_id": command.run_id,
                    "evidence_count": len(report.evidence),
                    "claim_count": len(report.claims),
                },
            ),
        )
        return {"evaluation": evaluation.model_dump(mode="json")}
