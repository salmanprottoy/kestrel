"""Application configuration loaded from environment variables."""

from __future__ import annotations

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for Kestrel API and MCP entrypoints."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    database_url: str = Field(
        default="postgresql+asyncpg://kestrel:kestrel@localhost:5432/kestrel",
        validation_alias=AliasChoices("DATABASE_URL", "database_url"),
    )
    otel_exporter_otlp_endpoint: str = Field(
        default="",
        validation_alias=AliasChoices("OTEL_EXPORTER_OTLP_ENDPOINT", "otel_exporter_otlp_endpoint"),
    )
    otel_service_name: str = Field(
        default="kestrel-api",
        validation_alias=AliasChoices("OTEL_SERVICE_NAME", "otel_service_name"),
    )
    otel_capture_message_content: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
            "OTEL_CAPTURE_MESSAGE_CONTENT",
            "otel_capture_message_content",
        ),
    )
    enable_reranker: bool = Field(
        default=False,
        validation_alias=AliasChoices("ENABLE_RERANKER", "enable_reranker"),
    )
    reranker_model: str = Field(
        default="cross-encoder/ms-marco-MiniLM-L-6-v2",
        validation_alias=AliasChoices("RERANKER_MODEL", "reranker_model"),
    )
    agent_max_attempts: int = Field(
        default=2,
        ge=1,
        validation_alias=AliasChoices("AGENT_MAX_ATTEMPTS", "agent_max_attempts"),
    )
    agent_min_candidates: int = Field(
        default=2,
        ge=1,
        validation_alias=AliasChoices("AGENT_MIN_CANDIDATES", "agent_min_candidates"),
    )
    agent_min_mean_rrf: float = Field(
        default=0.008,
        ge=0.0,
        validation_alias=AliasChoices("AGENT_MIN_MEAN_RRF", "agent_min_mean_rrf"),
    )
    agent_rerank_top_k: int = Field(
        default=5,
        ge=1,
        validation_alias=AliasChoices("AGENT_RERANK_TOP_K", "agent_rerank_top_k"),
    )
    agent_rerank_score_threshold: float = Field(
        default=-5.0,
        validation_alias=AliasChoices(
            "AGENT_RERANK_SCORE_THRESHOLD",
            "agent_rerank_score_threshold",
        ),
    )
    fastmcp_telemetry_mode: str = Field(
        default="native",
        validation_alias=AliasChoices("FASTMCP_TELEMETRY_MODE", "fastmcp_telemetry_mode"),
    )
    llm_provider: str = Field(
        default="deterministic",
        validation_alias=AliasChoices("LLM_PROVIDER", "llm_provider"),
    )
    llm_base_url: str = Field(
        default="http://localhost:11434/v1",
        validation_alias=AliasChoices("LLM_BASE_URL", "llm_base_url"),
    )
    llm_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_API_KEY", "llm_api_key"),
    )
    embedding_model: str = Field(
        default="nomic-embed-text",
        validation_alias=AliasChoices("EMBEDDING_MODEL", "embedding_model"),
    )
    chat_model: str = Field(
        default="qwen2.5:7b",
        validation_alias=AliasChoices("CHAT_MODEL", "chat_model"),
    )
    embedding_dim: int = Field(
        default=1536,
        gt=0,
        validation_alias=AliasChoices("EMBEDDING_DIM", "embedding_dim"),
    )
    llm_timeout_seconds: float = Field(
        default=8.0,
        gt=0.0,
        validation_alias=AliasChoices("LLM_TIMEOUT_SECONDS", "llm_timeout_seconds"),
    )
    llm_max_retries: int = Field(
        default=3,
        ge=1,
        validation_alias=AliasChoices("LLM_MAX_RETRIES", "llm_max_retries"),
    )
    ef_search_default: int = Field(
        default=100,
        ge=1,
        validation_alias=AliasChoices("EF_SEARCH_DEFAULT", "ef_search_default"),
    )
    rrf_alpha_default: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        validation_alias=AliasChoices("RRF_ALPHA_DEFAULT", "rrf_alpha_default"),
    )
    ingest_batch_size: int = Field(
        default=32,
        ge=1,
        validation_alias=AliasChoices("INGEST_BATCH_SIZE", "ingest_batch_size"),
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000"],
        validation_alias=AliasChoices("CORS_ORIGINS", "cors_origins"),
    )
    jaeger_query_url: str = Field(
        default="http://localhost:16686",
        validation_alias=AliasChoices("JAEGER_QUERY_URL", "jaeger_query_url"),
    )
    artifacts_dir: str = Field(
        default="",
        validation_alias=AliasChoices("ARTIFACTS_DIR", "artifacts_dir"),
    )

    @property
    def asyncpg_dsn(self) -> str:
        """Return a DSN accepted directly by asyncpg (postgresql:// scheme)."""
        if self.database_url.startswith("postgresql+asyncpg://"):
            return self.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
        return self.database_url
