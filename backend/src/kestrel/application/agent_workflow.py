"""LangGraph corrective RAG agent workflow with bounded retry and PII-safe OTel tracing."""

from __future__ import annotations

import math
import time
from collections.abc import AsyncIterator, Sequence
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from opentelemetry import trace
from pydantic import BaseModel, Field

from kestrel.adapters.telemetry import MetricsBundle
from kestrel.application.hybrid_query_service import HybridQueryService
from kestrel.application.prompts import ABSTENTION_ANSWER, validate_and_bind_citations
from kestrel.domain.models import AbstentionReason, GroundedResponse, RetrievedCandidate
from kestrel.domain.ports import LLMPort, RerankerPort


class AgentStep(BaseModel):
    """Non-PII telemetry snapshot emitted after each LangGraph node executes."""

    node: str
    attempt: int = Field(ge=1)
    candidate_count: int = Field(ge=0)
    mean_rrf: float | None = None
    duration_ms: float = 0.0
    detail: str | None = None


class AgentRunResult(BaseModel):
    """Final grounded response plus step trace and aggregate execution metadata."""

    response: GroundedResponse
    steps: list[AgentStep]
    candidates_considered: int = Field(ge=0)
    duration_ms: float = Field(ge=0.0)
    trace_id: str | None = None


class AgentState(TypedDict):
    """Typed LangGraph state flowing through the corrective RAG workflow."""

    original_query: str
    active_query: str
    metadata_filter: dict[str, Any] | None
    attempt: int
    candidates: list[RetrievedCandidate]
    response: GroundedResponse | None
    steps: list[AgentStep]
    transport: str
    top_k: int


_RetrieveEdge = Literal["reformulate", "rerank", "abstain", "generate"]
_RerankEdge = Literal["abstain", "generate"]


def _mean_rrf(candidates: Sequence[RetrievedCandidate]) -> float | None:
    if not candidates:
        return None
    return sum(candidate.rrf_score for candidate in candidates) / len(candidates)


def _trace_id_from_span(span: trace.Span) -> str | None:
    span_context = span.get_span_context()
    if span_context.is_valid:
        return format(span_context.trace_id, "032x")
    return None


def _count_candidates_considered(steps: Sequence[AgentStep]) -> int:
    return sum(step.candidate_count for step in steps if step.node == "retrieve")


class AgentWorkflow:
    """Corrective LangGraph RAG workflow enforcing bounded retries and citation checks."""

    def __init__(
        self,
        *,
        query_service: HybridQueryService,
        llm: LLMPort,
        reranker: RerankerPort | None = None,
        enable_reranker: bool = False,
        metrics: MetricsBundle | None = None,
        tracer: trace.Tracer | None = None,
        max_attempts: int = 2,
        min_candidates: int = 2,
        min_mean_rrf: float = 0.008,
        rerank_top_k: int = 5,
        rerank_score_threshold: float = -5.0,
        retrieval_top_k: int = 20,
    ) -> None:
        if isinstance(max_attempts, bool) or max_attempts < 1:
            raise ValueError(f"max_attempts must be >= 1, got {max_attempts!r}.")
        if isinstance(min_candidates, bool) or min_candidates < 1:
            raise ValueError(f"min_candidates must be >= 1, got {min_candidates!r}.")
        if isinstance(min_mean_rrf, bool) or not math.isfinite(min_mean_rrf) or min_mean_rrf < 0.0:
            raise ValueError(f"min_mean_rrf must be a finite float >= 0.0, got {min_mean_rrf!r}.")
        if isinstance(rerank_top_k, bool) or rerank_top_k < 1:
            raise ValueError(f"rerank_top_k must be >= 1, got {rerank_top_k!r}.")
        if isinstance(retrieval_top_k, bool) or retrieval_top_k < 1:
            raise ValueError(f"retrieval_top_k must be >= 1, got {retrieval_top_k!r}.")

        self._query_service = query_service
        self._llm = llm
        self._reranker = reranker
        self._enable_reranker = enable_reranker
        self._metrics = metrics
        self._tracer = tracer or trace.get_tracer("kestrel.application.agent_workflow")
        self._max_attempts = max_attempts
        self._min_candidates = min_candidates
        self._min_mean_rrf = float(min_mean_rrf)
        self._rerank_top_k = rerank_top_k
        self._rerank_score_threshold = float(rerank_score_threshold)
        self._retrieval_top_k = retrieval_top_k
        self._graph = self._compile_graph()

    def _compile_graph(self) -> Any:
        builder: StateGraph[AgentState] = StateGraph(AgentState)
        builder.add_node("retrieve", self._retrieve_node)
        builder.add_node("reformulate", self._reformulate_node)
        builder.add_node("rerank", self._rerank_node)
        builder.add_node("abstain", self._abstain_node)
        builder.add_node("generate", self._generate_node)

        builder.add_edge(START, "retrieve")
        builder.add_conditional_edges(
            "retrieve",
            self._after_retrieve,
            {
                "reformulate": "reformulate",
                "rerank": "rerank",
                "abstain": "abstain",
                "generate": "generate",
            },
        )
        builder.add_edge("reformulate", "retrieve")
        builder.add_conditional_edges(
            "rerank",
            self._after_rerank,
            {
                "abstain": "abstain",
                "generate": "generate",
            },
        )
        builder.add_edge("abstain", END)
        builder.add_edge("generate", END)
        return builder.compile()

    def _is_below_floor(self, candidates: Sequence[RetrievedCandidate]) -> bool:
        if len(candidates) < self._min_candidates:
            return True
        mean_rrf = _mean_rrf(candidates)
        return mean_rrf is None or mean_rrf < self._min_mean_rrf

    def _after_retrieve(self, state: AgentState) -> _RetrieveEdge:
        below_floor = self._is_below_floor(state["candidates"])
        if below_floor and state["attempt"] < self._max_attempts:
            return "reformulate"
        if self._enable_reranker and self._reranker is not None:
            return "rerank"
        if below_floor:
            return "abstain"
        return "generate"

    def _after_rerank(self, state: AgentState) -> _RerankEdge:
        if not state["candidates"]:
            return "abstain"
        return "generate"

    async def _retrieve_node(self, state: AgentState) -> dict[str, Any]:
        with self._tracer.start_as_current_span("kestrel.agent.retrieve") as span:
            start = time.perf_counter()
            search_result = await self._query_service.search(
                state["active_query"],
                top_k=state["top_k"],
                metadata_filter=state["metadata_filter"],
            )
            candidates = list(search_result.results)
            mean_rrf = _mean_rrf(candidates)
            duration_ms = (time.perf_counter() - start) * 1000.0

            if not candidates:
                detail = "no_candidates"
            elif self._is_below_floor(candidates):
                detail = "below_floor"
            else:
                detail = "ok"

            span.set_attribute("kestrel.attempt", state["attempt"])
            span.set_attribute("kestrel.candidate_count", len(candidates))
            if mean_rrf is not None:
                span.set_attribute("kestrel.mean_rrf", round(mean_rrf, 6))
            span.set_attribute("kestrel.duration_ms", round(duration_ms, 3))

            step = AgentStep(
                node="retrieve",
                attempt=state["attempt"],
                candidate_count=len(candidates),
                mean_rrf=mean_rrf,
                duration_ms=duration_ms,
                detail=detail,
            )
            return {
                "candidates": candidates,
                "steps": [*state["steps"], step],
            }

    async def _reformulate_node(self, state: AgentState) -> dict[str, Any]:
        with self._tracer.start_as_current_span("kestrel.agent.reformulate") as span:
            start = time.perf_counter()
            next_attempt = state["attempt"] + 1
            rewritten = await self._llm.reformulate_query(state["active_query"], next_attempt)
            cleaned = rewritten.strip()
            active_query = cleaned if cleaned else state["active_query"]
            query_changed = active_query != state["active_query"]
            duration_ms = (time.perf_counter() - start) * 1000.0
            mean_rrf = _mean_rrf(state["candidates"])

            span.set_attribute("kestrel.attempt", next_attempt)
            span.set_attribute("kestrel.candidate_count", len(state["candidates"]))
            if mean_rrf is not None:
                span.set_attribute("kestrel.mean_rrf", round(mean_rrf, 6))
            span.set_attribute("kestrel.query_changed", query_changed)
            span.set_attribute("kestrel.duration_ms", round(duration_ms, 3))

            step = AgentStep(
                node="reformulate",
                attempt=next_attempt,
                candidate_count=len(state["candidates"]),
                mean_rrf=mean_rrf,
                duration_ms=duration_ms,
                detail="query_reformulated" if cleaned else "empty_reformulation_retained",
            )
            return {
                "attempt": next_attempt,
                "active_query": active_query,
                "steps": [*state["steps"], step],
            }

    async def _rerank_node(self, state: AgentState) -> dict[str, Any]:
        with self._tracer.start_as_current_span("kestrel.agent.rerank") as span:
            start = time.perf_counter()
            input_count = len(state["candidates"])
            if self._reranker is None or not state["candidates"]:
                reranked = list(state["candidates"])
            else:
                reranked = await self._reranker.rerank(
                    state["original_query"],
                    state["candidates"],
                    top_k=self._rerank_top_k,
                    score_threshold=self._rerank_score_threshold,
                )
            mean_rrf = _mean_rrf(reranked)
            duration_ms = (time.perf_counter() - start) * 1000.0

            span.set_attribute("kestrel.attempt", state["attempt"])
            span.set_attribute("kestrel.input_count", input_count)
            span.set_attribute("kestrel.candidate_count", len(reranked))
            if mean_rrf is not None:
                span.set_attribute("kestrel.mean_rrf", round(mean_rrf, 6))
            span.set_attribute("kestrel.duration_ms", round(duration_ms, 3))

            step = AgentStep(
                node="rerank",
                attempt=state["attempt"],
                candidate_count=len(reranked),
                mean_rrf=mean_rrf,
                duration_ms=duration_ms,
                detail=f"retained_{len(reranked)}_of_{input_count}",
            )
            return {
                "candidates": reranked,
                "steps": [*state["steps"], step],
            }

    async def _abstain_node(self, state: AgentState) -> dict[str, Any]:
        with self._tracer.start_as_current_span("kestrel.agent.abstain") as span:
            start = time.perf_counter()
            candidates = state["candidates"]
            reason = (
                AbstentionReason.NO_CANDIDATES
                if not candidates
                else AbstentionReason.BELOW_CONFIDENCE_FLOOR
            )
            response = GroundedResponse(
                answer=ABSTENTION_ANSWER,
                grounded=False,
                citations=[],
                abstention_reason=reason,
                attempts=state["attempt"],
                degraded=False,
                trace_id=_trace_id_from_span(span),
            )
            mean_rrf = _mean_rrf(candidates)
            duration_ms = (time.perf_counter() - start) * 1000.0

            span.set_attribute("kestrel.attempt", state["attempt"])
            span.set_attribute("kestrel.candidate_count", len(candidates))
            if mean_rrf is not None:
                span.set_attribute("kestrel.mean_rrf", round(mean_rrf, 6))
            span.set_attribute("kestrel.abstention_reason", reason.value)
            span.set_attribute("kestrel.duration_ms", round(duration_ms, 3))

            step = AgentStep(
                node="abstain",
                attempt=state["attempt"],
                candidate_count=len(candidates),
                mean_rrf=mean_rrf,
                duration_ms=duration_ms,
                detail=reason.value,
            )
            return {
                "response": response,
                "steps": [*state["steps"], step],
            }

    async def _generate_node(self, state: AgentState) -> dict[str, Any]:
        with self._tracer.start_as_current_span("kestrel.agent.generate") as span:
            start = time.perf_counter()
            candidates = state["candidates"]
            raw_response = await self._llm.generate_grounded_answer(
                state["original_query"],
                candidates,
            )
            validated = validate_and_bind_citations(raw_response, candidates)
            final_response = validated.model_copy(
                update={
                    "attempts": state["attempt"],
                    "trace_id": _trace_id_from_span(span),
                }
            )
            mean_rrf = _mean_rrf(candidates)
            duration_ms = (time.perf_counter() - start) * 1000.0

            span.set_attribute("kestrel.attempt", state["attempt"])
            span.set_attribute("kestrel.candidate_count", len(candidates))
            if mean_rrf is not None:
                span.set_attribute("kestrel.mean_rrf", round(mean_rrf, 6))
            span.set_attribute("kestrel.grounded", final_response.grounded)
            span.set_attribute("kestrel.degraded", final_response.degraded)
            span.set_attribute("kestrel.citation_count", len(final_response.citations))
            span.set_attribute("kestrel.duration_ms", round(duration_ms, 3))

            detail = (
                "grounded"
                if final_response.grounded
                else (
                    final_response.abstention_reason.value
                    if final_response.abstention_reason is not None
                    else "abstained"
                )
            )
            step = AgentStep(
                node="generate",
                attempt=state["attempt"],
                candidate_count=len(candidates),
                mean_rrf=mean_rrf,
                duration_ms=duration_ms,
                detail=detail,
            )
            return {
                "response": final_response,
                "steps": [*state["steps"], step],
            }

    def _build_initial_state(
        self,
        question: str,
        *,
        metadata_filter: dict[str, Any] | None,
        transport: str,
    ) -> AgentState:
        if not question.strip():
            raise ValueError("Question must not be empty.")
        return AgentState(
            original_query=question,
            active_query=question,
            metadata_filter=metadata_filter,
            attempt=1,
            candidates=[],
            response=None,
            steps=[],
            transport=transport,
            top_k=self._retrieval_top_k,
        )

    def _set_root_start_attributes(
        self,
        span: trace.Span,
        *,
        transport: str,
        metadata_filter: dict[str, Any] | None,
    ) -> None:
        span.set_attribute("kestrel.transport", transport)
        span.set_attribute("kestrel.max_attempts", self._max_attempts)
        span.set_attribute("kestrel.enable_reranker", self._enable_reranker)
        span.set_attribute("kestrel.has_filter", bool(metadata_filter))

    def _finalize(
        self,
        span: trace.Span,
        *,
        response: GroundedResponse,
        steps: list[AgentStep],
        elapsed_seconds: float,
        transport: str,
    ) -> AgentRunResult:
        duration_ms = elapsed_seconds * 1000.0
        trace_id = _trace_id_from_span(span)
        final_response = response.model_copy(update={"trace_id": trace_id})

        span.set_attribute("kestrel.attempts", final_response.attempts)
        span.set_attribute("kestrel.grounded", final_response.grounded)
        span.set_attribute("kestrel.degraded", final_response.degraded)
        span.set_attribute("kestrel.citation_count", len(final_response.citations))
        span.set_attribute("kestrel.duration_ms", round(duration_ms, 3))

        if self._metrics is not None:
            self._metrics.agent_runs_total.labels(
                grounded=str(final_response.grounded).lower(),
                degraded=str(final_response.degraded).lower(),
                transport=transport,
            ).inc()
            self._metrics.agent_duration_seconds.observe(elapsed_seconds)

        return AgentRunResult(
            response=final_response,
            steps=steps,
            candidates_considered=_count_candidates_considered(steps),
            duration_ms=duration_ms,
            trace_id=trace_id,
        )

    async def run(
        self,
        question: str,
        *,
        metadata_filter: dict[str, Any] | None = None,
        transport: str = "http",
    ) -> AgentRunResult:
        """Execute the corrective RAG workflow and return the final grounded result."""
        initial_state = self._build_initial_state(
            question,
            metadata_filter=metadata_filter,
            transport=transport,
        )
        with self._tracer.start_as_current_span("kestrel.agent.run") as span:
            self._set_root_start_attributes(
                span,
                transport=transport,
                metadata_filter=metadata_filter,
            )
            start = time.perf_counter()
            final_state: dict[str, Any] = await self._graph.ainvoke(initial_state)
            elapsed_seconds = time.perf_counter() - start
            response: GroundedResponse | None = final_state.get("response")
            if response is None:
                raise RuntimeError("AgentWorkflow finished without producing a response.")
            steps: list[AgentStep] = list(final_state.get("steps", []))
            return self._finalize(
                span,
                response=response,
                steps=steps,
                elapsed_seconds=elapsed_seconds,
                transport=transport,
            )

    async def stream_events(
        self,
        question: str,
        *,
        metadata_filter: dict[str, Any] | None = None,
        transport: str = "sse",
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """Yield structured step, answer, and done events as the workflow progresses."""
        initial_state = self._build_initial_state(
            question,
            metadata_filter=metadata_filter,
            transport=transport,
        )
        with self._tracer.start_as_current_span("kestrel.agent.run") as span:
            self._set_root_start_attributes(
                span,
                transport=transport,
                metadata_filter=metadata_filter,
            )
            start = time.perf_counter()
            collected_steps: list[AgentStep] = []
            final_response: GroundedResponse | None = None

            async for update in self._graph.astream(initial_state, stream_mode="updates"):
                if not isinstance(update, dict):
                    continue
                for node_output in update.values():
                    if not isinstance(node_output, dict):
                        continue
                    node_steps = node_output.get("steps")
                    if isinstance(node_steps, list) and node_steps:
                        latest_step = node_steps[-1]
                        if isinstance(latest_step, AgentStep):
                            collected_steps.append(latest_step)
                            yield ("step", latest_step.model_dump(mode="json"))
                    node_response = node_output.get("response")
                    if isinstance(node_response, GroundedResponse):
                        final_response = node_response

            elapsed_seconds = time.perf_counter() - start
            if final_response is None:
                raise RuntimeError("AgentWorkflow finished without producing a response.")
            result = self._finalize(
                span,
                response=final_response,
                steps=collected_steps,
                elapsed_seconds=elapsed_seconds,
                transport=transport,
            )

        yield ("answer", result.response.model_dump(mode="json"))
        yield (
            "done",
            {
                "trace_id": result.trace_id,
                "duration_ms": result.duration_ms,
                "attempts": result.response.attempts,
                "grounded": result.response.grounded,
                "candidates_considered": result.candidates_considered,
            },
        )
