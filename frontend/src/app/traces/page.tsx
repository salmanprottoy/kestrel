import { Suspense } from "react";
import { TraceInspector } from "@/components/TraceInspector";
import { DEV_LINKS } from "@/lib/config";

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
] as const;

export default function TracesPage() {
  return (
    <div className="space-y-8">
      <section className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="max-w-2xl space-y-2">
          <p className="font-mono text-[11px] uppercase tracking-[0.08em] text-[var(--ink-muted)]">
            Traces &amp; Telemetry
          </p>
          <h1 className="font-serif text-[34px] leading-[1.12] tracking-[-0.025em] text-[var(--ink-strong)] sm:text-[40px]">
            Vendor-neutral GenAI spans without leaking user content.
          </h1>
          <p className="text-[15px] text-[var(--ink-muted)]">
            Explore live Jaeger traces across{" "}
            <code className="rounded-sm bg-[var(--surface)] px-1.5 py-0.5 font-mono text-[13px] text-[var(--ink)]">
              kestrel-api
            </code>{" "}
            and{" "}
            <code className="rounded-sm bg-[var(--surface)] px-1.5 py-0.5 font-mono text-[13px] text-[var(--ink)]">
              kestrel-mcp
            </code>{" "}
            with proportional span waterfalls and GenAI semantic attributes.
          </p>
        </div>

        <span
          className="inline-flex w-fit shrink-0 items-center gap-2 rounded-full border border-[var(--pastel-green-border)] bg-[var(--pastel-green-bg)] px-3 py-1.5 font-mono text-[11px] font-medium text-[var(--pastel-green-ink)]"
          title="PII suppression enabled by default"
        >
          <span
            aria-hidden="true"
            className="h-1.5 w-1.5 rounded-full bg-[var(--pastel-green-ink)]"
          />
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
          so MCP tool calls emit standard GenAI semantic attributes without
          exporting raw prompt payloads.
        </p>
      </section>

      <Suspense
        fallback={
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-8 text-center font-mono text-[12.5px] text-[var(--ink-muted)]">
            Loading trace inspector…
          </div>
        }
      >
        <TraceInspector />
      </Suspense>

      <section className="space-y-4 border-t border-[var(--border)] pt-6">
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
    </div>
  );
}
