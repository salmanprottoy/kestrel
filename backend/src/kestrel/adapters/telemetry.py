"""OpenTelemetry tracing and Prometheus metrics setup with PII guardrails."""

from __future__ import annotations

import os
from dataclasses import dataclass

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest

from kestrel.config import Settings

GENAI_CAPTURE_CONTENT_ENV = "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"
FASTMCP_TELEMETRY_MODE_ENV = "FASTMCP_TELEMETRY_MODE"


@dataclass(frozen=True)
class MetricsBundle:
    """Prometheus metrics registry and core Kestrel instruments."""

    registry: CollectorRegistry
    http_requests_total: Counter
    retrieval_duration_seconds: Histogram
    agent_runs_total: Counter
    agent_duration_seconds: Histogram

    def exposition(self) -> bytes:
        """Render all registered metrics in Prometheus text exposition format."""
        return generate_latest(self.registry)


def create_metrics_bundle() -> MetricsBundle:
    """Create an isolated Prometheus registry for Kestrel metrics."""
    registry = CollectorRegistry()
    http_requests_total = Counter(
        "kestrel_http_requests_total",
        "Total HTTP requests served by Kestrel API.",
        labelnames=("method", "path", "status"),
        registry=registry,
    )
    retrieval_duration_seconds = Histogram(
        "kestrel_retrieval_duration_seconds",
        "Duration of hybrid RRF retrieval queries in seconds.",
        registry=registry,
    )
    agent_runs_total = Counter(
        "kestrel_agent_runs_total",
        "Total corrective RAG agent runs completed.",
        labelnames=("grounded", "degraded", "transport"),
        registry=registry,
    )
    agent_duration_seconds = Histogram(
        "kestrel_agent_duration_seconds",
        "End-to-end duration of corrective RAG agent runs in seconds.",
        registry=registry,
    )
    return MetricsBundle(
        registry=registry,
        http_requests_total=http_requests_total,
        retrieval_duration_seconds=retrieval_duration_seconds,
        agent_runs_total=agent_runs_total,
        agent_duration_seconds=agent_duration_seconds,
    )


def current_trace_id_hex() -> str | None:
    """Return the active OTel trace ID as a 32-char lowercase hex string, or None."""
    ctx = trace.get_current_span().get_span_context()
    if ctx.is_valid:
        return format(ctx.trace_id, "032x")
    return None


def configure_telemetry(
    settings: Settings,
    *,
    service_name_override: str | None = None,
) -> tuple[TracerProvider, MetricsBundle]:
    """Configure OTel tracing and Prometheus metrics with PII suppression defaults.

    Enforces ``OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false`` when
    ``settings.otel_capture_message_content`` is False so raw prompts and document
    bodies are excluded from exported spans, and activates FastMCP native spans.
    """
    if not settings.otel_capture_message_content:
        os.environ[GENAI_CAPTURE_CONTENT_ENV] = "false"

    telemetry_mode = str(getattr(settings, "fastmcp_telemetry_mode", "native"))
    os.environ[FASTMCP_TELEMETRY_MODE_ENV] = telemetry_mode
    try:
        import fastmcp

        fastmcp.settings.telemetry_mode = telemetry_mode  # type: ignore[assignment]
    except Exception:
        pass

    service_name = service_name_override or settings.otel_service_name
    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)

    endpoint = settings.otel_exporter_otlp_endpoint.strip()
    if endpoint:
        exporter = OTLPSpanExporter(endpoint=endpoint, insecure=endpoint.startswith("http://"))
        provider.add_span_processor(BatchSpanProcessor(exporter))

    # Avoid raising noisy warnings if a provider was already registered in tests.
    existing = trace.get_tracer_provider()
    if not isinstance(existing, TracerProvider):
        trace.set_tracer_provider(provider)

    return provider, create_metrics_bundle()
