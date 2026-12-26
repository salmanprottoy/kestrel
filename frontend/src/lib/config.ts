export const API_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export const DEV_LINKS = {
  jaeger: "http://localhost:16686",
  prometheus: "http://localhost:9090",
  grafana: "http://localhost:3001",
  otelHealth: "http://localhost:13133",
  mcpEndpoint: "http://localhost:8001/mcp",
} as const;
