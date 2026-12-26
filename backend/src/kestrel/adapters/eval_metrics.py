"""Evaluation metrics, golden dataset loader, and threshold gating for Kestrel RAG."""

from __future__ import annotations

import json
import math
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from kestrel.application.agent_workflow import AgentRunResult, AgentWorkflow
from kestrel.application.hybrid_query_service import HybridQueryService
from kestrel.domain.models import Citation, RetrievedCandidate

GoldenCategory = Literal["single_hop", "multi_hop", "metadata_filtered", "unanswerable"]


class GoldenCase(BaseModel):
    """Curated evaluation case with ground-truth URIs, keywords, or abstention intent."""

    id: str = Field(min_length=1)
    question: str = Field(min_length=1)
    category: GoldenCategory
    pr_gate: bool
    expected_grounded: bool
    expected_source_uris: list[str] = Field(default_factory=list)
    expected_keywords: list[str] = Field(default_factory=list)
    metadata_filter: dict[str, Any] | None = None


class CaseEvalResult(BaseModel):
    """Per-case evaluation metrics and execution metadata."""

    case_id: str
    category: str
    expected_grounded: bool
    actual_grounded: bool
    abstention_reason: str | None = None
    faithfulness: float = Field(ge=0.0, le=1.0)
    context_precision: float | None = Field(default=None, ge=0.0, le=1.0)
    context_recall: float | None = Field(default=None, ge=0.0, le=1.0)
    abstention_accuracy: float | None = Field(default=None, ge=0.0, le=1.0)
    retrieval_ms: float = Field(ge=0.0)
    attempts: int = Field(ge=1)
    retrieved_uris: list[str] = Field(default_factory=list)
    citation_count: int = Field(ge=0)


class EvalSummary(BaseModel):
    """Aggregate benchmark summary with pass/fail threshold verification."""

    profile: str
    total_cases: int = Field(ge=0)
    answerable_cases: int = Field(ge=0)
    unanswerable_cases: int = Field(ge=0)
    faithfulness: float = Field(ge=0.0, le=1.0)
    context_precision: float = Field(ge=0.0, le=1.0)
    context_recall: float = Field(ge=0.0, le=1.0)
    abstention_accuracy: float = Field(ge=0.0, le=1.0)
    retrieval_p50_ms: float = Field(ge=0.0)
    retrieval_p95_ms: float = Field(ge=0.0)
    judge_mode: str
    passed: bool
    failures: list[str] = Field(default_factory=list)
    case_results: list[CaseEvalResult] = Field(default_factory=list)


def load_golden_dataset(path: Path, *, pr_gate_only: bool = False) -> list[GoldenCase]:
    """Load and validate golden evaluation cases from a JSON array file.

    Validates schema compliance, unique case IDs, and non-empty
    ``expected_source_uris`` for all answerable cases before optionally
    filtering to ``pr_gate=True``.
    """
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"Golden dataset at {path} must be a JSON array.")

    cases: list[GoldenCase] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw):
        case = GoldenCase.model_validate(item)
        if case.id in seen_ids:
            raise ValueError(f"Duplicate golden case id {case.id!r} at index {index}.")
        seen_ids.add(case.id)

        if case.expected_grounded and not case.expected_source_uris:
            raise ValueError(
                f"Answerable golden case {case.id!r} must specify at least one expected source URI."
            )
        if not case.expected_grounded and case.category != "unanswerable":
            raise ValueError(
                f"Golden case {case.id!r} has expected_grounded=False but "
                f"category={case.category!r} (expected 'unanswerable')."
            )
        cases.append(case)

    if pr_gate_only:
        return [case for case in cases if case.pr_gate]
    return cases


def _resolve_citation_uri(
    citation: Citation,
    doc_uri_map: Mapping[UUID, str] | None,
) -> str | None:
    if citation.source_uri:
        return citation.source_uri
    if doc_uri_map is not None:
        return doc_uri_map.get(citation.document_id)
    return None


def _resolve_candidate_uri(
    candidate: RetrievedCandidate,
    doc_uri_map: Mapping[UUID, str] | None,
) -> str:
    raw = candidate.metadata.get("source_uri")
    if isinstance(raw, str) and raw:
        return raw
    if doc_uri_map is not None:
        mapped = doc_uri_map.get(candidate.document_id)
        if mapped:
            return mapped
    return str(candidate.document_id)


def _average_precision(retrieved_uris: Sequence[str], expected_set: set[str]) -> float:
    """Compute Average Precision (AP@k) over ranked retrieved URIs.

    Matches the canonical IR definition of ``context_precision`` used by RAGAS:
    each relevant hit at 1-indexed rank ``r`` contributes ``hits_so_far / r``,
    averaged over the total number of relevant hits found in ``retrieved_uris``.
    Returns ``0.0`` when no relevant URI is retrieved.
    """
    hits = 0
    precision_sum = 0.0
    for rank, uri in enumerate(retrieved_uris, start=1):
        if uri in expected_set:
            hits += 1
            precision_sum += hits / rank
    if hits == 0:
        return 0.0
    return precision_sum / hits


def _percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * (pct / 100.0)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def score_case(
    case: GoldenCase,
    result: AgentRunResult,
    retrieved_uris: Sequence[str],
    *,
    retrieval_ms: float,
    doc_uri_map: Mapping[UUID, str] | None = None,
) -> CaseEvalResult:
    """Score one agent run against a GoldenCase using deterministic IR/citation metrics.

    For answerable cases (``expected_grounded=True``):
    - ``context_precision`` is Average Precision (AP@k) over ``retrieved_uris``.
    - ``context_recall`` is the fraction of ``expected_source_uris`` retrieved.
    - ``faithfulness`` is ``0.0`` if ungrounded or uncited; otherwise
      ``0.5 * expected_citation_ratio + 0.5 * expected_keyword_support_ratio``
      (or ``expected_citation_ratio`` when ``expected_keywords`` is empty).

    For unanswerable cases (``expected_grounded=False``):
    - ``faithfulness`` is ``1.0`` iff ``grounded is False`` and an
      ``abstention_reason`` is set.
    - ``abstention_accuracy`` is ``1.0`` iff ``grounded is False``.
    - ``context_precision`` and ``context_recall`` are ``None``.
    """
    response = result.response
    abstention_reason = (
        response.abstention_reason.value if response.abstention_reason is not None else None
    )

    if not case.expected_grounded:
        abstained = not response.grounded
        faithfulness = 1.0 if (abstained and response.abstention_reason is not None) else 0.0
        abstention_acc = 1.0 if abstained else 0.0
        return CaseEvalResult(
            case_id=case.id,
            category=case.category,
            expected_grounded=False,
            actual_grounded=response.grounded,
            abstention_reason=abstention_reason,
            faithfulness=faithfulness,
            context_precision=None,
            context_recall=None,
            abstention_accuracy=abstention_acc,
            retrieval_ms=retrieval_ms,
            attempts=response.attempts,
            retrieved_uris=list(retrieved_uris),
            citation_count=len(response.citations),
        )

    expected_set = set(case.expected_source_uris)
    context_precision = _average_precision(retrieved_uris, expected_set)
    context_recall = len(expected_set & set(retrieved_uris)) / len(expected_set)

    if not response.grounded or not response.citations:
        faithfulness = 0.0
    else:
        valid_expected_citations = sum(
            1
            for citation in response.citations
            if _resolve_citation_uri(citation, doc_uri_map) in expected_set
        )
        valid_citation_ratio = valid_expected_citations / len(response.citations)
        if case.expected_keywords:
            citation_text = " ".join(citation.excerpt for citation in response.citations).lower()
            keyword_hits = sum(
                1 for kw in case.expected_keywords if kw.lower() in citation_text
            )
            keyword_support_ratio = keyword_hits / len(case.expected_keywords)
            faithfulness = 0.5 * valid_citation_ratio + 0.5 * keyword_support_ratio
        else:
            faithfulness = valid_citation_ratio

    return CaseEvalResult(
        case_id=case.id,
        category=case.category,
        expected_grounded=True,
        actual_grounded=response.grounded,
        abstention_reason=abstention_reason,
        faithfulness=faithfulness,
        context_precision=context_precision,
        context_recall=context_recall,
        abstention_accuracy=None,
        retrieval_ms=retrieval_ms,
        attempts=response.attempts,
        retrieved_uris=list(retrieved_uris),
        citation_count=len(response.citations),
    )


async def evaluate_dataset(
    cases: Sequence[GoldenCase],
    workflow: AgentWorkflow,
    query_service: HybridQueryService,
    *,
    profile: str = "hybrid_rrf",
    top_k: int = 5,
    alpha: float = 0.5,
    ef_search: int = 100,
    faithfulness_floor: float = 0.85,
    precision_floor: float = 0.80,
    recall_floor: float = 0.75,
    abstention_floor: float = 0.80,
    p95_limit_ms: float = 200.0,
    judge_mode: str = "deterministic",
    doc_uri_map: Mapping[UUID, str] | None = None,
) -> EvalSummary:
    """Evaluate a sequence of golden cases against live query and workflow services."""
    case_results: list[CaseEvalResult] = []
    latencies_ms: list[float] = []

    for case in cases:
        start = time.perf_counter()
        search_result = await query_service.search(
            case.question,
            top_k=top_k,
            alpha=alpha,
            ef_search=ef_search,
            metadata_filter=case.metadata_filter,
        )
        measured_ms = (time.perf_counter() - start) * 1000.0
        retrieval_ms = search_result.duration_ms if search_result.duration_ms > 0 else measured_ms
        retrieved_uris = [
            _resolve_candidate_uri(candidate, doc_uri_map) for candidate in search_result.results
        ]
        agent_result = await workflow.run(
            case.question,
            metadata_filter=case.metadata_filter,
            transport="eval",
        )
        scored = score_case(
            case,
            agent_result,
            retrieved_uris,
            retrieval_ms=retrieval_ms,
            doc_uri_map=doc_uri_map,
        )
        case_results.append(scored)
        latencies_ms.append(retrieval_ms)

    total_cases = len(case_results)
    answerable = [r for r in case_results if r.expected_grounded]
    unanswerable = [r for r in case_results if not r.expected_grounded]

    mean_faithfulness = (
        sum(r.faithfulness for r in case_results) / total_cases if total_cases else 0.0
    )
    precision_values = [r.context_precision for r in answerable if r.context_precision is not None]
    mean_precision = sum(precision_values) / len(precision_values) if precision_values else 0.0

    recall_values = [r.context_recall for r in answerable if r.context_recall is not None]
    mean_recall = sum(recall_values) / len(recall_values) if recall_values else 0.0

    abstention_values = [
        r.abstention_accuracy for r in unanswerable if r.abstention_accuracy is not None
    ]
    mean_abstention = (
        sum(abstention_values) / len(abstention_values) if abstention_values else 0.0
    )

    p50_ms = _percentile(latencies_ms, 50.0)
    p95_ms = _percentile(latencies_ms, 95.0)

    failures: list[str] = []
    if total_cases > 0 and mean_faithfulness < faithfulness_floor:
        failures.append(
            f"faithfulness {mean_faithfulness:.4f} < floor {faithfulness_floor:.4f}"
        )
    if answerable and mean_precision < precision_floor:
        failures.append(
            f"context_precision {mean_precision:.4f} < floor {precision_floor:.4f}"
        )
    if answerable and mean_recall < recall_floor:
        failures.append(f"context_recall {mean_recall:.4f} < floor {recall_floor:.4f}")
    if unanswerable and mean_abstention < abstention_floor:
        failures.append(
            f"abstention_accuracy {mean_abstention:.4f} < floor {abstention_floor:.4f}"
        )
    if total_cases > 0 and not (p95_ms < p95_limit_ms):
        failures.append(
            f"retrieval_p95_ms {p95_ms:.2f}ms >= limit {p95_limit_ms:.2f}ms"
        )

    return EvalSummary(
        profile=profile,
        total_cases=total_cases,
        answerable_cases=len(answerable),
        unanswerable_cases=len(unanswerable),
        faithfulness=mean_faithfulness,
        context_precision=mean_precision,
        context_recall=mean_recall,
        abstention_accuracy=mean_abstention,
        retrieval_p50_ms=p50_ms,
        retrieval_p95_ms=p95_ms,
        judge_mode=judge_mode,
        passed=len(failures) == 0,
        failures=failures,
        case_results=case_results,
    )
