import { API_URL } from "@/lib/config";

/* -------------------------------------------------------------------------- */
/*                               Query & SSE                                  */
/* -------------------------------------------------------------------------- */

export interface QueryCitation {
  chunk_id: string;
  document_id: string;
  source_uri: string;
  excerpt: string;
  rrf_score: number;
}

export interface QueryStepEvent {
  node: string;
  attempt: number;
  candidate_count: number;
  mean_rrf: number;
  duration_ms: number;
  detail: string;
}

export interface QueryAnswerEvent {
  answer: string;
  grounded: boolean;
  citations: QueryCitation[];
  abstention_reason: string | null;
  attempts: number;
  degraded: boolean;
  trace_id: string | null;
}

export interface QueryDoneEvent {
  trace_id: string | null;
  duration_ms: number;
  attempts: number;
  grounded: boolean;
  candidates_considered: number;
}

export interface QueryErrorEvent {
  message: string;
  code?: string;
}

export type QueryStreamEvent =
  | { event: "step"; data: QueryStepEvent }
  | { event: "answer"; data: QueryAnswerEvent }
  | { event: "done"; data: QueryDoneEvent }
  | { event: "error"; data: QueryErrorEvent };

export interface QueryRequestOptions {
  question: string;
  category?: string | null;
  signal?: AbortSignal;
  onEvent: (event: QueryStreamEvent) => void;
}

export interface DocumentChunk {
  id: string;
  document_id: string;
  chunk_index: number;
  content: string;
  token_count: number;
  metadata: Record<string, unknown>;
}

/* -------------------------------------------------------------------------- */
/*                              Evals Summary                                 */
/* -------------------------------------------------------------------------- */

export interface AblationThresholds {
  faithfulness_floor: number;
  context_precision_floor: number;
  context_recall_floor: number;
  abstention_accuracy_floor: number;
  retrieval_p95_limit_ms: number;
}

export interface AblationProfile {
  profile: string;
  alpha: number;
  ef_search: number;
  enable_reranker: boolean;
  top_k: number;
  scorer_name: string | null;
  total_cases: number;
  answerable_cases: number;
  unanswerable_cases: number;
  faithfulness: number;
  context_precision: number;
  context_recall: number;
  abstention_accuracy: number;
  retrieval_p50_ms: number;
  retrieval_p95_ms: number;
  passed: boolean;
  failures: string[];
  false_abstentions: string[];
  false_groundings: string[];
}

export interface Adr003Decision {
  enable_reranker_recommended: boolean;
  baseline_profile: string;
  baseline_context_precision: number;
  precision_threshold: number;
  rerank_context_precision: number;
  precision_gain_pct: number;
  required_gain_pct: number;
  rerank_p95_ms: number;
  p95_limit_ms: number;
  scorer_name: string;
  rationale: string;
}

export interface AblationReport {
  timestamp_utc: string;
  dataset_path: string;
  total_cases: number;
  judge_mode: string;
  embedding_provider: string;
  reranker_note?: string;
  corpus?: {
    documents: number;
    chunks: number;
    postgres_version: string;
  };
  thresholds: AblationThresholds;
  profiles: Record<string, AblationProfile>;
  adr_003_decision: Adr003Decision;
}

export interface RagasCategoryMetrics {
  count: number;
  faithfulness: number | null;
  context_precision: number | null;
  context_recall: number | null;
  abstention_accuracy: number | null;
  mean_retrieval_ms: number;
}

export interface RagasSweepReport {
  timestamp_utc: string;
  dataset_path: string;
  profile: string;
  judge_mode: string;
  judge_model: string | null;
  ragas_hook: string | null;
  total_cases: number;
  answerable_cases: number;
  unanswerable_cases: number;
  overall: {
    faithfulness: number;
    context_precision: number;
    context_recall: number;
    abstention_accuracy: number;
    retrieval_p50_ms: number;
    retrieval_p95_ms: number;
  };
  by_category: Record<string, RagasCategoryMetrics>;
  thresholds: AblationThresholds;
  false_abstentions: string[];
  false_groundings: string[];
  passed: boolean;
  failures: string[];
}

export interface StorageVariant {
  table: string;
  type: string;
  heap_bytes: number;
  heap_kib: number;
  table_incl_toast_bytes: number;
  table_incl_toast_kib: number;
  table_incl_toast_mib: number;
  hnsw_index_bytes: number;
  hnsw_index_kib: number;
  hnsw_index_mib: number;
  total_relation_bytes: number;
  total_relation_kib: number;
  total_relation_mib: number;
}

export interface PgvectorPlanReport {
  timestamp_utc: string;
  postgres_version: string;
  pgvector_version: string;
  explain_config?: {
    query: string;
    lexical_match_count_seeded: number;
    metadata_filter?: Record<string, unknown>;
    top_k: number;
    candidate_k: number;
    alpha: number;
    ef_search: number;
  };
  seeded_corpus?: {
    documents: number;
    document_chunks: number;
    heap_kib: number;
    table_incl_toast_kib: number;
    total_relation_kib: number;
  };
  latency: {
    warmup_queries: number;
    measured_queries: number;
    top_k: number;
    candidate_k: number;
    alpha: number;
    ef_search: number;
    min_ms: number;
    p50_ms: number;
    p95_ms: number;
    p99_ms: number;
    max_ms: number;
    mean_ms: number;
    slo_p95_ms: number;
    slo_p95_passed: boolean;
  };
  scale_crossover_proof: {
    table: string;
    multiplier: number;
    row_count: number;
    heap_kib: number;
    table_incl_toast_mib: number;
    total_relation_mib: number;
    enable_seqscan_override: boolean;
    checks: {
      uses_hnsw: boolean;
      uses_fts_gin: boolean;
      no_seq_scan_on_chunks: boolean;
      execution_under_slo_ms: boolean;
    };
    plan: {
      planning_time_ms: number;
      execution_time_ms: number;
      node_types: string[];
      index_names: string[];
      seq_scan_relations: string[];
      seq_scan_on_target: boolean;
    };
  };
  storage_comparison: {
    embedding_dim: number;
    hnsw_params: { m: number; ef_construction: number };
    row_count: number;
    float32: StorageVariant;
    halfvec: StorageVariant;
    savings_percent: {
      heap_bytes_pct: number;
      table_incl_toast_bytes_pct: number;
      hnsw_index_bytes_pct: number;
      total_relation_bytes_pct: number;
    };
  };
}

export interface M2TraceProofReport {
  verified_at_utc: string;
  jaeger_base_url: string;
  otlp_endpoint: string;
  otel_capture_message_content: boolean;
  fastmcp_telemetry_mode: string;
  mcp_verification?: {
    status_milestone: string;
    search_candidate_count: number;
    agent_grounded: boolean;
    agent_citation_count: number;
    agent_attempts: number;
    agent_trace_id_returned: string;
    inspect_chunk_count: number;
    jaeger_trace_id: string;
    span_names: string[];
    genai_attributes: Record<string, string | number | boolean>;
  };
  api_verification?: {
    json_grounded: boolean;
    json_citation_count: number;
    json_attempts: number;
    json_trace_id_returned: string;
    sse_verified: boolean;
    sse_event_types: string[];
    abstention_verified: boolean;
    abstention_reason: string;
    jaeger_trace_id: string;
    span_names: string[];
  };
  pii_audit?: {
    traces_inspected: number;
    canary_checks: string[];
    excerpt_prefix_checks_count: number;
    pii_leak_count: number;
  };
}

export interface EvalsSummaryResponse {
  available: boolean;
  artifacts_dir: string;
  ablation: AblationReport | null;
  pgvector_plan: PgvectorPlanReport | null;
  ragas_sweep: RagasSweepReport | null;
  trace_proof: M2TraceProofReport | null;
}

/* -------------------------------------------------------------------------- */
/*                                 Traces                                     */
/* -------------------------------------------------------------------------- */

export interface TraceSpan {
  span_id: string;
  parent_span_id: string | null;
  operation_name: string;
  service_name: string;
  start_time_offset_ms: number;
  duration_ms: number;
  attributes: Record<string, string | number | boolean | null>;
}

export interface TraceRecord {
  trace_id: string;
  service_name: string;
  root_operation: string;
  start_time_unix_ms: number;
  duration_ms: number;
  span_count: number;
  spans: TraceSpan[];
}

export interface RecentTracesResponse {
  jaeger_available: boolean;
  jaeger_url: string;
  traces: TraceRecord[];
}

/* -------------------------------------------------------------------------- */
/*                              API Client                                    */
/* -------------------------------------------------------------------------- */

export class ApiRequestError extends Error {
  readonly status?: number;
  readonly offline: boolean;

  constructor(message: string, options?: { status?: number; offline?: boolean }) {
    super(message);
    this.name = "ApiRequestError";
    this.status = options?.status;
    this.offline = options?.offline ?? false;
  }
}

function parseSseBlock(block: string): QueryStreamEvent | null {
  const lines = block.split(/\r?\n/);
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) continue;
    const colonIdx = line.indexOf(":");
    const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
    const rawValue = colonIdx === -1 ? "" : line.slice(colonIdx + 1);
    const value = rawValue.startsWith(" ") ? rawValue.slice(1) : rawValue;

    if (field === "event") {
      eventName = value.trim();
    } else if (field === "data") {
      dataLines.push(value);
    }
  }

  if (dataLines.length === 0) return null;
  const payloadText = dataLines.join("\n").trim();
  if (!payloadText) return null;

  let parsed: unknown;
  try {
    parsed = JSON.parse(payloadText);
  } catch {
    if (eventName === "error") {
      return { event: "error", data: { message: payloadText } };
    }
    return null;
  }

  switch (eventName) {
    case "step":
      return { event: "step", data: parsed as QueryStepEvent };
    case "answer":
      return { event: "answer", data: parsed as QueryAnswerEvent };
    case "done":
      return { event: "done", data: parsed as QueryDoneEvent };
    case "error": {
      const errObj =
        typeof parsed === "object" && parsed !== null
          ? (parsed as Record<string, unknown>)
          : {};
      return {
        event: "error",
        data: {
          message:
            typeof errObj.message === "string"
              ? errObj.message
              : typeof errObj.detail === "string"
                ? errObj.detail
                : JSON.stringify(parsed),
          code: typeof errObj.code === "string" ? errObj.code : undefined,
        },
      };
    }
    default:
      return null;
  }
}

export async function streamQuery({
  question,
  category,
  signal,
  onEvent,
}: QueryRequestOptions): Promise<void> {
  const body = {
    question: question.trim(),
    metadata_filter: category && category !== "all" ? { category } : null,
    stream: true,
  };

  let res: Response;
  try {
    res = await fetch(`${API_URL}/v1/query`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(body),
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiRequestError(
      `Cannot reach Kestrel API at ${API_URL}. Verify the backend server is running.`,
      { offline: true },
    );
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const payload = (await res.json()) as { detail?: string; message?: string };
      if (typeof payload.detail === "string") detail = payload.detail;
      else if (typeof payload.message === "string") detail = payload.message;
    } catch {
      // Keep HTTP status fallback
    }
    throw new ApiRequestError(detail, { status: res.status, offline: false });
  }

  const contentType = res.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    const data = (await res.json()) as QueryAnswerEvent;
    onEvent({ event: "answer", data });
    onEvent({
      event: "done",
      data: {
        trace_id: data.trace_id ?? null,
        duration_ms: 0,
        attempts: data.attempts ?? 1,
        grounded: data.grounded,
        candidates_considered: data.citations?.length ?? 0,
      },
    });
    return;
  }

  if (!res.body) {
    throw new ApiRequestError("Response stream is empty.", { offline: false });
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const normalized = buffer.replace(/\r\n/g, "\n");
      const parts = normalized.split("\n\n");
      buffer = parts.pop() ?? "";

      for (const part of parts) {
        const parsed = parseSseBlock(part);
        if (parsed) onEvent(parsed);
      }
    }

    buffer += decoder.decode();
    const tail = buffer.replace(/\r\n/g, "\n").trim();
    if (tail) {
      for (const part of tail.split("\n\n")) {
        const parsed = parseSseBlock(part);
        if (parsed) onEvent(parsed);
      }
    }
  } finally {
    reader.releaseLock();
  }
}

async function fetchJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      cache: "no-store",
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiRequestError(
      `Cannot reach Kestrel API at ${API_URL}. Verify the backend server is running.`,
      { offline: true },
    );
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const payload = (await res.json()) as { detail?: string; message?: string };
      if (typeof payload.detail === "string") detail = payload.detail;
      else if (typeof payload.message === "string") detail = payload.message;
    } catch {
      // Keep HTTP status fallback
    }
    throw new ApiRequestError(detail, { status: res.status, offline: false });
  }

  return (await res.json()) as T;
}

export async function fetchDocumentChunks(
  documentId: string,
  signal?: AbortSignal,
): Promise<DocumentChunk[]> {
  return fetchJson<DocumentChunk[]>(
    `/v1/documents/${encodeURIComponent(documentId)}/chunks`,
    signal,
  );
}

export async function fetchEvalSummary(
  signal?: AbortSignal,
): Promise<EvalsSummaryResponse> {
  return fetchJson<EvalsSummaryResponse>("/v1/evals/summary", signal);
}

export async function fetchRecentTraces(options?: {
  service?: "kestrel-api" | "kestrel-mcp" | "all";
  limit?: number;
  signal?: AbortSignal;
}): Promise<RecentTracesResponse> {
  const params = new URLSearchParams();
  if (options?.service && options.service !== "all") {
    params.set("service", options.service);
  }
  params.set("limit", String(options?.limit ?? 20));
  return fetchJson<RecentTracesResponse>(
    `/v1/traces/recent?${params.toString()}`,
    options?.signal,
  );
}
