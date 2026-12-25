"""Tests for the G-Cortex Model Context Protocol (MCP) server, HTTP endpoint, and RBAC."""
from fastapi.testclient import TestClient

from main import app
from tests.conftest import PASSWORD


def _login(client: TestClient, email: str = "u2024405@giki.edu.pk"):
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text


def test_mcp_requires_authentication():
    client = TestClient(app)
    r = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert r.status_code == 401
    assert client.get("/api/mcp/info").status_code == 401


def test_mcp_lifecycle_discovery_and_resources():
    client = TestClient(app)
    _login(client)

    # Discovery endpoint
    info = client.get("/api/mcp/info")
    assert info.status_code == 200
    body = info.json()
    assert body["server"]["name"] == "g-cortex-mcp"
    assert body["capabilities"]["tools"]["count"] >= 45
    assert body["capabilities"]["resources"]["count"] == 6
    assert body["capabilities"]["prompts"]["count"] == 4

    # initialize + ping + notification
    init = client.post("/api/mcp", json={
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "clientInfo": {"name": "pytest", "version": "1.0"}},
    })
    assert init.status_code == 200
    assert init.headers.get("MCP-Protocol-Version") == "2025-03-26"
    assert init.json()["result"]["serverInfo"]["name"] == "g-cortex-mcp"

    notif = client.post("/api/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
    assert notif.status_code == 202

    ping = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}})
    assert ping.json() == {"jsonrpc": "2.0", "id": 2, "result": {}}

    # tools/list
    tools = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}).json()["result"]["tools"]
    tool_names = {t["name"] for t in tools}
    assert {"get_available_courses", "ask_giki_policy", "get_menu_and_macros", "recommend_venue", "list_agent_skills", "read_agent_skill"} <= tool_names
    for t in tools:
        assert t["inputSchema"]["type"] == "object"

    # resources/list & resources/read
    resources = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 4, "method": "resources/list", "params": {}}).json()["result"]["resources"]
    uris = {r["uri"] for r in resources}
    assert {"gcortex://catalogue/courses", "gcortex://mess/menu", "gcortex://skills/catalog", "gcortex://system/architecture"} <= uris

    menu_res = client.post("/api/mcp", json={
        "jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "gcortex://mess/menu"},
    }).json()["result"]["contents"][0]
    assert menu_res["mimeType"] == "application/json"
    assert "meals" in menu_res["text"]

    # prompts/list & prompts/get
    prompts = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 6, "method": "prompts/list", "params": {}}).json()["result"]["prompts"]
    assert len(prompts) == 4
    p_res = client.post("/api/mcp", json={
        "jsonrpc": "2.0", "id": 7, "method": "prompts/get",
        "params": {"name": "verify-giki-policy", "arguments": {"question": "What is the probation CGPA?"}},
    }).json()["result"]
    assert "probation CGPA" in p_res["messages"][0]["content"]["text"]


def test_mcp_tool_call_and_orchestrator_status():
    client = TestClient(app)
    _login(client)

    # Call read-only tools via MCP JSON-RPC
    r_skills = client.post("/api/mcp", json={
        "jsonrpc": "2.0", "id": 10, "method": "tools/call",
        "params": {"name": "list_agent_skills", "arguments": {"domain": "courses"}},
    }).json()["result"]
    assert r_skills["isError"] is False
    assert r_skills["structuredContent"]["count"] == 2

    r_courses = client.post("/api/mcp", json={
        "jsonrpc": "2.0", "id": 11, "method": "tools/call",
        "params": {"name": "get_available_courses", "arguments": {}},
    }).json()["result"]
    assert r_courses["isError"] is False
    assert r_courses["structuredContent"]["count"] > 0

    # State-changing tool via MCP still only STAGES for confirmation (never mutates unconfirmed)
    r_stage = client.post("/api/mcp", json={
        "jsonrpc": "2.0", "id": 12, "method": "tools/call",
        "params": {"name": "book_sports_facility", "arguments": {"facility_id": "SPORTS_C1", "date": "2026-12-28", "start_time": "17:00", "duration_hours": 1}},
    }).json()["result"]
    sc = r_stage["structuredContent"]
    assert sc.get("status") == "awaiting_user_confirmation" or sc.get("refused_by_backend") is True
    assert sc.get("executed") is not True

    # Unknown method returns standard JSON-RPC -32601
    bad = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 13, "method": "nope/method", "params": {}}).json()
    assert bad["error"]["code"] == -32601

    # Enriched orchestrator status & /skills endpoint
    st = client.get("/api/orchestrator/status").json()
    assert st["skills"]["count"] == 6
    assert st["mcp"]["endpoint"] == "/api/mcp"
    assert st["rag"]["name"] == "Ask GIKI"

    sk = client.get("/api/orchestrator/skills").json()
    assert sk["count"] == 6
