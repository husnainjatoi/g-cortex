"""Standards-compliant Model Context Protocol (MCP) JSON-RPC 2.0 server for G-Cortex.

Implements the MCP specification (`2025-03-26` with backward compatibility for `2024-11-05`):
- Lifecycle: `initialize`, `notifications/initialized`, `ping`
- Tools: `tools/list`, `tools/call` (dynamically built from the real Course, Mess, Requisition
  and Skills tool registries; every call runs inside the authenticated Actor context)
- Resources: `resources/list`, `resources/read` (`gcortex://` live campus resources)
- Prompts: `prompts/list`, `prompts/get` (reusable multi-step GIKI workflow prompts)
"""
from __future__ import annotations

import inspect
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Callable, Optional, get_args, get_origin, get_type_hints

from app import config
from app.agents import runtime, skills_registry
from app.agents.tools.course_tools import COURSE_TOOLS
from app.agents.tools.mess_tools import MESS_TOOLS
from app.agents.tools.req_tools import REQ_TOOLS
from app.services import courses, mess, requisitions, sports
from app.services.actor import Actor
from app.services.errors import ServiceError

logger = logging.getLogger("g_cortex.mcp")

PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_VERSIONS = ("2025-03-26", "2024-11-05")
SERVER_INFO = {
    "name": "g-cortex-mcp",
    "title": "G-Cortex Campus Operating System MCP Server",
    "version": "2.0.0",
}

# Standard JSON-RPC 2.0 error codes
ERR_PARSE = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603


@dataclass(frozen=True)
class MCPToolSpec:
    name: str
    domain: str
    description: str
    input_schema: dict[str, Any]
    fn: Callable[..., Any]

    def to_mcp(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": {"domain": self.domain},
        }


def _extract_param_docs(doc: str) -> dict[str, str]:
    """Parse Google-style `Args:` blocks from a tool docstring."""
    out: dict[str, str] = {}
    if not doc:
        return out
    in_args = False
    current: Optional[str] = None
    for raw_line in doc.splitlines():
        line = raw_line.strip()
        if line == "Args:":
            in_args = True
            continue
        if in_args:
            if not line or re.match(r"^(Returns|Raises|Note|Example)s?:", line):
                in_args = False
                current = None
                continue
            m = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*)\s*:\s*(.*)$", line)
            if m:
                current = m.group(1)
                out[current] = m.group(2).strip()
            elif current:
                out[current] = (out[current] + " " + line).strip()
    return out


def _py_type_to_schema(annotation: Any) -> dict[str, Any]:
    if annotation is inspect._empty or annotation is Any:
        return {"type": "string"}
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is list:
        item_t = _py_type_to_schema(args[0]) if args else {"type": "string"}
        return {"type": "array", "items": item_t}
    if origin is dict:
        return {"type": "object"}
    if origin is not None and type(None) in args:
        non_none = [a for a in args if a is not type(None)]
        return _py_type_to_schema(non_none[0]) if non_none else {"type": "string"}
    if annotation is bool:
        return {"type": "boolean"}
    if annotation is int:
        return {"type": "integer"}
    if annotation is float:
        return {"type": "number"}
    if annotation is str:
        return {"type": "string"}
    return {"type": "string"}


def _build_tool_spec(fn: Callable[..., Any], domain: str) -> MCPToolSpec:
    doc = inspect.getdoc(fn) or ""
    summary = doc.split("\n\n", 1)[0].replace("\n", " ").strip() or f"Execute {fn.__name__}"
    param_docs = _extract_param_docs(doc)
    sig = inspect.signature(fn)
    try:
        hints = get_type_hints(fn)
    except Exception:
        hints = {}
    properties: dict[str, Any] = {}
    required: list[str] = []
    for pname, param in sig.parameters.items():
        schema = _py_type_to_schema(hints.get(pname, param.annotation))
        if pname in param_docs:
            schema["description"] = param_docs[pname]
        if param.default is inspect._empty:
            required.append(pname)
        else:
            schema["default"] = param.default
        properties[pname] = schema
    input_schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        input_schema["required"] = required
    return MCPToolSpec(name=fn.__name__, domain=domain, description=summary, input_schema=input_schema, fn=fn)


@runtime.tool
def list_agent_skills(domain: str = "") -> dict:
    """List G-Cortex Agent Skills (SKILL.md workflows) available to the specialized subagents.

    Args:
        domain: Optional domain filter: courses, mess, or requisitions.
    """
    rows = skills_registry.list_skills(domain=domain or None, include_instructions=False)
    return {"ok": True, "count": len(rows), "skills": rows}


@runtime.tool
def read_agent_skill(skill_name: str) -> dict:
    """Read the full SKILL.md instructions and reference files for a registered G-Cortex Agent Skill.

    Args:
        skill_name: Kebab-case skill name, e.g. 'course-registration-planner'.
    """
    sk = skills_registry.get_skill(skill_name)
    if not sk:
        return {"ok": False, "error": f"Unknown skill '{skill_name}'."}
    return {"ok": True, "skill": sk}


RESOURCES_META: list[dict[str, Any]] = [
    {
        "uri": "gcortex://catalogue/courses",
        "name": "GIKI Course Catalogue",
        "description": "Live scheduled courses for the active term with credits, timetable slots, prerequisites, and seats.",
        "mimeType": "application/json",
    },
    {
        "uri": "gcortex://mess/menu",
        "name": "Daily Mess Menu & Macros",
        "description": "Today's breakfast, lunch, and dinner menu with calories, protein/carbs/fat macros, and allergen shield.",
        "mimeType": "application/json",
    },
    {
        "uri": "gcortex://facilities/venues",
        "name": "Bookable Campus Venues",
        "description": "GIKI auditoriums, seminar halls, labs, and conference rooms with capacities, hours, and AV facilities.",
        "mimeType": "application/json",
    },
    {
        "uri": "gcortex://facilities/sports",
        "name": "Sports Facilities",
        "description": "Bookable campus sports courts and facilities with IDs and fair-use parameters.",
        "mimeType": "application/json",
    },
    {
        "uri": "gcortex://skills/catalog",
        "name": "Agent Skills Catalog",
        "description": "Registered Agent Skills (SKILL.md packages) attached to G-Cortex subagents via Google ADK SkillToolset.",
        "mimeType": "application/json",
    },
    {
        "uri": "gcortex://system/architecture",
        "name": "G-Cortex Architecture Manifest",
        "description": "Live overview of subagents, tools, Agent Skills, MCP server capabilities, RAG pipeline, and AI models.",
        "mimeType": "application/json",
    },
]

PROMPTS_META: list[dict[str, Any]] = [
    {
        "name": "plan-semester-courses",
        "description": "Build a clash-free semester registration plan checking prerequisites, timetable overlaps, and electives.",
        "arguments": [
            {"name": "interests", "description": "Optional elective interests (e.g. 'machine learning, embedded systems')", "required": False},
        ],
    },
    {
        "name": "audit-monthly-mess-bill",
        "description": "Review the student's shared-cost mess bill estimate, verified meal attendance, and refundable security deposit.",
        "arguments": [
            {"name": "month", "description": "Optional billing month in YYYY-MM format (defaults to current month)", "required": False},
        ],
    },
    {
        "name": "plan-society-event",
        "description": "Recommend suitable GIKI venues for a student society event and prepare a two-tier requisition.",
        "arguments": [
            {"name": "event_description", "description": "Short description of the event", "required": True},
            {"name": "expected_attendees", "description": "Expected number of attendees", "required": True},
        ],
    },
    {
        "name": "verify-giki-policy",
        "description": "Look up an academic or campus regulation strictly from official giki.edu.pk documents via Ask GIKI RAG.",
        "arguments": [
            {"name": "question", "description": "Policy question in natural language", "required": True},
        ],
    },
]


class GCortexMCPServer:
    """In-process MCP JSON-RPC 2.0 server backed by G-Cortex's shared services and RBAC."""

    def __init__(self) -> None:
        self._tools: dict[str, MCPToolSpec] = {}
        self._register_default_tools()

    def _register_default_tools(self) -> None:
        groups = [
            ("courses", COURSE_TOOLS),
            ("mess", MESS_TOOLS),
            ("requisitions", REQ_TOOLS),
            ("skills", [list_agent_skills, read_agent_skill]),
        ]
        for domain, fns in groups:
            for fn in fns:
                if fn.__name__ not in self._tools:
                    self._tools[fn.__name__] = _build_tool_spec(fn, domain)

    def list_tools(self) -> list[dict[str, Any]]:
        return [spec.to_mcp() for spec in self._tools.values()]

    def list_resources(self) -> list[dict[str, Any]]:
        return list(RESOURCES_META)

    def list_prompts(self) -> list[dict[str, Any]]:
        return list(PROMPTS_META)

    def info(self) -> dict[str, Any]:
        by_domain: dict[str, int] = {}
        for spec in self._tools.values():
            by_domain[spec.domain] = by_domain.get(spec.domain, 0) + 1
        return {
            "server": SERVER_INFO,
            "protocol_version": PROTOCOL_VERSION,
            "supported_protocol_versions": list(SUPPORTED_VERSIONS),
            "transports": {
                "streamable_http": "/api/mcp",
                "stdio": "python -m app.mcp --user-id <USER_ID>",
            },
            "capabilities": {
                "tools": {"listChanged": False, "count": len(self._tools), "by_domain": by_domain},
                "resources": {"subscribe": False, "listChanged": False, "count": len(RESOURCES_META)},
                "prompts": {"listChanged": False, "count": len(PROMPTS_META)},
            },
            "resources": [{"uri": r["uri"], "name": r["name"], "description": r["description"]} for r in RESOURCES_META],
            "prompts": [{"name": p["name"], "description": p["description"]} for p in PROMPTS_META],
        }

    def _read_resource(self, uri: str, actor: Actor) -> dict[str, Any]:
        if uri == "gcortex://catalogue/courses":
            rows = courses.list_courses(actor, offered_only=True)
            payload = {"count": len(rows), "courses": rows}
        elif uri == "gcortex://mess/menu":
            payload = mess.menu(actor)
        elif uri == "gcortex://facilities/venues":
            rows = requisitions.list_venues(actor)
            payload = {"count": len(rows), "venues": rows}
        elif uri == "gcortex://facilities/sports":
            rows = sports.facilities(actor)
            payload = {"count": len(rows), "facilities": rows}
        elif uri == "gcortex://skills/catalog":
            rows = skills_registry.list_skills(include_instructions=True)
            payload = {"count": len(rows), "skills": rows}
        elif uri == "gcortex://system/architecture":
            payload = {
                "project": "G-Cortex — Campus Operating System for GIKI",
                "models": {"chat_and_routing": config.ASSISTANT_MODEL, "embeddings": "gemini-embedding-001 (1536-d)"},
                "subagents": ["course_management_subagent", "mess_management_subagent", "requisition_management_subagent"],
                "tool_count": len(self._tools),
                "skills": [s["name"] for s in skills_registry.list_skills()],
                "mcp": {"protocol": PROTOCOL_VERSION, "endpoint": "/api/mcp", "stdio": "python -m app.mcp"},
                "rag": {"name": "Ask GIKI", "vector_store": "PostgreSQL pgvector + full-text hybrid search", "sources": "giki.edu.pk"},
            }
        else:
            raise KeyError(f"Unknown resource URI: {uri}")
        return {
            "contents": [{
                "uri": uri,
                "mimeType": "application/json",
                "text": json.dumps(payload, default=str, indent=2),
            }]
        }

    def _get_prompt(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        args = arguments or {}
        if name == "plan-semester-courses":
            interests = args.get("interests") or "my saved academic interests"
            text = (
                f"Review my academic record, current registrations, and available scheduled courses. "
                f"Recommend clash-free courses aligned with {interests}, check prerequisites and timetable conflicts, "
                f"and ask for my confirmation before staging any registration."
            )
        elif name == "audit-monthly-mess-bill":
            month = args.get("month")
            period = f"for {month}" if month else "for the current month"
            text = (
                f"Check my estimated mess bill {period}, recent verified meal records, outstanding invoices, "
                f"and refundable security deposit. Include the official estimate disclaimer."
            )
        elif name == "plan-society-event":
            desc = args.get("event_description")
            att = args.get("expected_attendees")
            if not desc or att is None:
                raise ValueError("plan-society-event requires 'event_description' and 'expected_attendees'.")
            text = (
                f"Recommend the best GIKI campus venues for '{desc}' with {att} expected attendees, "
                f"check my official society memberships, and outline what is needed to submit a two-tier requisition."
            )
        elif name == "verify-giki-policy":
            q = args.get("question")
            if not q:
                raise ValueError("verify-giki-policy requires 'question'.")
            text = (
                f"Use the Ask GIKI RAG policy tool to answer the following question strictly from official giki.edu.pk documents "
                f"with an inline citation link: {q}"
            )
        else:
            raise KeyError(f"Unknown prompt: {name}")
        return {
            "description": next(p["description"] for p in PROMPTS_META if p["name"] == name),
            "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
        }

    def _call_tool(self, name: str, arguments: dict[str, Any], actor: Actor, session_id: str) -> dict[str, Any]:
        spec = self._tools.get(name)
        if spec is None:
            raise KeyError(f"Unknown tool: {name}")
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be a JSON object.")
        sig = inspect.signature(spec.fn)
        try:
            sig.bind(**arguments)
        except TypeError as exc:
            raise ValueError(f"Invalid arguments for '{name}': {exc}") from exc

        token = runtime.set_context(actor, session_id, channel="mcp")
        try:
            result = spec.fn(**arguments)
        finally:
            runtime.reset_context(token)

        is_error = isinstance(result, dict) and result.get("ok") is False
        return {
            "content": [{"type": "text", "text": json.dumps(result, default=str, indent=2)}],
            "structuredContent": result if isinstance(result, dict) else {"result": result},
            "isError": bool(is_error),
        }

    def handle_jsonrpc(self, payload: Any, actor: Actor, session_id: str = "mcp-http") -> Optional[dict[str, Any]]:
        """Process a single JSON-RPC 2.0 message. Returns None for notifications."""
        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0" or "method" not in payload:
            return _err(payload.get("id") if isinstance(payload, dict) else None, ERR_INVALID_REQUEST, "Invalid JSON-RPC 2.0 request.")

        req_id = payload.get("id")
        is_notification = "id" not in payload
        method = payload.get("method")
        params = payload.get("params") or {}
        if not isinstance(params, dict):
            return None if is_notification else _err(req_id, ERR_INVALID_PARAMS, "'params' must be an object.")

        if method == "notifications/initialized":
            return None

        try:
            if method == "initialize":
                requested = params.get("protocolVersion")
                version = requested if requested in SUPPORTED_VERSIONS else PROTOCOL_VERSION
                result = {
                    "protocolVersion": version,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                        "prompts": {"listChanged": False},
                    },
                    "serverInfo": SERVER_INFO,
                    "instructions": (
                        "G-Cortex MCP Server provides authenticated access to GIKI course planning, Ask GIKI RAG policies, "
                        "mess billing/nutrition, campus venues, sports bookings, lab equipment custody, and Agent Skills."
                    ),
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.list_tools()}
            elif method == "tools/call":
                tname = params.get("name")
                if not isinstance(tname, str) or not tname:
                    return None if is_notification else _err(req_id, ERR_INVALID_PARAMS, "Missing tool 'name'.")
                result = self._call_tool(tname, params.get("arguments") or {}, actor, session_id)
            elif method == "resources/list":
                result = {"resources": self.list_resources()}
            elif method == "resources/read":
                uri = params.get("uri")
                if not isinstance(uri, str) or not uri:
                    return None if is_notification else _err(req_id, ERR_INVALID_PARAMS, "Missing resource 'uri'.")
                result = self._read_resource(uri, actor.as_channel("mcp"))
            elif method == "prompts/list":
                result = {"prompts": self.list_prompts()}
            elif method == "prompts/get":
                pname = params.get("name")
                if not isinstance(pname, str) or not pname:
                    return None if is_notification else _err(req_id, ERR_INVALID_PARAMS, "Missing prompt 'name'.")
                result = self._get_prompt(pname, params.get("arguments") or {})
            else:
                return None if is_notification else _err(req_id, ERR_METHOD_NOT_FOUND, f"Method not found: {method}")
        except KeyError as exc:
            return None if is_notification else _err(req_id, ERR_INVALID_PARAMS, str(exc).strip("'\""))
        except ValueError as exc:
            return None if is_notification else _err(req_id, ERR_INVALID_PARAMS, str(exc))
        except ServiceError as exc:
            return None if is_notification else _err(req_id, ERR_INTERNAL, exc.message, {"code": exc.code})
        except Exception as exc:
            logger.exception("MCP method %s failed", method)
            return None if is_notification else _err(req_id, ERR_INTERNAL, f"Internal error: {type(exc).__name__}")

        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _err(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


mcp_server = GCortexMCPServer()
