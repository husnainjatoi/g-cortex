"""Stdio transport entry point for the G-Cortex MCP Server.

Allows MCP hosts (Claude Desktop, Cursor, VS Code, Antigravity, MCP Inspector) to connect
directly over stdin/stdout using newline-delimited JSON-RPC 2.0:

    python -m app.mcp --user-id 2024405
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from app import db
from app.mcp.server import ERR_PARSE, _err, mcp_server
from app.services.actor import Actor

logging.basicConfig(stream=sys.stderr, level=logging.WARNING)


def _resolve_actor(user_id: str) -> Actor:
    row = db.query_one("SELECT user_id, full_name, role FROM users WHERE user_id = %s", (user_id,))
    if not row:
        raise SystemExit(f"Unknown user_id '{user_id}' in database.")
    scopes_rows = db.query_all("SELECT scope FROM admin_scopes WHERE user_id = %s", (user_id,)) if row["role"] == "admin" else []
    scopes = frozenset(r["scope"] for r in scopes_rows)
    return Actor(
        user_id=row["user_id"],
        role=row["role"],
        scopes=scopes,
        channel="mcp",
        full_name=row["full_name"] or "",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the G-Cortex MCP Server over stdio (JSON-RPC 2.0).")
    parser.add_argument("--user-id", default=os.getenv("GCORTEX_MCP_USER_ID", "2024405"),
                        help="Authenticated G-Cortex user_id to bind stdio MCP tool calls to (default: 2024405).")
    args = parser.parse_args()
    actor = _resolve_actor(args.user_id)

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = _err(None, ERR_PARSE, f"Parse error: {exc.msg}")
        else:
            resp = mcp_server.handle_jsonrpc(payload, actor, session_id=f"mcp-stdio-{actor.user_id}")
        if resp is not None:
            sys.stdout.write(json.dumps(resp, default=str) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
