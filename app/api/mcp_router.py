"""Streamable HTTP Model Context Protocol (MCP) FastAPI router (`/api/mcp`).

Authenticated using the same server-side session cookie (`current_actor`) as the portal and
assistant, preserving identical RBAC, dry-run confirmation gates, and PostgreSQL audit logging.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from app.api.deps import current_actor
from app.mcp.server import ERR_INVALID_REQUEST, ERR_PARSE, PROTOCOL_VERSION, _err, mcp_server
from app.services.actor import Actor

router = APIRouter()


@router.get("/info", summary="Discover G-Cortex MCP server capabilities, tools, resources and prompts")
def mcp_info(actor: Actor = Depends(current_actor)):
    return mcp_server.info()


@router.post("", summary="Model Context Protocol (JSON-RPC 2.0 Streamable HTTP endpoint)")
async def mcp_jsonrpc(request: Request, actor: Actor = Depends(current_actor)):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=200, content=_err(None, ERR_PARSE, "Invalid JSON payload."))

    session_id = request.headers.get("mcp-session-id") or f"mcp-http-{actor.user_id}"

    if isinstance(body, list):
        if not body:
            return JSONResponse(status_code=200, content=_err(None, ERR_INVALID_REQUEST, "Empty JSON-RPC batch."))
        responses = []
        for item in body:
            resp = mcp_server.handle_jsonrpc(item, actor, session_id=session_id)
            if resp is not None:
                responses.append(resp)
        if not responses:
            return Response(status_code=202, headers={"MCP-Protocol-Version": PROTOCOL_VERSION})
        return JSONResponse(content=responses, headers={"MCP-Protocol-Version": PROTOCOL_VERSION})

    resp = mcp_server.handle_jsonrpc(body, actor, session_id=session_id)
    if resp is None:
        return Response(status_code=202, headers={"MCP-Protocol-Version": PROTOCOL_VERSION})
    return JSONResponse(content=resp, headers={"MCP-Protocol-Version": PROTOCOL_VERSION})
