"""The model client bridge (issue #27): pairing, the MCP endpoint and the page relay."""

from __future__ import annotations

import hashlib
import http.client
import importlib.util
import json
import os
import stat
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _server_module():
    spec = importlib.util.spec_from_file_location("gui_server_mcp", ROOT / "scripts/gui-server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def server():
    module = _server_module()
    srv = module.create_server(0, {})
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()
    thread.join()


def post(srv, path, body, headers=None, raw=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=30)
    data = raw if raw is not None else json.dumps(body).encode()
    h = {"Content-Type": "application/json", "Host": f"127.0.0.1:{srv.server_port}", **(headers or {})}
    conn.request("POST", path, data, h)
    res = conn.getresponse()
    text = res.read().decode()
    conn.close()
    return res.status, (json.loads(text) if text else None)


def page_post(srv, path, body):
    return post(srv, path, body, {"X-Semantic-Loom": "1", "Origin": f"http://127.0.0.1:{srv.server_port}"})


def register(srv, page="page-1"):
    status, reg = page_post(srv, "/api/bridge/register", {"page": page})
    assert status == 200
    return reg


def connect_mcp(srv, page):
    status, created = page_post(srv, "/api/bridge/client-token", page)
    assert status == 200 and created["mcpStatus"] == "off"
    status, connected = page_post(srv, "/api/bridge/mcp", {**page, "on": True})
    assert status == 200 and connected["mcpStatus"] == "here"
    assert "clientToken" not in connected
    return created["clientToken"]


def fake_page(srv, page, token, answer, stop):
    """Answer calls as a page would, until stopped."""
    while not stop.is_set():
        status, got = page_post(srv, "/api/bridge/next", {"page": page, "pageToken": token, "wait": 0.5})
        if status != 200:
            return
        for call in got["calls"]:
            page_post(srv, "/api/bridge/result", {"page": page, "pageToken": token, "id": call["id"], **answer(call)})


def mcp(srv, token, message):
    return post(srv, "/mcp", message, {"Authorization": f"Bearer {token}"})


def test_mcp_session_relays_tool_calls_to_the_page(server):
    reg = register(server)
    assert reg["mcpUrl"] == f"http://127.0.0.1:{server.server_port}/mcp"
    token = connect_mcp(server, {"page": "page-1", "pageToken": reg["pageToken"]})
    stop = threading.Event()
    seen = []

    def answer(call):
        seen.append(call)
        if call["tool"] == "read":
            return {"error": "No class ex:Nope in this project."}
        return {"result": {"tabs": [{"project": "p1"}], "echo": call["args"]}}

    thread = threading.Thread(target=fake_page, args=(server, "page-1", reg["pageToken"], answer, stop), daemon=True)
    thread.start()
    try:
        status, init = mcp(server, token, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                                         "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "test-client"}}})
        assert status == 200 and init["result"]["serverInfo"]["name"] == "loom"
        assert init["result"]["protocolVersion"] == "2025-06-18"
        assert "session" in init["result"]["instructions"]
        status, none = mcp(server, token, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert status == 202 and none is None
        _, listed = mcp(server, token, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in listed["result"]["tools"]]
        assert names == ["session", "select", "search", "read", "neighbors", "rules", "problems",
                         "validate", "run_reasoning", "reasoning_status", "propose", "proposal", "discard",
                         "list_graphs", "read_graph", "select_graphs",
                         "create_graph", "rename_graph", "delete_graph", "save_project", "export_project"]
        save, export = [t["inputSchema"] for t in listed["result"]["tools"][-2:]]
        assert save["properties"] == {} and not save["additionalProperties"]
        assert export["required"] == ["format"] and not export["additionalProperties"]
        assert set(export["properties"]["format"]["enum"]) == {
            "json", "ontology", "shapes", "abox", "combined", "trig", "bundle", "backup", "turtle"}
        _, called = mcp(server, token, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                                      "params": {"name": "session", "arguments": {}}})
        assert called["result"]["isError"] is False
        assert called["result"]["structuredContent"]["tabs"] == [{"project": "p1"}]
        _, failed = mcp(server, token, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                                      "params": {"name": "read", "arguments": {"items": [{"sheet": "classes", "id": "ex:Nope"}]}}})
        assert failed["result"]["isError"] is True and "ex:Nope" in failed["result"]["content"][0]["text"]
        _, unknown = mcp(server, token, {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "rm_rf"}})
        assert unknown["error"]["code"] == -32602
        # The page sees who is paired.
        _, polled = page_post(server, "/api/bridge/next", {"page": "page-1", "pageToken": reg["pageToken"], "wait": 0})
        assert polled["client"]["name"] == "test-client"
    finally:
        stop.set()
        thread.join()
    assert [c["tool"] for c in seen] == ["session", "read"]


def test_mcp_needs_the_paired_token_and_a_local_host(server):
    reg = register(server)
    token = connect_mcp(server, {"page": "page-1", "pageToken": reg["pageToken"]})
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert mcp(server, "wrong", ping)[0] == 401
    assert post(server, "/mcp", ping)[0] == 401
    assert mcp(server, token, ping) == (200, {"jsonrpc": "2.0", "id": 1, "result": {}})
    # DNS rebinding: another Host, or a page of another origin.
    assert post(server, "/mcp", ping, {"Authorization": f"Bearer {token}", "Host": "evil.example:80"})[0] == 403
    assert post(server, "/mcp", ping, {"Authorization": f"Bearer {token}", "Origin": "https://evil.example"})[0] == 403
    assert post(server, "/api/bridge/register", {"page": "x"}, {"X-Semantic-Loom": "1", "Origin": "https://evil.example"})[0] == 403
    assert post(server, "/api/bridge/register", {"page": "x"})[0] == 403  # no X-Semantic-Loom header


def test_client_token_store_and_route(server, tmp_path):
    path = tmp_path / "loom-config" / "mcp-client.json"
    reg = register(server)
    assert reg["mcpStatus"] == "missing" and "clientToken" not in reg
    assert not path.exists()
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    page = {"page": "page-1", "pageToken": reg["pageToken"]}
    assert page_post(server, "/api/bridge/client-token", {**page, "pageToken": "wrong"})[0] == 403
    token = connect_mcp(server, page)
    assert json.loads(path.read_text()) == {"sha256": hashlib.sha256(token.encode()).hexdigest()}
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    again = register(server)  # the page was reloaded
    assert again["mcpStatus"] == "here" and "clientToken" not in again
    assert mcp(server, token, ping)[0] == 200
    assert page_post(server, "/api/bridge/next", {**page, "wait": 0})[0] == 403
    page["pageToken"] = again["pageToken"]
    status, kept = page_post(server, "/api/bridge/client-token", page)
    assert status == 200 and "clientToken" not in kept

    status, rotated = page_post(server, "/api/bridge/client-token", {**page, "replace": True})
    assert status == 200 and mcp(server, token, ping)[0] == 401
    new_token = rotated["clientToken"]
    assert mcp(server, new_token, ping)[0] == 200
    saved = path.read_bytes()
    assert json.loads(saved) == {"sha256": hashlib.sha256(new_token.encode()).hexdigest()}
    status, off = page_post(server, "/api/bridge/mcp", {**page, "on": False})
    assert status == 200 and off["mcpStatus"] == "off"
    assert mcp(server, new_token, ping)[0] == 401
    assert path.read_bytes() == saved

    # A new server can use the same token once the page connects again.
    bridge = server.bridge
    server.bridge = type(bridge)(bridge.tools, type(bridge.client_store)(path))
    restarted = register(server)
    page["pageToken"] = restarted["pageToken"]
    assert restarted["mcpStatus"] == "off"
    assert page_post(server, "/api/bridge/mcp", {**page, "on": True})[0] == 200
    assert mcp(server, new_token, ping)[0] == 200
    path.unlink()
    assert mcp(server, new_token, ping)[0] == 401


def test_a_page_that_stops_polling_fails_the_call(server, monkeypatch):
    monkeypatch.setitem(server.bridge.call.__globals__, "PAGE_TIMEOUT", 0.0)
    reg = register(server)
    token = connect_mcp(server, {"page": "page-1", "pageToken": reg["pageToken"]})
    _, called = mcp(server, token, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                  "params": {"name": "session", "arguments": {}}})
    assert called["result"]["isError"] is True
    assert "not responding" in called["result"]["content"][0]["text"]
