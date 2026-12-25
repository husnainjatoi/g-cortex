"""Assistant REST API. Every call is authenticated; the assistant acts only as the signed-in user."""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.agents import skills_registry
from app.agents.central_orchestrator import get_orchestrator, session_manager
from app.api.deps import current_actor
from app.mcp.server import mcp_server
from app.services import pending_actions
from app.services.actor import Actor

_SUBAGENT_LABELS = {
    "course_management_subagent": "🎓 Course Management Subagent",
    "mess_management_subagent": "🍽️ Mess Management Subagent",
    "requisition_management_subagent": "🏛️ Requisition Management Subagent",
    "central_orchestrator": "🤖 G-Cortex Central Orchestrator",
}

router = APIRouter()


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, description="Natural-language request")
    session_id: Optional[str] = Field(None, max_length=64, description="Existing conversation id; omitted/unknown starts a new one")


class ChatResponse(BaseModel):
    session_id: str
    user_id: str
    query: str
    reply: str
    routed_to: List[str]
    routed_to_labels: List[str]
    intent: str
    reasoning: Optional[str] = None
    pending_actions: List[Dict[str, Any]] = []
    executed: Optional[Dict[str, Any]] = None


@router.post("/chat", response_model=ChatResponse, summary="Send a message to the G-Cortex assistant")
async def send_chat_message(payload: ChatRequest, actor: Actor = Depends(current_actor)):
    clean = payload.message.strip()
    if not clean:
        raise HTTPException(status_code=400, detail="Message cannot be blank.")
    result = await get_orchestrator().process_query(clean, payload.session_id, actor)
    return ChatResponse(**result)


@router.post("/actions/{action_id}/confirm", summary="Confirm a staged action (button equivalent of replying 'yes')")
def confirm_action(action_id: str, actor: Actor = Depends(current_actor)):
    out = pending_actions.confirm(actor, action_id)
    return out


@router.post("/actions/{action_id}/cancel", summary="Cancel a staged action")
def cancel_action(action_id: str, actor: Actor = Depends(current_actor)):
    return pending_actions.cancel(actor, action_id)


@router.post("/session", summary="Start a fresh conversation")
def create_new_session(actor: Actor = Depends(current_actor)):
    s = session_manager.create_session(user_id=actor.user_id)
    return {"session_id": s.session_id, "user_id": s.user_id, "created_at": s.created_at, "status": "active"}


@router.get("/session/{session_id}/history", summary="Conversation history (own sessions only)")
def get_session_history(session_id: str, actor: Actor = Depends(current_actor)):
    s = session_manager.get_session(session_id, actor.user_id)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found.")
    pending = pending_actions.pending_for_session(actor, session_id)
    return {"session_id": s.session_id, "user_id": s.user_id, "created_at": s.created_at, "last_active": s.last_active,
            "message_count": len(s.messages), "messages": [m.to_dict() for m in s.messages],
            "pending_actions": [{"action_id": p["action_id"], "summary": p["summary"], "tool": p["tool"]} for p in pending]}


@router.delete("/session/{session_id}", summary="Delete a conversation")
def delete_session(session_id: str, actor: Actor = Depends(current_actor)):
    if not session_manager.delete_session(session_id, actor.user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found.")
    return {"deleted": True}


@router.get("/sessions", summary="Your conversations")
def list_sessions(actor: Actor = Depends(current_actor)):
    return session_manager.list_sessions(actor.user_id)


@router.get("/skills", summary="Registered Agent Skills (SKILL.md workflows)")
def list_registered_skills(domain: Optional[str] = None, actor: Actor = Depends(current_actor)):
    rows = skills_registry.list_skills(domain=domain, include_instructions=True)
    return {"count": len(rows), "skills": rows}


@router.get("/status", summary="Assistant status, subagents, tools, Agent Skills, MCP, and RAG")
def orchestrator_status(actor: Actor = Depends(current_actor)):
    orch = get_orchestrator()
    mcp_info = mcp_server.info()
    skills = skills_registry.list_skills(include_instructions=False)
    return {
        "orchestrator": "online" if orch.client else "model_unavailable",
        "model": orch.model_name,
        "subagents": [{"id": k, "label": v} for k, v in _SUBAGENT_LABELS.items() if k != "central_orchestrator"],
        "skills": {"count": len(skills), "items": skills},
        "mcp": {
            "protocol_version": mcp_info["protocol_version"],
            "endpoint": mcp_info["transports"]["streamable_http"],
            "stdio": mcp_info["transports"]["stdio"],
            "tools_count": mcp_info["capabilities"]["tools"]["count"],
            "resources_count": mcp_info["capabilities"]["resources"]["count"],
            "prompts_count": mcp_info["capabilities"]["prompts"]["count"],
        },
        "rag": {
            "name": "Ask GIKI",
            "embedding_model": "gemini-embedding-001",
            "vector_store": "PostgreSQL pgvector + full-text hybrid search",
        },
    }
