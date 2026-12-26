#!/usr/bin/env python3
"""Run reproducible ADR-003 retrieval ablation profiles against live PostgreSQL.

Evaluates five retrieval configurations over the full 54-case golden dataset
and archives measured metrics plus an honest ADR-003 reranker decision to
``artifacts/benchmarks/ablation.json``:

1. ``dense_only``          (alpha=1.0, ef_search=100, enable_reranker=False)
2. ``hybrid_rrf_default``  (alpha=0.5, ef_search=100, enable_reranker=False)
3. ``hybrid_rrf_ef40``     (alpha=0.5, ef_search=40,  enable_reranker=False)
4. ``hybrid_rrf_alpha70``  (alpha=0.7, ef_search=100, enable_reranker=False)
5. ``hybrid_rrf_rerank``   (alpha=0.5, ef_search=100, enable_reranker=True,
                            scorer_name="lexical_cross_scorer")

Note: ``lexical_cross_scorer`` is a deterministic lexical-overlap scorer used
for reproducible local/CI benchmarking without downloading neural weights. It
is explicitly labeled in the archived artifact and is NOT a neural cross-encoder.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import asyncpg

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from kestrel.adapters.eval_metrics import (  # noqa: E402
    CaseEvalResult,
    EvalSummary,
    GoldenCase,
    _percentile,
    _resolve_candidate_uri,
    evaluate_dataset,
    load_golden_dataset,
    score_case,
)
from kestrel.adapters.llm_provider import DeterministicEmbeddingAdapter  # noqa: E402
from kestrel.adapters.postgres_hybrid import PostgresHybridAdapter  # noqa: E402
from kestrel.adapters.reranker import CrossEncoderReranker  # noqa: E402
from kestrel.application.agent_workflow import AgentWorkflow  # noqa: E402
from kestrel.application.hybrid_query_service import HybridQueryService  # noqa: E402
from kestrel.config import Settings  # noqa: E402

DATASET_PATH = REPO_ROOT / "backend" / "tests" / "evals" / "golden_dataset.json"
OUTPUT_PATH = REPO_ROOT / "artifacts" / "benchmarks" / "ablation.json"

DEFAULT_TOP_K = 5
RERANK_CANDIDATE_K = 20
FAITHFULNESS_FLOOR = 0.85
PRECISION_FLOOR = 0.80
RECALL_FLOOR = 0.75
ABSTENTION_FLOOR = 0.80
P95_LIMIT_MS = 200.0
ADR_003_PRECISION_THRESHOLD = 0.75
ADR_003_REQUIRED_GAIN_PCT = 10.0

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "with",
    }
)


def _tokenize_terms(text: str) -> set[str]:
    tokens = _TOKEN_RE.findall(text.lower())
    filtered = {tok for tok in tokens if tok not in _STOPWORDS}
    return filtered or set(tokens)


def _lexical_overlap_scorer(query: str, documents: Sequence[str]) -> list[float]:
    """Deterministic lexical overlap scorer (NOT a neural cross-encoder).

    Combines query-term recall and bigram overlap into a bounded score mapped
    above ``score_threshold=-5.0`` so no candidate is dropped unintentionally.
    """
    q_terms = _tokenize_terms(query)
    q_tokens_list = _TOKEN_RE.findall(query.lower())
    q_bigrams = set(zip(q_tokens_list, q_tokens_list[1:], strict=False))
    if not q_terms:
        return [0.0 for _ in documents]

    scores: list[float] = []
    for doc in documents:
        d_terms = _tokenize_terms(doc)
        d_tokens_list = _TOKEN_RE.findall(doc.lower())
        d_bigrams = set(zip(d_tokens_list, d_tokens_list[1:], strict=False))

        unigram_recall = len(q_terms & d_terms) / len(q_terms)
        bigram_recall = (len(q_bigrams & d_bigrams) / len(q_bigrams)) if q_bigrams else 0.0
        scores.append(round(2.0 * unigram_recall + bigram_recall, 6))
    return scores


async def _load_doc_uri_map(pool: asyncpg.Pool) -> dict[UUID, str]:
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT id, source_uri FROM documents")
    return {row["id"]: str(row["source_uri"]) for row in rows}


async def _evaluate_reranked_profile(
    cases: Sequence[GoldenCase],
    *,
    workflow: AgentWorkflow,
    query_service: HybridQueryService,
    reranker: CrossEncoderReranker,
    doc_uri_map: Mapping[UUID, str],
    profile: str,
    top_k: int,
    candidate_k: int,
    alpha: float,
    ef_search: int,
) -> EvalSummary:
    """Evaluate a reranked profile measuring combined retrieve + rerank latency."""
    case_results: list[CaseEvalResult] = []
    latencies_ms: list[float] = []

    for case in cases:
        start = time.perf_counter()
        search_result = await query_service.search(
            case.question,
            top_k=candidate_k,
            candidate_k=max(candidate_k, top_k * 4),
            alpha=alpha,
            ef_search=ef_search,
            metadata_filter=case.metadata_filter,
        )
        reranked = await reranker.rerank(
            case.question,
            search_result.results,
            top_k=top_k,
            score_threshold=-5.0,
        )
        retrieval_ms = (time.perf_counter() - start) * 1000.0
        retrieved_uris = [_resolve_candidate_uri(cand, doc_uri_map) for cand in reranked]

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
    if total_cases > 0 and mean_faithfulness < FAITHFULNESS_FLOOR:
        failures.append(f"faithfulness {mean_faithfulness:.4f} < floor {FAITHFULNESS_FLOOR:.4f}")
    if answerable and mean_precision < PRECISION_FLOOR:
        failures.append(
            f"context_precision {mean_precision:.4f} < floor {PRECISION_FLOOR:.4f}"
        )
    if answerable and mean_recall < RECALL_FLOOR:
        failures.append(f"context_recall {mean_recall:.4f} < floor {RECALL_FLOOR:.4f}")
    if unanswerable and mean_abstention < ABSTENTION_FLOOR:
        failures.append(
            f"abstention_accuracy {mean_abstention:.4f} < floor {ABSTENTION_FLOOR:.4f}"
        )
    if total_cases > 0 and not (p95_ms < P95_LIMIT_MS):
        failures.append(f"retrieval_p95_ms {p95_ms:.2f}ms >= limit {P95_LIMIT_MS:.2f}ms")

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
        judge_mode="deterministic",
        passed=len(failures) == 0,
        failures=failures,
        case_results=case_results,
    )


def _summarize_profile(
    summary: EvalSummary,
    *,
    alpha: float,
    ef_search: int,
    enable_reranker: bool,
    scorer_name: str | None = None,
) -> dict[str, Any]:
    false_abstentions = [
        r.case_id for r in summary.case_results if r.expected_grounded and not r.actual_grounded
    ]
    false_groundings = [
        r.case_id for r in summary.case_results if not r.expected_grounded and r.actual_grounded
    ]
    entry: dict[str, Any] = {
        "profile": summary.profile,
        "alpha": alpha,
        "ef_search": ef_search,
        "enable_reranker": enable_reranker,
        "top_k": DEFAULT_TOP_K,
        "scorer_name": scorer_name,
        "total_cases": summary.total_cases,
        "answerable_cases": summary.answerable_cases,
        "unanswerable_cases": summary.unanswerable_cases,
        "faithfulness": round(summary.faithfulness, 4),
        "context_precision": round(summary.context_precision, 4),
        "context_recall": round(summary.context_recall, 4),
        "abstention_accuracy": round(summary.abstention_accuracy, 4),
        "retrieval_p50_ms": round(summary.retrieval_p50_ms, 3),
        "retrieval_p95_ms": round(summary.retrieval_p95_ms, 3),
        "passed": summary.passed,
        "failures": summary.failures,
        "false_abstentions": false_abstentions,
        "false_groundings": false_groundings,
    }
    return entry


async def run_ablation() -> dict[str, Any]:
    """Execute all 5 ablation profiles against live PostgreSQL and archive results."""
    os.environ.setdefault("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "false")
    settings = Settings()
    cases = load_golden_dataset(DATASET_PATH, pr_gate_only=False)

    pool = await asyncpg.create_pool(dsn=settings.asyncpg_dsn, min_size=1, max_size=4)
    try:
        doc_uri_map = await _load_doc_uri_map(pool)
        vector_store = PostgresHybridAdapter(pool=pool, embedding_dim=settings.embedding_dim)
        llm = DeterministicEmbeddingAdapter(embedding_dim=settings.embedding_dim)

        async with pool.acquire() as conn:
            doc_count = int(await conn.fetchval("SELECT COUNT(*) FROM documents") or 0)
            chunk_count = int(await conn.fetchval("SELECT COUNT(*) FROM document_chunks") or 0)
            pg_version = str(await conn.fetchval("SHOW server_version"))

        # Warm up connection pool and planner caches with one quick search.
        warmup_qs = HybridQueryService(llm=llm, vector_store=vector_store)
        await warmup_qs.search(cases[0].question, top_k=DEFAULT_TOP_K, alpha=0.5, ef_search=100)

        profile_specs: list[tuple[str, float, int, bool, str | None]] = [
            ("dense_only", 1.0, 100, False, None),
            ("hybrid_rrf_default", 0.5, 100, False, None),
            ("hybrid_rrf_ef40", 0.5, 40, False, None),
            ("hybrid_rrf_alpha70", 0.7, 100, False, None),
            ("hybrid_rrf_rerank", 0.5, 100, True, "lexical_cross_scorer"),
        ]

        results: dict[str, dict[str, Any]] = {}
        for name, alpha, ef_search, enable_reranker, scorer_name in profile_specs:
            query_service = HybridQueryService(
                llm=llm,
                vector_store=vector_store,
                default_alpha=alpha,
                default_ef_search=ef_search,
            )
            if enable_reranker:
                reranker = CrossEncoderReranker(
                    model_name="lexical_cross_scorer",
                    scorer=_lexical_overlap_scorer,
                )
                workflow = AgentWorkflow(
                    query_service=query_service,
                    llm=llm,
                    reranker=reranker,
                    enable_reranker=True,
                    max_attempts=settings.agent_max_attempts,
                    min_candidates=settings.agent_min_candidates,
                    min_mean_rrf=settings.agent_min_mean_rrf,
                    rerank_top_k=DEFAULT_TOP_K,
                    rerank_score_threshold=settings.agent_rerank_score_threshold,
                )
                summary = await _evaluate_reranked_profile(
                    cases,
                    workflow=workflow,
                    query_service=query_service,
                    reranker=reranker,
                    doc_uri_map=doc_uri_map,
                    profile=name,
                    top_k=DEFAULT_TOP_K,
                    candidate_k=RERANK_CANDIDATE_K,
                    alpha=alpha,
                    ef_search=ef_search,
                )
            else:
                workflow = AgentWorkflow(
                    query_service=query_service,
                    llm=llm,
                    enable_reranker=False,
                    max_attempts=settings.agent_max_attempts,
                    min_candidates=settings.agent_min_candidates,
                    min_mean_rrf=settings.agent_min_mean_rrf,
                )
                summary = await evaluate_dataset(
                    cases,
                    workflow,
                    query_service,
                    profile=name,
                    top_k=DEFAULT_TOP_K,
                    alpha=alpha,
                    ef_search=ef_search,
                    faithfulness_floor=FAITHFULNESS_FLOOR,
                    precision_floor=PRECISION_FLOOR,
                    recall_floor=RECALL_FLOOR,
                    abstention_floor=ABSTENTION_FLOOR,
                    p95_limit_ms=P95_LIMIT_MS,
                    judge_mode="deterministic",
                    doc_uri_map=doc_uri_map,
                )

            results[name] = _summarize_profile(
                summary,
                alpha=alpha,
                ef_search=ef_search,
                enable_reranker=enable_reranker,
                scorer_name=scorer_name,
            )

        baseline = results["hybrid_rrf_default"]
        rerank = results["hybrid_rrf_rerank"]
        baseline_precision = float(baseline["context_precision"])
        rerank_precision = float(rerank["context_precision"])
        precision_gain_pct = (
            ((rerank_precision - baseline_precision) / baseline_precision) * 100.0
            if baseline_precision > 0.0
            else 0.0
        )
        rerank_p95_ms = float(rerank["retrieval_p95_ms"])
        reranker_earned = (
            (baseline_precision < ADR_003_PRECISION_THRESHOLD)
            and (precision_gain_pct > ADR_003_REQUIRED_GAIN_PCT)
            and (rerank_p95_ms < P95_LIMIT_MS)
        )

        if reranker_earned:
            rationale = (
                f"Baseline hybrid_rrf_default context_precision ({baseline_precision:.4f}) is "
                f"below {ADR_003_PRECISION_THRESHOLD:.2f}, lexical_cross_scorer gained "
                f"{precision_gain_pct:+.2f}% (>{ADR_003_REQUIRED_GAIN_PCT:.1f}%), and p95 latency "
                f"({rerank_p95_ms:.3f} ms) stayed within <{P95_LIMIT_MS:.0f} ms."
            )
        else:
            rationale = (
                f"ENABLE_RERANKER remains false under ADR-003. Baseline hybrid_rrf_default "
                f"context_precision is {baseline_precision:.4f} (threshold "
                f"<{ADR_003_PRECISION_THRESHOLD:.2f}); hybrid_rrf_rerank using deterministic "
                f"lexical_cross_scorer measured {rerank_precision:.4f} "
                f"({precision_gain_pct:+.2f}%, required >+{ADR_003_REQUIRED_GAIN_PCT:.1f}%) "
                f"at p95 {rerank_p95_ms:.3f} ms (limit <{P95_LIMIT_MS:.0f} ms). "
                "Note: reranker profile uses a deterministic lexical overlap scorer, not a "
                "neural cross-encoder."
            )

        artifact: dict[str, Any] = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "dataset_path": "backend/tests/evals/golden_dataset.json",
            "total_cases": len(cases),
            "judge_mode": "deterministic",
            "embedding_provider": "DeterministicEmbeddingAdapter",
            "reranker_note": (
                "hybrid_rrf_rerank uses a deterministic lexical overlap scorer "
                "(scorer_name='lexical_cross_scorer'), NOT a neural cross-encoder."
            ),
            "corpus": {
                "documents": doc_count,
                "chunks": chunk_count,
                "postgres_version": pg_version,
            },
            "thresholds": {
                "faithfulness_floor": FAITHFULNESS_FLOOR,
                "context_precision_floor": PRECISION_FLOOR,
                "context_recall_floor": RECALL_FLOOR,
                "abstention_accuracy_floor": ABSTENTION_FLOOR,
                "retrieval_p95_limit_ms": P95_LIMIT_MS,
            },
            "profiles": results,
            "adr_003_decision": {
                "enable_reranker_recommended": reranker_earned,
                "baseline_profile": "hybrid_rrf_default",
                "baseline_context_precision": round(baseline_precision, 4),
                "precision_threshold": ADR_003_PRECISION_THRESHOLD,
                "rerank_context_precision": round(rerank_precision, 4),
                "precision_gain_pct": round(precision_gain_pct, 2),
                "required_gain_pct": ADR_003_REQUIRED_GAIN_PCT,
                "rerank_p95_ms": round(rerank_p95_ms, 3),
                "p95_limit_ms": P95_LIMIT_MS,
                "scorer_name": "lexical_cross_scorer",
                "rationale": rationale,
            },
        }

        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_PATH.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
        return artifact
    finally:
        await pool.close()


def main() -> int:
    artifact = asyncio.run(run_ablation())
    print(f"Archived ablation results to {OUTPUT_PATH}")
    for name, data in artifact["profiles"].items():
        print(
            f"  {name:20s} faith={data['faithfulness']:.4f} "
            f"prec={data['context_precision']:.4f} "
            f"rec={data['context_recall']:.4f} "
            f"abst={data['abstention_accuracy']:.4f} "
            f"p50={data['retrieval_p50_ms']:.3f}ms "
            f"p95={data['retrieval_p95_ms']:.3f}ms "
            f"passed={data['passed']}"
        )
    decision = artifact["adr_003_decision"]
    print(
        f"ADR-003 enable_reranker_recommended={decision['enable_reranker_recommended']} "
        f"(gain={decision['precision_gain_pct']:+.2f}%, "
        f"baseline_prec={decision['baseline_context_precision']:.4f})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
