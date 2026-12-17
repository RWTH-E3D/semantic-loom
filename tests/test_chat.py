"""The panel's HTTP contract with a fake provider and a polling page."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_mcp_server import ROOT, connect_mcp, fake_page, mcp, page_post, post, server
from test_models import KEY, entry, models, reply


PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}


def register_chat(server):
    status, registered = page_post(server, "/api/bridge/register", {"page": "panel"})
    assert status == 200 and registered["mcpStatus"] == "missing"
    return {"page": "panel", "pageToken": registered["pageToken"]}


def start(server, page, text="Create a class.", **options):
    status, body = page_post(server, "/api/chat/start", {**page, "text": text, **options})
    assert status == 200, body
    return body


def events(server, page, command, *, after=0, wait=0):
    status, body = page_post(server, "/api/chat/events", {**page, "command": command, "after": after, "wait": wait})
    assert status == 200, body
    return body


def finished_events(server, page, command, after=0):
    transcript = []
    for _ in range(10):
        response = events(server, page, command, after=after, wait=1)
        transcript.extend(response["events"])
        if not response["running"]:
            return transcript
        if transcript:
            after = transcript[-1]["seq"]
    pytest.fail("The command did not finish.")


def mock_provider(monkeypatch, respond, protocol="openai-chat"):
    provider = models.create_provider(entry(protocol, "http://127.0.0.1:1"))
    requests = []
    chosen = []

    def fake_post(payload):
        requests.append(payload)
        return respond(len(requests))

    def select(_store, entry_id=None):
        chosen.append(entry_id)
        return provider

    monkeypatch.setattr(provider, "_post", fake_post)
    monkeypatch.setattr(models.ModelStore, "provider", select)
    return requests, chosen


@pytest.mark.parametrize("protocol", models.PROTOCOLS)
def test_chat_uses_bridge_and_replays_earlier_turns(server, monkeypatch, protocol):
    replies = [
        reply(protocol, calls=[("proposal-1", "propose", {"instruction": "Create a class.", "ops": []})]),
        reply(protocol, text="The proposal is ready."),
        reply(protocol, text="It creates one class."),
    ]
    requests, chosen = mock_provider(monkeypatch, lambda index: replies[index - 1], protocol)
    page = register_chat(server)
    assert mcp(server, "", PING)[0] == 401
    assert mcp(server, "unpaired", PING)[0] == 401
    client_token = connect_mcp(server, page)
    assert mcp(server, client_token, PING)[0] == 200
    assert page_post(server, "/api/bridge/mcp", {**page, "on": False})[0] == 200
    assert mcp(server, client_token, PING)[0] == 401

    seen = []

    def answer(call):
        seen.append(call)
        return {"result": {"phase": "ready", "trace": KEY}}

    stop = threading.Event()
    thread = threading.Thread(target=fake_page, args=(server, page["page"], page["pageToken"], answer, stop),
                              daemon=True)
    thread.start()
    try:
        started = start(server, page, model="test")
        command = started["command"]
        assert started["model"] == {
            "id": "test", "label": "Fake provider", "protocol": protocol,
            "model": "fake-model", "endpoint_host": "127.0.0.1",
        }
        first = finished_events(server, page, command)
        assert [event["type"] for event in first] == ["turn", "assistant", "tool", "tool_result", "assistant", "done"]
        assert first[1]["text"] == ""
        assert first[2]["name"] == "propose"
        assert first[3] == {"seq": 4, "type": "tool_result", "id": "proposal-1", "name": "propose",
                            "ok": True, "summary": "ready"}
        assert first[-1]["text"] == "The proposal is ready."
        assert start(server, page, "What does it create?", command=command) == started
        second = finished_events(server, page, command, after=first[-1]["seq"])
        assert [event["type"] for event in second] == ["turn", "assistant", "done"]
        assert second[-1]["text"] == "It creates one class."
        assert [event["seq"] for event in first + second] == list(range(1, 10))
        assert KEY not in json.dumps(first + second)
    finally:
        stop.set()
        thread.join()

    assert chosen == ["test"]
    assert [call["tool"] for call in seen] == ["propose"]
    assert seen[0]["first"] is True
    messages = requests[2]["messages"]
    if protocol == "openai-chat":
        instructions = messages.pop(0)
        assert instructions["role"] == "system"
        instructions = instructions["content"]
        tool_content = messages[2]["content"]
    else:
        instructions = requests[2]["system"]
        tool_content = messages[2]["content"][0]["content"]
    assert 'until: "checked"' in instructions and "Answer in the user's language." in instructions
    assert messages[0] == {"role": "user", "content": "Create a class."}
    assert json.loads(tool_content) == {"phase": "ready", "trace": "[redacted]"}
    assert messages[-2]["role"] == "assistant"
    assert messages[-1] == {"role": "user", "content": "What does it create?"}
    catalog = json.loads((ROOT / "gui" / "tools.json").read_text(encoding="utf-8"))
    names = [tool.get("function", tool)["name"] for tool in requests[0]["tools"]]
    assert names == [tool["name"] for tool in catalog["tools"]]


def wait_for_calls(server, page):
    status, body = page_post(server, "/api/bridge/next", {**page, "wait": 2})
    assert status == 200 and body["calls"]
    return body["calls"]


def test_disabling_mcp_leaves_waiting_calls_in_place(server, monkeypatch):
    mock_provider(monkeypatch, lambda index: reply("openai-chat", calls=[("a", "session", {})])
                  if index == 1 else reply("openai-chat", text="Done."))
    page = register_chat(server)
    client_token = connect_mcp(server, page)
    command = start(server, page)["command"]
    [chat_call] = wait_for_calls(server, page)
    request = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "rules"}}
    with ThreadPoolExecutor() as pool:
        waiting = pool.submit(mcp, server, client_token, request)
        [mcp_call] = wait_for_calls(server, page)
        assert page_post(server, "/api/bridge/mcp", {**page, "on": False})[0] == 200
        assert mcp(server, client_token, PING)[0] == 401
        for call in (chat_call, mcp_call):
            assert page_post(server, "/api/bridge/result", {**page, "id": call["id"], "result": {}})[0] == 200
        status, response = waiting.result(2)
    assert status == 200 and response["result"]["isError"] is False
    assert finished_events(server, page, command)[-1]["type"] == "done"
    status, enabled_again = page_post(server, "/api/bridge/mcp", {**page, "on": True})
    assert status == 200 and "clientToken" not in enabled_again
    assert mcp(server, client_token, PING)[0] == 200


@pytest.mark.parametrize("replace", [False, True])
def test_cancel_or_replace_stops_further_tool_calls(server, monkeypatch, replace):
    first = reply("openai-chat", calls=[("a", "session", {}), ("b", "rules", {})])
    following = reply("openai-chat", calls=[("c", "session", {"tag": "new"})])
    requests, _ = mock_provider(monkeypatch, lambda index: [first, following][index - 1])
    page = register_chat(server)
    old = start(server, page)["command"]
    [call] = wait_for_calls(server, page)
    assert call["tool"] == "session"
    assert page_post(server, "/api/chat/start", {**page, "command": old, "text": "Next."})[0] == 409

    if replace:
        new = start(server, page, "New instruction.")["command"]
        assert new != old
        assert page_post(server, "/api/chat/events", {**page, "command": old})[0] == 404
        [new_call] = wait_for_calls(server, page)
        assert new_call["args"] == {"tag": "new"}
        assert requests[1]["messages"][1:] == [{"role": "user", "content": "New instruction."}]
        assert page_post(server, "/api/chat/cancel", {**page, "command": new}) == (200, {"ok": True})
    else:
        assert page_post(server, "/api/chat/cancel", {**page, "command": old}) == (200, {"ok": True})
        final = finished_events(server, page, old)[-1]
        assert final["type"] == "error" and final["code"] == "cancelled"

    assert page_post(server, "/api/bridge/result", {**page, "id": call["id"], "result": {}})[0] == 200
    _, poll = page_post(server, "/api/bridge/next", {**page, "wait": 0.1})
    assert poll["calls"] == []
    assert len(requests) == (2 if replace else 1)


def test_turn_errors_are_safe(server, monkeypatch, capsys):
    def respond(index):
        if index == 1:
            raise models.ModelError("bad_key", f"Provider rejected credentials {KEY}.", 502)
        return reply("openai-chat", text=f"No tool used. {KEY}")

    mock_provider(monkeypatch, respond)
    page = register_chat(server)
    all_events = []
    # A provider error, then a plain answer: a question needs no tool in the panel.
    for last in ({"type": "error", "code": "bad_key"}, {"type": "done", "text": "No tool used. [redacted]"}):
        command = start(server, page, f"Secret in the user text {KEY}")["command"]
        transcript = finished_events(server, page, command)
        assert {k: transcript[-1].get(k) for k in last} == last
        assert transcript[0]["text"] == "Secret in the user text [redacted]"
        all_events.extend(transcript)
    output = capsys.readouterr()
    assert KEY not in json.dumps(all_events) + output.out + output.err
    assert json.dumps(KEY)[1:-1] not in json.dumps(all_events)


def test_leave_wakes_event_poll_and_waiting_tool(server, monkeypatch):
    requests, _ = mock_provider(monkeypatch, lambda _: reply("openai-chat", calls=[("a", "session", {})]))
    page = register_chat(server)
    command = start(server, page)["command"]
    wait_for_calls(server, page)
    after = events(server, page, command)["events"][-1]["seq"]
    entered = threading.Event()
    lookup = server.chat._lookup

    def notify_lookup(*args):
        found = lookup(*args)
        entered.set()
        return found

    monkeypatch.setattr(server.chat, "_lookup", notify_lookup)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(events, server, page, command, after=after, wait=3)
        assert entered.wait(1)
        assert page_post(server, "/api/bridge/leave", page) == (200, {"ok": True})
        result = pending.result(1)
    assert result["running"] is False
    assert result["events"] == [{"seq": after + 1, "type": "error", "code": "bridge_error",
                                  "message": "The Semantic Loom page is no longer connected."}]
    assert len(requests) == 1
    assert page_post(server, "/api/chat/events", {**page, "command": command})[0] == 403


def test_page_timeout_stops_a_waiting_tool(server, monkeypatch):
    mock_provider(monkeypatch, lambda _: reply("openai-chat", calls=[("a", "session", {})]))
    page = register_chat(server)
    command = start(server, page)["command"]
    wait_for_calls(server, page)
    monkeypatch.setitem(server.bridge.call.__globals__, "PAGE_TIMEOUT", 0.0)
    final = finished_events(server, page, command)[-1]
    assert final["type"] == "error" and final["code"] == "bridge_error"
    assert "not responding" in final["message"]


@pytest.mark.parametrize("endpoint", ["start", "events", "cancel"])
def test_chat_requires_local_origin_host_header_and_page_token(server, endpoint):
    page = register_chat(server)
    path = f"/api/chat/{endpoint}"
    for headers in ({"Origin": "https://foreign.example", "X-Semantic-Loom": "1"},
                    {"Host": "foreign.example", "X-Semantic-Loom": "1"}, {}):
        assert post(server, path, page, headers)[0] == 403
    assert page_post(server, path, {**page, "pageToken": "foreign"})[0] == 403


def test_first_proposal_resets_on_follow_up(server, monkeypatch):
    def respond(index):
        if index in (3, 5):
            return reply("openai-chat", text="Done.")
        args = {"instruction": "Create a class.", "ops": [], "replace": index == 2}
        return reply("openai-chat", calls=[(str(index), "propose", args)])

    mock_provider(monkeypatch, respond)
    page = register_chat(server)
    command = start(server, page)["command"]
    for first, phase in [(True, "blocked"), (False, "ready"), (True, "ready")]:
        [call] = wait_for_calls(server, page)
        assert call["first"] is first
        assert call["args"]["replace"] is (not first)
        result = {**page, "id": call["id"], "result": {"phase": phase}}
        assert page_post(server, "/api/bridge/result", result)[0] == 200
        if not first:
            finished_events(server, page, command)
            start(server, page, "Add another class.", command=command)
    assert finished_events(server, page, command)[-1]["type"] == "done"
