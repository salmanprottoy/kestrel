"""Unit tests for halfvec formatting, RRF scoring math, and search parameter validation."""

from __future__ import annotations

import math

import pytest

from kestrel.adapters.postgres_hybrid import (
    DEFAULT_EMBEDDING_DIM,
    PostgresHybridAdapter,
    _validate_search_params,
    compute_rrf_score,
    format_halfvec,
)
from kestrel.domain.ports import VectorStorePort


def test_format_halfvec_valid() -> None:
    vec = [0.0, 0.25, -1.5, 2.0]
    assert format_halfvec(vec, expected_dim=4) == "[0.0,0.25,-1.5,2.0]"

    default_vec = [0.0] * DEFAULT_EMBEDDING_DIM
    default_vec[0] = 0.5
    literal = format_halfvec(default_vec)
    assert literal.startswith("[0.5,0.0,")
    assert literal.endswith("0.0]")


def test_format_halfvec_rejects_wrong_dimension() -> None:
    with pytest.raises(ValueError, match="dimension 1536"):
        format_halfvec([0.1, 0.2, 0.3])

    with pytest.raises(ValueError, match="dimension 4"):
        format_halfvec([0.1, 0.2], expected_dim=4)

    with pytest.raises(ValueError, match="positive integer"):
        format_halfvec([0.1], expected_dim=0)


@pytest.mark.parametrize("bad_value", [math.nan, math.inf, -math.inf])
def test_format_halfvec_rejects_non_finite_values(bad_value: float) -> None:
    with pytest.raises(ValueError, match="finite"):
        format_halfvec([0.1, bad_value, 0.3], expected_dim=3)


def test_format_halfvec_rejects_bool() -> None:
    with pytest.raises(ValueError, match="bool"):
        format_halfvec([True, 0.2], expected_dim=2)


def test_compute_rrf_score_combinations() -> None:
    # Both ranks present with default alpha=0.5, k=60
    assert compute_rrf_score(1, 1) == pytest.approx(1.0 / 61.0)
    assert compute_rrf_score(1, 3) == pytest.approx(0.5 * (1.0 / 61.0) + 0.5 * (1.0 / 63.0))

    # Semantic-only and lexical-only
    assert compute_rrf_score(2, None) == pytest.approx(0.5 / 62.0)
    assert compute_rrf_score(None, 4) == pytest.approx(0.5 / 64.0)

    # Neither rank present
    assert compute_rrf_score(None, None) == 0.0

    # Extreme alpha weights
    assert compute_rrf_score(1, 10, alpha=1.0) == pytest.approx(1.0 / 61.0)
    assert compute_rrf_score(1, 10, alpha=0.0) == pytest.approx(1.0 / 70.0)
    assert compute_rrf_score(None, 10, alpha=1.0) == 0.0
    assert compute_rrf_score(1, None, alpha=0.0) == 0.0

    # Custom k
    assert compute_rrf_score(1, 1, alpha=0.5, k=10) == pytest.approx(1.0 / 11.0)


@pytest.mark.parametrize(
    ("sem_rank", "lex_rank", "alpha", "k"),
    [
        (0, 1, 0.5, 60),
        (1, -2, 0.5, 60),
        (1, 1, -0.01, 60),
        (1, 1, 1.01, 60),
        (1, 1, math.nan, 60),
        (1, 1, math.inf, 60),
        (1, 1, 0.5, 0),
        (1, 1, 0.5, -5),
        (True, 1, 0.5, 60),
        (1, False, 0.5, 60),
    ],
)
def test_compute_rrf_score_rejects_invalid_bounds(
    sem_rank: int | None,
    lex_rank: int | None,
    alpha: float,
    k: int,
) -> None:
    with pytest.raises(ValueError):
        compute_rrf_score(sem_rank, lex_rank, alpha=alpha, k=k)


@pytest.mark.parametrize(
    ("top_k", "candidate_k", "alpha", "ef_search"),
    [
        (0, 40, 0.5, 100),
        (20, 10, 0.5, 100),
        (20, 40, -0.1, 100),
        (20, 40, 1.1, 100),
        (20, 40, math.nan, 100),
        (20, 40, 0.5, 0),
        (20, 40, 0.5, 1001),
        (True, 40, 0.5, 100),
        (20, 40, 0.5, True),
    ],
)
def test_validate_search_params_rejects_invalid_values(
    top_k: int,
    candidate_k: int,
    alpha: float,
    ef_search: int,
) -> None:
    with pytest.raises(ValueError):
        _validate_search_params(
            top_k=top_k,
            candidate_k=candidate_k,
            alpha=alpha,
            ef_search=ef_search,
        )


def test_adapter_satisfies_vector_store_port() -> None:
    adapter = PostgresHybridAdapter(pool=None)
    assert isinstance(adapter, VectorStorePort)

    with pytest.raises(ValueError, match="positive integer"):
        PostgresHybridAdapter(pool=None, embedding_dim=0)
