export const API_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export const DEV_LINKS = {
  jaeger: "http://localhost:16686",
  prometheus: "http://localhost:9090",
  grafana: "http://localhost:3001",
  otelHealth: "http://localhost:13133",
  mcpEndpoint: "http://localhost:8001/mcp",
} as const;

export const CATEGORIES = [
  "postgresql",
  "pgvector",
  "retrieval",
  "rag_architecture",
  "mcp",
  "langgraph",
  "observability",
  "opentelemetry",
  "kubernetes",
  "helm",
  "terraform",
  "evaluation_security",
] as const;

export type Category = (typeof CATEGORIES)[number];

export function jaegerTraceUrl(
  traceId: string,
  baseUrl: string = DEV_LINKS.jaeger,
): string {
  const normalizedBase = baseUrl.replace(/\/+$/, "");
  return `${normalizedBase}/trace/${encodeURIComponent(traceId)}`;
}
