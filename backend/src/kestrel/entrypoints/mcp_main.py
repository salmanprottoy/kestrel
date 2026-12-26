"""FastMCP Streamable HTTP entrypoint skeleton for Kestrel."""

from __future__ import annotations

from fastmcp import FastMCP

from kestrel import __version__

mcp = FastMCP("kestrel")


@mcp.tool()
async def kestrel_status() -> dict[str, str]:
    """Return service name, version, and active milestone status."""
    return {
        "service": "kestrel",
        "version": __version__,
        "status": "ok",
        "milestone": "M0",
    }


# Planned M2 MCP tools (see plan.md Section 6.3):
# - search_knowledge_base(query: str, top_k: int = 5, doc_type: str | None = None) -> dict
# - ask_grounded_agent(question: str, metadata_filter: dict | None = None) -> dict


def main() -> None:
    """Run the Kestrel MCP server over Streamable HTTP."""
    mcp.run(transport="streamable-http", host="0.0.0.0", port=8001)


if __name__ == "__main__":
    main()
