"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/Badge";
import {
  ApiRequestError,
  fetchEvalSummary,
  fetchRecentTraces,
  type M2TraceProofReport,
  type RecentTracesResponse,
  type TraceRecord,
  type TraceSpan,
} from "@/lib/api";
import { DEV_LINKS, jaegerTraceUrl } from "@/lib/config";

type ServiceFilter = "all" | "kestrel-api" | "kestrel-mcp";

const SERVICE_TABS: { key: ServiceFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "kestrel-api", label: "kestrel-api" },
  { key: "kestrel-mcp", label: "kestrel-mcp" },
];

interface PositionedSpan {
  span: TraceSpan;
  depth: number;
}

function orderSpansAsTree(spans: TraceSpan[]): PositionedSpan[] {
  if (spans.length === 0) return [];
  const byId = new Set(spans.map((s) => s.span_id));
  const children = new Map<string | null, TraceSpan[]>();

  for (const span of spans) {
    const parentKey =
      span.parent_span_id && byId.has(span.parent_span_id)
        ? span.parent_span_id
        : null;
    const list = children.get(parentKey) ?? [];
    list.push(span);
    children.set(parentKey, list);
  }

  for (const list of children.values()) {
    list.sort((a, b) => a.start_time_offset_ms - b.start_time_offset_ms);
  }

  const ordered: PositionedSpan[] = [];
  const visited = new Set<string>();

  function visit(parentKey: string | null, depth: number) {
    const list = children.get(parentKey);
    if (!list) return;
    for (const span of list) {
      if (visited.has(span.span_id)) continue;
      visited.add(span.span_id);
      ordered.push({ span, depth });
      visit(span.span_id, depth + 1);
    }
  }

  visit(null, 0);

  // Append any disconnected cycle/orphan spans safely
  for (const span of spans) {
    if (!visited.has(span.span_id)) {
      ordered.push({ span, depth: 0 });
    }
  }

  return ordered;
}

function spanBarColor(operationName: string): string {
  const op = operationName.toLowerCase();
  if (op.includes("postgres") || op.includes("db.") || op.includes("hybrid_search")) {
    return "bg-[var(--pastel-green-ink)]";
  }
  if (op.includes("tools/call") || op.includes("mcp")) {
    return "bg-[var(--pastel-yellow-ink)]";
  }
  if (op.includes("agent") || op.includes("retrieve") || op.includes("reformulate") || op.includes("generate")) {
    return "bg-[var(--pastel-blue-ink)]";
  }
  return "bg-[var(--ink-strong)]";
}

function formatMs(value: number): string {
  if (!Number.isFinite(value)) return "—";
  if (value < 1) return `${value.toFixed(3)} ms`;
  if (value < 10) return `${value.toFixed(2)} ms`;
  return `${value.toFixed(1)} ms`;
}

function formatTimestamp(unixMs: number): string {
  if (!Number.isFinite(unixMs) || unixMs <= 0) return "—";
  try {
    return new Date(unixMs).toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return "—";
  }
}

function sortAttributeEntries(
  attributes: Record<string, string | number | boolean | null>,
): [string, string | number | boolean | null][] {
  const priority = (key: string) => {
    if (key.startsWith("gen_ai.")) return 0;
    if (key.startsWith("mcp.")) return 1;
    if (key.startsWith("kestrel.")) return 2;
    if (key.startsWith("fastmcp.")) return 3;
    return 4;
  };
  return Object.entries(attributes).sort(([a], [b]) => {
    const pa = priority(a);
    const pb = priority(b);
    if (pa !== pb) return pa - pb;
    return a.localeCompare(b);
  });
}

function shortTraceId(traceId: string): string {
  return traceId.length > 14 ? `${traceId.slice(0, 8)}…${traceId.slice(-4)}` : traceId;
}

export function TraceInspector() {
  const searchParams = useSearchParams();
  const initialTraceId = searchParams.get("trace_id");

  const [service, setService] = useState<ServiceFilter>("all");
  const [response, setResponse] = useState<RecentTracesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; offline: boolean } | null>(
    null,
  );
  const [selectedTraceId, setSelectedTraceId] = useState<string | null>(
    initialTraceId,
  );
  const [expandedSpanId, setExpandedSpanId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState(false);
  const [traceProof, setTraceProof] = useState<M2TraceProofReport | null>(null);

  const loadTraces = useCallback(async (svc: ServiceFilter) => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchRecentTraces({ service: svc, limit: 20 });
      setResponse(data);
      setSelectedTraceId((prev) => {
        if (prev && data.traces.some((t) => t.trace_id === prev)) return prev;
        return data.traces[0]?.trace_id ?? null;
      });
    } catch (err) {
      if (err instanceof ApiRequestError) {
        setError({ message: err.message, offline: err.offline });
      } else {
        setError({
          message:
            err instanceof Error ? err.message : "Unable to fetch recent traces.",
          offline: false,
        });
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadTraces(service);
  }, [service, loadTraces]);

  useEffect(() => {
    let active = true;
    void fetchEvalSummary()
      .then((data) => {
        if (active) setTraceProof(data.trace_proof);
      })
      .catch(() => {
        // Proof cards are optional supplementary evidence
      });
    return () => {
      active = false;
    };
  }, []);

  const selectedTrace: TraceRecord | null = useMemo(() => {
    if (!response) return null;
    if (selectedTraceId) {
      const match = response.traces.find((t) => t.trace_id === selectedTraceId);
      if (match) return match;
    }
    return response.traces[0] ?? null;
  }, [response, selectedTraceId]);

  const orderedSpans = useMemo(
    () => (selectedTrace ? orderSpansAsTree(selectedTrace.spans) : []),
    [selectedTrace],
  );

  const jaegerBase = response?.jaeger_url || DEV_LINKS.jaeger;

  const handleCopyTraceId = useCallback(async (traceId: string) => {
    try {
      await navigator.clipboard.writeText(traceId);
      setCopiedId(true);
      window.setTimeout(() => setCopiedId(false), 1800);
    } catch {
      // Clipboard API unavailable in non-secure context
    }
  }, []);

  return (
    <div className="space-y-6">
      {/* Controls Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-3 sm:px-5">
        <div
          role="tablist"
          aria-label="Filter traces by service"
          className="flex flex-wrap items-center gap-1"
        >
          {SERVICE_TABS.map((tab) => {
            const active = service === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => {
                  setService(tab.key);
                  setExpandedSpanId(null);
                }}
                className={`rounded-md px-3 py-1.5 font-mono text-[11.5px] transition-colors ${
                  active
                    ? "bg-[var(--ink-strong)] font-medium text-white"
                    : "bg-[var(--canvas)] text-[var(--ink-muted)] hover:text-[var(--ink-strong)]"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-2.5">
          {response ? (
            <Badge tone={response.jaeger_available ? "green" : "yellow"} dot>
              {response.jaeger_available ? "Jaeger Connected" : "Jaeger Offline"}
            </Badge>
          ) : null}
          <button
            type="button"
            onClick={() => void loadTraces(service)}
            disabled={loading}
            className="rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--ink-strong)] transition-colors hover:bg-[var(--canvas)] disabled:opacity-50"
          >
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </div>

      {/* API Error */}
      {error ? (
        <section
          role="alert"
          className="rounded-lg border border-[var(--pastel-red-border)] bg-[var(--pastel-red-bg)] px-5 py-4 text-[var(--pastel-red-ink)]"
        >
          <p className="text-[13.5px] font-semibold">
            {error.offline ? "Kestrel API Unreachable" : "Trace Query Failed"}
          </p>
          <p className="mt-1 text-[13px]">{error.message}</p>
        </section>
      ) : null}

      {/* Jaeger Offline Notice */}
      {!error && response && !response.jaeger_available ? (
        <section className="rounded-lg border border-[var(--pastel-yellow-border)] bg-[var(--pastel-yellow-bg)] px-5 py-4 text-[var(--pastel-yellow-ink)]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[13.5px] font-semibold">
              Jaeger is currently unreachable
            </p>
            <a
              href={jaegerBase}
              target="_blank"
              rel="noopener noreferrer"
              className="font-mono text-[11.5px] underline"
            >
              {jaegerBase} ↗
            </a>
          </div>
          <p className="mt-1 text-[13px]">
            Start the local observability stack with{" "}
            <code className="font-mono text-[12px]">make up</code> to browse live
            distributed traces. Archived M2 trace proofs are shown below when
            available.
          </p>
        </section>
      ) : null}

      {/* Master-Detail Waterfall */}
      {response && response.jaeger_available ? (
        <section className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Trace List */}
          <div className="overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)] lg:col-span-4">
            <div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-3">
              <h2 className="text-[12.5px] font-semibold text-[var(--ink-strong)]">
                Recent Traces
              </h2>
              <span className="font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                {response.traces.length}
              </span>
            </div>

            {response.traces.length === 0 ? (
              <div className="p-5 text-center text-[12.5px] text-[var(--ink-muted)]">
                No traces found for{" "}
                <code className="font-mono text-[11.5px]">{service}</code>. Run a
                query in the Playground to emit spans.
              </div>
            ) : (
              <ul className="max-h-[560px] divide-y divide-[var(--border)] overflow-y-auto">
                {response.traces.map((trace) => {
                  const isSelected = selectedTrace?.trace_id === trace.trace_id;
                  return (
                    <li key={trace.trace_id}>
                      <button
                        type="button"
                        onClick={() => {
                          setSelectedTraceId(trace.trace_id);
                          setExpandedSpanId(null);
                        }}
                        aria-pressed={isSelected}
                        className={`w-full px-4 py-3 text-left transition-colors ${
                          isSelected
                            ? "bg-[var(--canvas)]"
                            : "hover:bg-[var(--surface-muted)]"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate font-mono text-[11.5px] font-semibold text-[var(--ink-strong)]">
                            {trace.root_operation}
                          </span>
                          <span className="shrink-0 font-mono text-[11px] font-medium text-[var(--ink-strong)] tabular-nums">
                            {formatMs(trace.duration_ms)}
                          </span>
                        </div>
                        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1.5">
                          <Badge
                            tone={
                              trace.service_name === "kestrel-mcp"
                                ? "yellow"
                                : "blue"
                            }
                          >
                            {trace.service_name}
                          </Badge>
                          <span className="font-mono text-[10.5px] text-[var(--ink-subtle)] tabular-nums">
                            {trace.span_count} spans · {formatTimestamp(trace.start_time_unix_ms)}
                          </span>
                        </div>
                        <p className="mt-1 font-mono text-[10px] text-[var(--ink-subtle)]">
                          {shortTraceId(trace.trace_id)}
                        </p>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {/* Span Waterfall */}
          <div className="overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface)] lg:col-span-8">
            {!selectedTrace ? (
              <div className="flex h-full min-h-[240px] items-center justify-center p-6 text-center text-[13px] text-[var(--ink-muted)]">
                Select a trace to inspect its distributed span waterfall.
              </div>
            ) : (
              <div>
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border)] px-5 py-3.5">
                  <div className="min-w-0">
                    <h2 className="truncate font-mono text-[13px] font-semibold text-[var(--ink-strong)]">
                      {selectedTrace.root_operation}
                    </h2>
                    <div className="mt-1 flex flex-wrap items-center gap-2 font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                      <span title={selectedTrace.trace_id}>
                        id: {shortTraceId(selectedTrace.trace_id)}
                      </span>
                      <button
                        type="button"
                        onClick={() => void handleCopyTraceId(selectedTrace.trace_id)}
                        className="rounded-xs border border-[var(--border)] bg-[var(--canvas)] px-1.5 py-0.5 text-[10px] text-[var(--ink)] hover:border-[var(--border-strong)]"
                      >
                        {copiedId ? "Copied" : "Copy ID"}
                      </button>
                      <span>· {formatMs(selectedTrace.duration_ms)}</span>
                      <span>· {selectedTrace.span_count} spans</span>
                    </div>
                  </div>
                  <a
                    href={jaegerTraceUrl(selectedTrace.trace_id, jaegerBase)}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="shrink-0 rounded-md border border-[var(--border-strong)] bg-[var(--surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--ink-strong)] transition-colors hover:bg-[var(--canvas)]"
                  >
                    Open in Jaeger ↗
                  </a>
                </div>

                {/* Legend */}
                <div className="flex flex-wrap items-center gap-4 border-b border-[var(--border)] bg-[var(--surface-muted)] px-5 py-2 font-mono text-[10px] text-[var(--ink-muted)]">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-xs bg-[var(--ink-strong)]" />
                    HTTP / Root
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-xs bg-[var(--pastel-yellow-ink)]" />
                    MCP Tool
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-xs bg-[var(--pastel-blue-ink)]" />
                    LangGraph Agent
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-xs bg-[var(--pastel-green-ink)]" />
                    Hybrid Search / PG
                  </span>
                </div>

                {/* Waterfall Rows */}
                <div className="divide-y divide-[var(--border)]">
                  {orderedSpans.map(({ span, depth }) => {
                    const total = Math.max(selectedTrace.duration_ms, 0.001);
                    const leftPct = Math.min(
                      99,
                      Math.max(0, (span.start_time_offset_ms / total) * 100),
                    );
                    const widthPct = Math.min(
                      100 - leftPct,
                      Math.max(1.2, (span.duration_ms / total) * 100),
                    );
                    const isExpanded = expandedSpanId === span.span_id;
                    const attrs = sortAttributeEntries(span.attributes ?? {});

                    return (
                      <div key={span.span_id}>
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedSpanId((prev) =>
                              prev === span.span_id ? null : span.span_id,
                            )
                          }
                          aria-expanded={isExpanded}
                          className={`grid w-full grid-cols-12 items-center gap-3 px-4 py-2.5 text-left transition-colors ${
                            isExpanded
                              ? "bg-[var(--surface-muted)]"
                              : "hover:bg-[var(--surface-muted)]/60"
                          }`}
                        >
                          <div
                            className="col-span-6 min-w-0 sm:col-span-5"
                            style={{ paddingLeft: `${Math.min(depth, 5) * 12}px` }}
                          >
                            <p
                              className="truncate font-mono text-[11.5px] font-medium text-[var(--ink-strong)]"
                              title={span.operation_name}
                            >
                              {isExpanded ? "▾ " : "▸ "}
                              {span.operation_name}
                            </p>
                            <p className="truncate font-mono text-[10px] text-[var(--ink-subtle)]">
                              {span.service_name}
                            </p>
                          </div>

                          <div className="col-span-4 sm:col-span-5">
                            <div className="relative h-3.5 w-full rounded-xs bg-[var(--canvas)]">
                              <div
                                className={`absolute top-0.5 bottom-0.5 rounded-xs ${spanBarColor(span.operation_name)}`}
                                style={{
                                  left: `${leftPct}%`,
                                  width: `${widthPct}%`,
                                }}
                              />
                            </div>
                          </div>

                          <div className="col-span-2 text-right font-mono text-[11px] text-[var(--ink-muted)] tabular-nums">
                            {formatMs(span.duration_ms)}
                          </div>
                        </button>

                        {isExpanded ? (
                          <div className="border-t border-[var(--border)] bg-[var(--surface-muted)] px-5 py-3.5">
                            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 font-mono text-[10.5px] text-[var(--ink-subtle)]">
                              <span>
                                span_id: {span.span_id} · offset:{" "}
                                {formatMs(span.start_time_offset_ms)}
                              </span>
                              <span>{attrs.length} attributes</span>
                            </div>

                            {attrs.length === 0 ? (
                              <p className="font-mono text-[11.5px] text-[var(--ink-subtle)]">
                                No span attributes recorded.
                              </p>
                            ) : (
                              <div className="overflow-x-auto rounded-md border border-[var(--border)] bg-[var(--surface)]">
                                <table className="w-full border-collapse text-left font-mono text-[11px]">
                                  <tbody className="divide-y divide-[var(--border)]">
                                    {attrs.map(([k, v]) => {
                                      const isHighlighted =
                                        k.startsWith("gen_ai.") ||
                                        k.startsWith("mcp.") ||
                                        k.startsWith("kestrel.");
                                      return (
                                        <tr key={k}>
                                          <td
                                            className={`w-1/3 px-3 py-1.5 align-top whitespace-nowrap ${
                                              isHighlighted
                                                ? "font-semibold text-[var(--ink-strong)]"
                                                : "text-[var(--ink-muted)]"
                                            }`}
                                          >
                                            {k}
                                          </td>
                                          <td className="break-all px-3 py-1.5 text-[var(--ink)]">
                                            {v === null ? "null" : String(v)}
                                          </td>
                                        </tr>
                                      );
                                    })}
                                  </tbody>
                                </table>
                              </div>
                            )}
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </section>
      ) : null}

      {/* Loading placeholder */}
      {loading && !response ? (
        <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-8 text-center">
          <p className="font-mono text-[12.5px] text-[var(--ink-muted)]">
            Fetching recent traces from Jaeger via /v1/traces/recent…
          </p>
        </div>
      ) : null}

      {/* Archived M2 Trace Proof Cards */}
      {traceProof ? (
        <section
          aria-label="Archived M2 trace proof"
          className="space-y-3 border-t border-[var(--border)] pt-6"
        >
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[var(--ink-strong)]">
              Archived M2 Trace &amp; PII Audit Proof
            </h2>
            <span className="font-mono text-[11px] text-[var(--ink-subtle)]">
              m2_trace_proof.json · capture_content=
              {String(traceProof.otel_capture_message_content)}
            </span>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {traceProof.mcp_verification ? (
              <article className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
                    kestrel-mcp
                  </span>
                  <Badge tone="green">
                    {traceProof.mcp_verification.span_names.length} spans
                  </Badge>
                </div>
                <p className="mt-2 font-mono text-[12px] font-medium text-[var(--ink-strong)]">
                  tools/call ask_grounded_agent
                </p>
                <p className="mt-1.5 text-[12px] text-[var(--ink-muted)]">
                  Verified{" "}
                  <code className="font-mono text-[11px]">
                    gen_ai.operation.name=&quot;execute_tool&quot;
                  </code>{" "}
                  with{" "}
                  <code className="font-mono text-[11px]">
                    {traceProof.fastmcp_telemetry_mode}
                  </code>{" "}
                  telemetry mode.
                </p>
                <p className="mt-2 font-mono text-[10.5px] text-[var(--ink-subtle)]">
                  trace: {shortTraceId(traceProof.mcp_verification.jaeger_trace_id)}
                </p>
              </article>
            ) : null}

            {traceProof.api_verification ? (
              <article className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
                    kestrel-api
                  </span>
                  <Badge tone="blue">
                    {traceProof.api_verification.span_names.length} spans
                  </Badge>
                </div>
                <p className="mt-2 font-mono text-[12px] font-medium text-[var(--ink-strong)]">
                  POST /v1/query · SSE
                </p>
                <p className="mt-1.5 text-[12px] text-[var(--ink-muted)]">
                  Events verified:{" "}
                  <code className="font-mono text-[11px]">
                    {traceProof.api_verification.sse_event_types.join(", ")}
                  </code>
                  . Abstention:{" "}
                  <code className="font-mono text-[11px]">
                    {traceProof.api_verification.abstention_reason}
                  </code>
                  .
                </p>
                <p className="mt-2 font-mono text-[10.5px] text-[var(--ink-subtle)]">
                  trace: {shortTraceId(traceProof.api_verification.jaeger_trace_id)}
                </p>
              </article>
            ) : null}

            {traceProof.pii_audit ? (
              <article className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[10px] uppercase tracking-[0.05em] text-[var(--ink-subtle)]">
                    PII Audit
                  </span>
                  <Badge
                    tone={traceProof.pii_audit.pii_leak_count === 0 ? "green" : "red"}
                  >
                    {traceProof.pii_audit.pii_leak_count} leaks
                  </Badge>
                </div>
                <p className="mt-2 font-mono text-[12px] font-medium text-[var(--ink-strong)] tabular-nums">
                  {traceProof.pii_audit.traces_inspected} traces inspected
                </p>
                <p className="mt-1.5 text-[12px] text-[var(--ink-muted)]">
                  Verified {traceProof.pii_audit.canary_checks.length} canary
                  strings and {traceProof.pii_audit.excerpt_prefix_checks_count}{" "}
                  document excerpt prefixes absent from exported spans.
                </p>
              </article>
            ) : null}
          </div>
        </section>
      ) : null}
    </div>
  );
}
