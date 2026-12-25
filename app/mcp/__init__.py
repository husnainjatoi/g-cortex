"""G-Cortex Model Context Protocol (MCP) server package.

Exposes G-Cortex's authenticated campus tools, live read-only resources, workflow prompts,
and Agent Skills over standard JSON-RPC 2.0 MCP transports:
- Streamable HTTP endpoint: `POST /api/mcp` (mounted in FastAPI)
- Local stdio server: `python -m app.mcp --user-id <USER_ID>`
"""
from .server import GCortexMCPServer, mcp_server

__all__ = ["GCortexMCPServer", "mcp_server"]
