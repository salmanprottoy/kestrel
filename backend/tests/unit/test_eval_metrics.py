"""Unit tests for golden dataset loading, IR/citation scoring, and threshold gating."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from kestrel.adapters.eval_metrics import (
    GoldenCase,
    evaluate_dataset,
    load_golden_dataset,
    score_case,
)
from kestrel.application.agent_workflow import AgentRunResult, AgentStep
from kestrel.application.hybrid_query_service import SearchResult
from kestrel.domain.models import (
    AbstentionReason,
    Citation,
    GroundedResponse,
    RetrievedCandidate,
)

DATASET_PATH = Path(__file__).resolve().parents[1] / "evals" / "golden_dataset.json"


def _make_run_result(
    *,
    grounded: bool,
    citations: list[Citation] | None = None,
    abstention_reason: AbstentionReason | None = None,
    attempts: int = 1,
) -> AgentRunResult:
    response = GroundedResponse(
        answer="answer" if grounded else "abstained",
        grounded=grounded,
        citations=citations or [],
        abstention_reason=abstention_reason,
        attempts=attempts,
    )
    return AgentRunResult(
        response=response,
        steps=[AgentStep(node="retrieve", attempt=1, candidate_count=len(citations or []))],
        candidates_considered=len(citations or []),
        duration_ms=5.0,
    )


def _make_citation(
    *,
    chunk_id: int,
    doc_id: UUID | None = None,
    source_uri: str | None = "seed://pgvector/halfvec-storage.md",
    excerpt: str = "halfvec stores 1536-dim embeddings cutting memory footprint in half",
) -> Citation:
    return Citation(
        chunk_id=chunk_id,
        document_id=doc_id or uuid4(),
        source_uri=source_uri,
        excerpt=excerpt,
        rrf_score=0.015,
    )


def test_golden_dataset_counts_and_uniqueness() -> None:
    all_cases = load_golden_dataset(DATASET_PATH)
    pr_cases = load_golden_dataset(DATASET_PATH, pr_gate_only=True)

    assert len(all_cases) == 54
    assert len(pr_cases) == 25
    assert len({case.id for case in all_cases}) == 54

    answerable = [case for case in all_cases if case.expected_grounded]
    unanswerable = [case for case in all_cases if not case.expected_grounded]
    assert len(answerable) == 44
    assert len(unanswerable) == 10

    pr_unanswerable = [case for case in pr_cases if not case.expected_grounded]
    pr_single_hop = [case for case in pr_cases if case.category == "single_hop"]
    pr_filtered = [case for case in pr_cases if case.category == "metadata_filtered"]
    assert len(pr_single_hop) == 15
    assert len(pr_filtered) == 5
    assert len(pr_unanswerable) == 5
    assert all(case.metadata_filter for case in pr_filtered)

    categories_covered = {
        uri.removeprefix("seed://").split("/")[0]
        for case in answerable
        for uri in case.expected_source_uris
    }
    assert len(categories_covered) == 12


def test_context_precision_average_precision_math() -> None:
    case = GoldenCase(
        id="ap-test",
        question="q",
        category="multi_hop",
        pr_gate=False,
        expected_grounded=True,
        expected_source_uris=["a.md", "b.md"],
        expected_keywords=[],
    )
    cit = _make_citation(chunk_id=1, source_uri="a.md", excerpt="text")
    result = _make_run_result(grounded=True, citations=[cit])

    # Relevant at ranks 1 and 2 -> (1/1 + 2/2) / 2 = 1.0
    s1 = score_case(case, result, ["a.md", "b.md", "c.md"], retrieval_ms=2.0)
    assert s1.context_precision == pytest.approx(1.0)
    assert s1.context_recall == pytest.approx(1.0)

    # Relevant at ranks 1 and 3 -> (1/1 + 2/3) / 2 = 5/6
    s2 = score_case(case, result, ["a.md", "c.md", "b.md"], retrieval_ms=2.0)
    assert s2.context_precision == pytest.approx(5.0 / 6.0)
    assert s2.context_recall == pytest.approx(1.0)

    # Single relevant doc at rank 2 -> 0.5, recall 0.5
    s3 = score_case(case, result, ["c.md", "a.md", "d.md"], retrieval_ms=2.0)
    assert s3.context_precision == pytest.approx(0.5)
    assert s3.context_recall == pytest.approx(0.5)

    # Single relevant doc at rank 3 -> 1/3
    s4 = score_case(case, result, ["c.md", "d.md", "a.md"], retrieval_ms=2.0)
    assert s4.context_precision == pytest.approx(1.0 / 3.0)
    assert s4.context_recall == pytest.approx(0.5)

    # Zero hits -> 0.0
    s5 = score_case(case, result, ["c.md", "d.md"], retrieval_ms=2.0)
    assert s5.context_precision == pytest.approx(0.0)
    assert s5.context_recall == pytest.approx(0.0)


def test_faithfulness_valid_partial_hallucinated_and_unanswerable() -> None:
    answerable_case = GoldenCase(
        id="f-ans",
        question="halfvec",
        category="single_hop",
        pr_gate=True,
        expected_grounded=True,
        expected_source_uris=["seed://pgvector/halfvec-storage.md"],
        expected_keywords=["halfvec", "1536"],
    )

    # Valid expected citation + both keywords -> 1.0
    good_result = _make_run_result(
        grounded=True,
        citations=[_make_citation(chunk_id=1, source_uri="seed://pgvector/halfvec-storage.md")],
    )
    assert score_case(
        answerable_case, good_result, ["seed://pgvector/halfvec-storage.md"], retrieval_ms=1.0
    ).faithfulness == pytest.approx(1.0)

    # Hallucinated/wrong URI + 0 matching keywords -> 0.0
    wrong_result = _make_run_result(
        grounded=True,
        citations=[
            _make_citation(chunk_id=2, source_uri="seed://other/unrelated.md", excerpt="unrelated")
        ],
    )
    assert score_case(
        answerable_case, wrong_result, ["seed://other/unrelated.md"], retrieval_ms=1.0
    ).faithfulness == pytest.approx(0.0)

    # Unjustified abstention on answerable question -> 0.0
    abstained = _make_run_result(
        grounded=False,
        abstention_reason=AbstentionReason.NO_CANDIDATES,
    )
    assert score_case(
        answerable_case, abstained, [], retrieval_ms=1.0
    ).faithfulness == pytest.approx(0.0)

    # Unanswerable case: proper abstention -> 1.0, fabricated answer -> 0.0
    unans_case = GoldenCase(
        id="f-un",
        question="kafka",
        category="unanswerable",
        pr_gate=True,
        expected_grounded=False,
    )
    scored_ok = score_case(unans_case, abstained, ["other.md"], retrieval_ms=1.0)
    assert scored_ok.faithfulness == pytest.approx(1.0)
    assert scored_ok.abstention_accuracy == pytest.approx(1.0)
    assert scored_ok.context_precision is None
    assert scored_ok.context_recall is None

    scored_bad = score_case(unans_case, good_result, ["other.md"], retrieval_ms=1.0)
    assert scored_bad.faithfulness == pytest.approx(0.0)
    assert scored_bad.abstention_accuracy == pytest.approx(0.0)


def test_score_case_resolves_doc_uri_map_when_source_uri_missing() -> None:
    doc_id = uuid4()
    case = GoldenCase(
        id="map-test",
        question="halfvec",
        category="single_hop",
        pr_gate=True,
        expected_grounded=True,
        expected_source_uris=["seed://pgvector/halfvec-storage.md"],
        expected_keywords=["halfvec"],
    )
    cit = _make_citation(chunk_id=1, doc_id=doc_id, source_uri=None, excerpt="halfvec storage")
    result = _make_run_result(grounded=True, citations=[cit])
    scored = score_case(
        case,
        result,
        ["seed://pgvector/halfvec-storage.md"],
        retrieval_ms=1.0,
        doc_uri_map={doc_id: "seed://pgvector/halfvec-storage.md"},
    )
    assert scored.faithfulness == pytest.approx(1.0)


class _FakeQueryService:
    def __init__(self, doc_id: UUID, duration_ms: float) -> None:
        self._doc_id = doc_id
        self._duration_ms = duration_ms

    async def search(
        self,
        query: str,
        *,
        top_k: int = 5,
        alpha: float | None = None,
        ef_search: int | None = None,
        metadata_filter: dict[str, Any] | None = None,
    ) -> SearchResult:
        del query, top_k, metadata_filter
        candidate = RetrievedCandidate(
            chunk_id=1,
            document_id=self._doc_id,
            content="halfvec stores 1536 vectors",
            metadata={"source_uri": "seed://pgvector/halfvec-storage.md"},
            rrf_score=0.015,
        )
        return SearchResult(
            results=[candidate],
            duration_ms=self._duration_ms,
            ef_search=ef_search or 100,
            alpha=alpha if alpha is not None else 0.5,
            candidate_k=20,
        )


class _FakeWorkflow:
    def __init__(self, result_by_question: dict[str, AgentRunResult]) -> None:
        self._result_by_question = result_by_question

    async def run(
        self,
        question: str,
        *,
        metadata_filter: dict[str, Any] | None = None,
        transport: str = "http",
    ) -> AgentRunResult:
        del metadata_filter, transport
        return self._result_by_question[question]


async def test_evaluate_dataset_pass_and_fail_floors() -> None:
    doc_id = uuid4()
    ans_case = GoldenCase(
        id="e-1",
        question="q-ans",
        category="single_hop",
        pr_gate=True,
        expected_grounded=True,
        expected_source_uris=["seed://pgvector/halfvec-storage.md"],
        expected_keywords=["halfvec"],
    )
    un_case = GoldenCase(
        id="e-2",
        question="q-un",
        category="unanswerable",
        pr_gate=True,
        expected_grounded=False,
    )
    good_ans = _make_run_result(
        grounded=True,
        citations=[
            _make_citation(
                chunk_id=1,
                doc_id=doc_id,
                source_uri="seed://pgvector/halfvec-storage.md",
                excerpt="halfvec",
            )
        ],
    )
    good_un = _make_run_result(
        grounded=False,
        abstention_reason=AbstentionReason.BELOW_CONFIDENCE_FLOOR,
    )

    qs_fast = _FakeQueryService(doc_id=doc_id, duration_ms=10.0)
    wf_pass = _FakeWorkflow({"q-ans": good_ans, "q-un": good_un})
    summary_pass = await evaluate_dataset([ans_case, un_case], wf_pass, qs_fast)  # type: ignore[arg-type]
    assert summary_pass.passed is True
    assert summary_pass.failures == []
    assert summary_pass.answerable_cases == 1
    assert summary_pass.unanswerable_cases == 1
    assert summary_pass.faithfulness == pytest.approx(1.0)
    assert summary_pass.context_precision == pytest.approx(1.0)
    assert summary_pass.context_recall == pytest.approx(1.0)
    assert summary_pass.abstention_accuracy == pytest.approx(1.0)
    assert summary_pass.retrieval_p95_ms == pytest.approx(10.0)

    qs_slow = _FakeQueryService(doc_id=doc_id, duration_ms=250.0)
    wf_fail = _FakeWorkflow({"q-ans": good_un, "q-un": good_ans})
    summary_fail = await evaluate_dataset([ans_case, un_case], wf_fail, qs_slow)  # type: ignore[arg-type]
    assert summary_fail.passed is False
    assert any("faithfulness" in f for f in summary_fail.failures)
    assert any("abstention_accuracy" in f for f in summary_fail.failures)
    assert any("retrieval_p95_ms" in f for f in summary_fail.failures)
