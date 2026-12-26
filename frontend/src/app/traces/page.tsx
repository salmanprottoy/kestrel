import { DEV_LINKS } from "@/lib/config";

const SPAN_STEPS = [
  {
    step: "01",
    component: "FastAPI / FastMCP",
    span: 'gen_ai.operation.name="execute_tool"',
    detail:
      "Accepts HTTP SSE or Streamable HTTP JSON-RPC requests and propagates W3C traceparent via headers or params._meta.",
  },
  {
    step: "02",
    component: "LangGraph",
    span: "agent.corrective_rag",
    detail:
      "Runs bounded retrieval evaluation, optional single query reformulation, and abstention routing without capturing prompt bodies.",
  },
  {
    step: "03",
    component: "PostgreSQL",
    span: "db.hybrid_rrf_cte",
    detail:
      "Executes SET LOCAL hnsw.ef_search = 100 and fused halfvec cosine + TSVECTOR GIN query; records chunk IDs, RRF ranks, and duration.",
  },
  {
    step: "04",
    component: "OTel Collector",
    span: "OTLP gRPC :4317 / HTTP :4318",
    detail:
      "Batches traces to Jaeger and exposes kestrel-namespaced metrics for Prometheus scraping.",
  },
];

const OBSERVABILITY_LINKS = [
  {
    name: "Jaeger Trace UI",
    url: DEV_LINKS.jaeger,
    description:
      "Inspect distributed GenAI spans across FastAPI, FastMCP, LangGraph, and PostgreSQL.",
    portLabel: "localhost:16686",
  },
  {
    name: "Prometheus",
    url: DEV_LINKS.prometheus,
    description:
      "Query kestrel retrieval latency histograms, request rates, and burn-rate alerting SLIs.",
    portLabel: "localhost:9090",
  },
  {
    name: "Grafana",
    url: DEV_LINKS.grafana,
    description:
      "Local dashboards provisioned against Prometheus and Jaeger datasources.",
    portLabel: "localhost:3001",
  },
  {
    name: "OTel Collector Health",
    url: DEV_LINKS.otelHealth,
    description:
      "Verify collector pipeline health extension status on the local Compose stack.",
    portLabel: "localhost:13133",
  },
];

export default function TracesPage() {
  return (
    <div className="space-y-8">
      <section className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="max-w-2xl space-y-2">
          <p className="font-mono text-[11px] uppercase tracking-[0.08em] text-[var(--ink-muted)]">
            Traces &amp; Telemetry · Milestone M0 Shell
          </p>
          <h1 className="font-serif text-[34px] leading-[1.12] tracking-[-0.025em] text-[var(--ink-strong)] sm:text-[40px]">
            Vendor-neutral GenAI spans without leaking user content.
          </h1>
          <p className="text-[15px] text-[var(--ink-muted)]">
            OpenTelemetry instrumentation emits token counts, chunk IDs,
            latency, RRF scores, and status codes while suppressing raw prompts
            and retrieved document text by default.
          </p>
        </div>

        <span
          className="inline-flex w-fit shrink-0 items-center gap-2 rounded-full border border-[#d6e4d4] bg-[var(--pastel-green-bg)] px-3 py-1.5 font-mono text-[11px] font-medium text-[var(--pastel-green-ink)]"
          title="PII suppression enabled by default"
        >
          <span className="h-1.5 w-1.5 rounded-full bg-[var(--pastel-green-ink)]" />
          PII Suppression Active
        </span>
      </section>

      <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-5 py-4">
        <p className="font-mono text-[10px] uppercase tracking-[0.06em] text-[var(--ink-subtle)]">
          Enforced Telemetry Guardrail
        </p>
        <p className="mt-1.5 break-all font-mono text-[12px] text-[var(--ink-strong)] sm:text-[13px]">
          OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false
        </p>
        <p className="mt-1.5 text-[13px] text-[var(--ink-muted)]">
          Paired with{" "}
          <code className="rounded-sm bg-[var(--canvas)] px-1.5 py-0.5 font-mono text-[12px] text-[var(--ink)]">
            FASTMCP_TELEMETRY_MODE=native
          </code>{" "}
          so MCP tool calls carry standard GenAI semantic attributes without
          exporting raw prompt payloads.
        </p>
      </section>

      <section className="space-y-4">
        <div className="flex items-baseline justify-between">
          <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[var(--ink-strong)]">
            GenAI Span Flow
          </h2>
          <span className="font-mono text-[11px] text-[var(--ink-muted)]">
            FastAPI / FastMCP → LangGraph → PostgreSQL
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
          {SPAN_STEPS.map((item, idx) => (
            <div
              key={item.step}
              className="relative flex flex-col rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4"
            >
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10px] text-[var(--ink-subtle)]">
                  {item.step}
                </span>
                {idx < SPAN_STEPS.length - 1 ? (
                  <span
                    aria-hidden="true"
                    className="hidden font-mono text-[12px] text-[var(--ink-subtle)] md:inline"
                  >
                    →
                  </span>
                ) : null}
              </div>
              <h3 className="mt-2 text-[14px] font-semibold text-[var(--ink-strong)]">
                {item.component}
              </h3>
              <p className="mt-1.5 break-words rounded-sm bg-[var(--canvas)] px-2 py-1 font-mono text-[10.5px] text-[var(--ink)]">
                {item.span}
              </p>
              <p className="mt-2.5 text-[12.5px] leading-relaxed text-[var(--ink-muted)]">
                {item.detail}
              </p>
            </div>
          ))}
        </div>
      </section>

      <section className="space-y-4">
        <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[var(--ink-strong)]">
          Local Observability Endpoints
        </h2>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {OBSERVABILITY_LINKS.map((link) => (
            <a
              key={link.name}
              href={link.url}
              target="_blank"
              rel="noopener noreferrer"
              className="group flex flex-col justify-between rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5 transition-colors hover:border-[var(--border-strong)]"
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-[14px] font-semibold text-[var(--ink-strong)]">
                    {link.name}
                  </h3>
                  <span className="font-mono text-[11px] text-[var(--ink-muted)] transition-colors group-hover:text-[var(--ink-strong)]">
                    Open ↗
                  </span>
                </div>
                <p className="mt-1.5 text-[13px] leading-relaxed text-[var(--ink-muted)]">
                  {link.description}
                </p>
              </div>
              <span className="mt-4 font-mono text-[11px] text-[var(--ink-subtle)]">
                {link.portLabel}
              </span>
            </a>
          ))}
        </div>
      </section>

      <section className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] pb-3">
          <h2 className="text-[13px] font-semibold text-[var(--ink-strong)]">
            Recent Trace Explorer
          </h2>
          <span className="rounded-full border border-[var(--border)] bg-[var(--canvas)] px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-muted)]">
            M2 / M4 Integration
          </span>
        </div>
        <div className="mt-4 rounded-md border border-dashed border-[var(--border-strong)] bg-[var(--surface-muted)] px-5 py-8 text-center">
          <p className="text-[13px] font-medium text-[var(--ink-strong)]">
            No embedded traces in M0
          </p>
          <p className="mt-1 text-[13px] text-[var(--ink-muted)]">
            Live step-by-step trace inspection connects to Jaeger once M2
            FastMCP and LangGraph spans emit from running queries. Use the
            direct Jaeger link above to inspect incoming collector traces.
          </p>
        </div>
      </section>
    </div>
  );
}
