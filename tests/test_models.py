"""Model protocol, chat loop, and local credential API tests."""

import importlib.util
import json
import os
import stat
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest


_spec = importlib.util.spec_from_file_location(
    "gui_server_models_tests", Path(__file__).resolve().parents[1] / "scripts/gui-server.py",
)
gui = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gui)
models = gui.model_api

# The quote exercises escaped arguments in OpenAI-compatible responses.
KEY = 'fake-model-key-"wxyz'
ENV_KEY = "fake-environment-credential-1234"
TOOL = {"name": "propose", "description": "Preview an ontology edit.",
        "input_schema": {"type": "object", "properties": {"revision": {"type": "integer"}}}}


@contextmanager
def serving(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def fake_provider(*replies):
    requests = []

    class FakeProvider(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers, payload))
            if len(requests) > len(replies):
                self.send_error(500)
                return
            reply = replies[len(requests) - 1]
            status, body, delay = reply if isinstance(reply, tuple) else (200, reply, 0)
            if delay:
                time.sleep(delay)
            data = json.dumps(body).encode()
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, fmt, *args):
            pass

    with serving(ThreadingHTTPServer(("127.0.0.1", 0), FakeProvider)) as url:
        yield url, requests


@pytest.fixture(params=models.PROTOCOLS)
def protocol(request):
    return request.param


def entry(protocol, base_url, **overrides):
    return {"id": "test", "label": "Fake provider", "protocol": protocol,
            "base_url": base_url, "model": "fake-model", "api_key": KEY, **overrides}


def reply(protocol, *, text=None, calls=()):
    if protocol == "openai-chat":
        message = {}
        if text is not None:
            message["content"] = text
        if calls:
            message["tool_calls"] = [
                {"id": call_id, "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}}
                for call_id, name, args in calls
            ]
        return {"choices": [{"message": message}]}
    content = [{"type": "text", "text": text}] if text is not None else []
    content.extend({"type": "tool_use", "id": call_id, "name": name, "input": args}
                   for call_id, name, args in calls)
    return {"content": content}


def tool_call(protocol, args, *, call_id="call-1", name=TOOL["name"], text=None):
    return reply(protocol, text=text, calls=[(call_id, name, args)])


def assert_no_secrets(value):
    for key in (KEY, ENV_KEY):
        assert key not in value
        assert json.dumps(key)[1:-1] not in value


def test_two_step_tool_conversation(protocol, capsys):
    first = tool_call(protocol, {"revision": 20, "note": KEY})
    last = reply(protocol, text=f"Preview ready. {KEY}")
    executed = []

    def execute(name, args):
        executed.append((name, args.copy()))
        args["debug"] = KEY
        return {"state": "checking", "debug": KEY}

    with fake_provider(first, last) as (url, requests):
        base = f"{url}/v1beta/openai/" if protocol == "openai-chat" else f"{url}/v1/"
        provider = models.create_provider(entry(protocol, base))
        transcript, final_text = models.run("Preview the change.", {"revision": 20, "debug": KEY},
                                            [TOOL], execute, provider)

    assert executed == [("propose", {"revision": 20, "note": "[redacted]"})]
    assert final_text == "Preview ready. [redacted]"
    assert [turn["role"] for turn in transcript] == ["user", "assistant", "tool", "assistant"]
    assert transcript[1]["tool_calls"][0]["arguments"] == {"revision": 20, "note": "[redacted]"}
    assert transcript[2]["result"] == {"state": "checking", "debug": "[redacted]"}
    assert len(requests) == 2
    for _, _, payload in requests:
        assert_no_secrets(json.dumps(payload))
    path, headers, first_request = requests[0]
    second_request = requests[1][2]["messages"]
    if protocol == "openai-chat":
        assert path == "/v1beta/openai/chat/completions"
        assert headers["Authorization"] == f"Bearer {KEY}"
        assert first_request["tools"] == [{"type": "function", "function": {
            "name": TOOL["name"], "description": TOOL["description"], "parameters": TOOL["input_schema"],
        }}]
        assert second_request[1]["tool_calls"][0]["id"] == "call-1"
        assert second_request[2]["role"] == "tool"
        assert second_request[2]["tool_call_id"] == "call-1"
    else:
        assert path == "/v1/messages"
        assert headers["x-api-key"] == KEY
        assert headers["anthropic-version"] == "2023-06-01"
        assert first_request["tools"] == [TOOL]
        assert second_request[1]["content"][0]["type"] == "tool_use"
        assert second_request[2]["role"] == "user"
        assert second_request[2]["content"][0]["tool_use_id"] == "call-1"
    assert_no_secrets(json.dumps(transcript) + final_text)
    output = capsys.readouterr()
    assert_no_secrets(output.out + output.err)


def test_tool_error_feedback_and_correction(protocol):
    wrong = tool_call(protocol, {"revision": 19}, call_id="wrong")
    corrected = tool_call(protocol, {"revision": 20}, call_id="corrected")
    final = reply(protocol, text="Revision 20 previewed.")

    def execute(name, args):
        if args["revision"] == 19:
            raise ValueError(f"Stale revision. Retry with revision 20. {KEY}")
        return {"state": "awaiting the user"}

    with fake_provider(wrong, corrected, final) as (url, requests):
        result = models.run("Preview.", None, [TOOL], execute, models.create_provider(entry(protocol, url)))

    assert result.final_text == "Revision 20 previewed."
    assert result.transcript[2]["is_error"]
    assert not result.transcript[4]["is_error"]
    tool_message = requests[1][2]["messages"][2]
    if protocol == "anthropic-messages":
        tool_message = tool_message["content"][0]
        assert tool_message["is_error"]
        assert tool_message["tool_use_id"] == "wrong"
    else:
        assert tool_message["tool_call_id"] == "wrong"
    assert json.loads(tool_message["content"]) == {"error": "Stale revision. Retry with revision 20. [redacted]"}
    assert_no_secrets(json.dumps(result.transcript))


@pytest.mark.parametrize(("status", "code"), [
    (401, "bad_key"), (429, "rate_limit"), (500, "provider_unavailable"), (404, "provider_http"),
])
def test_provider_http_errors_are_typed_and_safe(protocol, status, code, capsys):
    with fake_provider((status, {"error": KEY}, 0)) as (url, _):
        provider = models.create_provider(entry(protocol, url))
        with pytest.raises(models.ModelError) as error:
            models.test_connection(provider)
    assert error.value.code == code
    assert str(status) in str(error.value)
    assert_no_secrets(str(error.value))
    output = capsys.readouterr()
    assert_no_secrets(output.out + output.err)


def test_provider_error_message_is_shown_without_the_key(protocol):
    body = {"error": {"message": f"Model 'nope' does not exist\n (key {KEY})", "type": "invalid_request_error"}}
    with fake_provider((400, body, 0)) as (url, _):
        provider = models.create_provider(entry(protocol, url))
        with pytest.raises(models.ModelError) as error:
            models.test_connection(provider)
    assert error.value.code == "provider_http"
    assert "The provider said: Model 'nope' does not exist (key" in str(error.value)
    assert_no_secrets(str(error.value))


def test_reasoning_effort_is_sent_and_cleared(tmp_path, monkeypatch):
    monkeypatch.setenv("LOOM_CONFIG_DIR", str(tmp_path))
    store = models.ModelStore()
    base = {"id": "a", "label": "A", "protocol": "openai-chat", "base_url": "http://127.0.0.1:9/v1", "model": "m", "api_key": KEY}
    listed = store.update({"entry": {**base, "reasoning_effort": "none"}, "active": "a"})
    assert listed["entries"][0]["reasoning_effort"] == "none"
    with pytest.raises(models.ModelError):
        store.update({"entry": {"id": "a", "reasoning_effort": "max"}})
    payload = store.provider("a")._payload("x", [], [])
    assert payload["reasoning_effort"] == "none"
    listed = store.update({"entry": {"id": "a", "reasoning_effort": None}})
    assert "reasoning_effort" not in listed["entries"][0]
    assert "reasoning_effort" not in store.provider("a")._payload("x", [], [])


def test_provider_timeout(protocol):
    with fake_provider((200, reply(protocol, text="Too late."), 0.2)) as (url, _):
        provider = models.create_provider(entry(protocol, url), timeout=0.02)
        with pytest.raises(models.ModelError) as error:
            models.test_connection(provider)
    assert error.value.code == "timeout"


def test_malformed_tool_arguments(protocol):
    with fake_provider(tool_call(protocol, f"invalid JSON {KEY}")) as (url, _):
        provider = models.create_provider(entry(protocol, url))
        with pytest.raises(models.ModelError) as error:
            models.run("Preview.", None, [TOOL], lambda *_: pytest.fail("executed invalid arguments"), provider)
    assert error.value.code == "invalid_tool_arguments"
    assert_no_secrets(str(error.value))


def test_model_answers_without_calling_a_tool(protocol):
    with fake_provider(reply(protocol, text=KEY)) as (url, _):
        provider = models.create_provider(entry(protocol, url))
        with pytest.raises(models.ModelError) as error:
            models.run("Preview.", None, [TOOL], lambda *_: pytest.fail("unexpected call"), provider)
    assert error.value.code == "no_tool_call"
    assert_no_secrets(str(error.value))


def test_connection_test_accepts_stray_arguments(protocol):
    # gpt-oss sometimes calls with {"": {}}; a different tool still fails.
    with fake_provider(tool_call(protocol, {"": {}}, name="connection_check"), tool_call(protocol, {}, name="other")) as (url, _):
        provider = models.create_provider(entry(protocol, url))
        models.test_connection(provider)
        with pytest.raises(models.ModelError) as error:
            models.test_connection(provider)
    assert error.value.code == "unexpected_tool_call"


def test_step_limit(protocol):
    turn = tool_call(protocol, {})
    with fake_provider(turn, turn) as (url, requests):
        provider = models.create_provider(entry(protocol, url))
        with pytest.raises(models.ModelError) as error:
            models.run("Preview.", None, [TOOL], lambda *_: {}, provider, max_steps=2)
    assert error.value.code == "step_limit"
    assert "within 2 replies (propose ×2)" in str(error.value)
    assert len(requests) == 2


def test_cancellation_between_tool_calls(protocol):
    turn = reply(protocol, calls=[("first", TOOL["name"], {}), ("second", TOOL["name"], {})])
    cancelled = threading.Event()
    executions = []

    def execute(name, args):
        executions.append(name)
        cancelled.set()
        return {}

    with fake_provider(turn) as (url, requests):
        provider = models.create_provider(entry(protocol, url))
        with pytest.raises(models.ModelError) as error:
            models.run("Preview.", None, [TOOL], execute, provider, cancelled=cancelled.is_set)
    assert error.value.code == "cancelled"
    assert executions == [TOOL["name"]]
    assert len(requests) == 1


def test_openai_replays_optional_provider_metadata():
    initial = tool_call("openai-chat", {})
    message = initial["choices"][0]["message"]
    message["reasoning_content"] = "Review the tool result next."
    message["tool_calls"][0]["extra_content"] = {"google": {"thought_signature": "opaque"}}
    del message["tool_calls"][0]["id"]
    with fake_provider(initial, reply("openai-chat", text="Done.")) as (url, requests):
        provider = models.create_provider(entry("openai-chat", url, api_key=""))
        result = models.run("Preview.", None, [TOOL], lambda *_: {}, provider)
    assert "Authorization" not in requests[0][1]
    first_turn, tool_result = requests[1][2]["messages"][1:]
    assert first_turn["reasoning_content"] == message["reasoning_content"]
    assert first_turn["tool_calls"][0]["extra_content"] == message["tool_calls"][0]["extra_content"]
    assert tool_result["tool_call_id"] == first_turn["tool_calls"][0]["id"]
    assert "reasoning_content" not in json.dumps(result.transcript)


def test_models_endpoints_store_keys_locally_and_check_origin(protocol, tmp_path, monkeypatch, capsys):
    config_dir = tmp_path / "loom"
    monkeypatch.setenv("LOOM_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("LOOM_TEST_KEY", ENV_KEY)
    ok = tool_call(protocol, {}, name="connection_check", text=KEY)
    responses = []

    def api(method, path, body=None, *, status=200, **headers):
        request = Request(gui_url + path, json.dumps(body).encode() if body is not None else None,
                          {"X-Semantic-Loom": "1", **headers}, method=method)
        try:
            response = urlopen(request, timeout=2)
        except HTTPError as error:
            response = error
        with response:
            assert response.status == status
            data = response.read().decode()
        responses.append(data)
        assert_no_secrets(data)
        return json.loads(data)

    with fake_provider(ok, ok, (401, {"error": KEY}, 0)) as (url, requests):
        with serving(gui.create_server(0)) as gui_url:
            assert api("GET", "/api/models", Origin=gui_url) == {"entries": [], "active": None}
            supplied = entry(protocol, url)
            configured = api("PUT", "/api/models", {"entry": supplied, "active": "test"}, Origin=gui_url)
            assert configured["active"] == "test"
            assert configured["entries"][0] == {
                **{name: supplied[name] for name in models.ENTRY_FIELDS},
                "has_key": True, "key_hint": "wxyz",
            }
            assert api("GET", "/api/models") == configured
            assert api("POST", "/api/models/test") == {"ok": True}

            path = config_dir / "models.json"
            assert json.loads(path.read_text())["entries"][0]["api_key"] == KEY
            if os.name == "posix":
                assert stat.S_IMODE(path.stat().st_mode) == 0o600
                assert stat.S_IMODE(config_dir.stat().st_mode) == 0o700
            updated = api("PUT", "/api/models", {"entry": {"id": "test", "label": "Renamed"}})
            assert updated["entries"][0]["key_hint"] == "wxyz"
            env_entry = entry(protocol, url, id="env", api_key=None, api_key_env="LOOM_TEST_KEY")
            api("PUT", "/api/models", {"entry": env_entry})
            assert api("POST", "/api/models/test", {"id": "env"}) == {"ok": True}
            assert ENV_KEY not in path.read_text()
            error = api("POST", "/api/models/test", {}, status=502)
            assert error["code"] == "bad_key"
            assert api("PUT", "/api/models", {"entry": {"id": "test", "api_key": KEY, "base_url": KEY}},
                       status=400)["code"] == "invalid_settings"
            for method, endpoint in (("GET", "/api/models"), ("PUT", "/api/models"), ("POST", "/api/models/test")):
                assert api(method, endpoint, Origin="https://wrong.example", status=403)["code"] == "forbidden"
                assert api(method, endpoint, Host="wrong.example", status=403)["code"] == "forbidden"
            assert api("PUT", "/api/models", {"delete": "test"})["active"] is None
            assert api("POST", "/api/models/test", status=400)["code"] == "no_model"
            assert api("PUT", "/api/models", {"entry": {"id": "env", "api_key": None}})["entries"][0]["has_key"] is False
    auth_header = "Authorization" if protocol == "openai-chat" else "x-api-key"
    expected = [KEY, ENV_KEY, KEY]
    if protocol == "openai-chat":
        expected = [f"Bearer {key}" for key in expected]
    assert [headers[auth_header] for _, headers, _ in requests] == expected
    logged = capsys.readouterr()
    assert "Model API response" in logged.err
    assert_no_secrets("".join(responses) + logged.out + logged.err)


def test_failed_settings_replace_preserves_previous_file(tmp_path, monkeypatch):
    monkeypatch.setenv("LOOM_CONFIG_DIR", str(tmp_path))
    store = models.ModelStore()
    before = store.update({"entry": entry("openai-chat", "http://127.0.0.1:1"), "active": "test"})

    def fail_replace(self, target):
        raise OSError(KEY)

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(models.ModelError) as error:
        store.update({"entry": {"id": "test", "api_key": ENV_KEY}})
    assert error.value.code == "settings_io"
    assert_no_secrets(str(error.value))
    assert store.list() == before
    assert [file.name for file in tmp_path.iterdir()] == ["models.json"]


def test_settings_move_from_the_old_sog_directory(tmp_path, monkeypatch):
    """Settings made before the rename to Semantic Loom carry over."""
    monkeypatch.delenv("LOOM_CONFIG_DIR", raising=False)
    monkeypatch.delenv("SOG_CONFIG_DIR", raising=False)
    monkeypatch.setattr(models.os, "name", "posix")
    monkeypatch.setattr(models.Path, "home", classmethod(lambda cls: tmp_path))
    legacy = tmp_path / ".config" / "sog"
    legacy.mkdir(parents=True)
    (legacy / "models.json").write_text('{"entries": [], "active": null}')
    (legacy / "models.json").chmod(0o600)
    path = models.config_path()
    assert path == tmp_path / ".config" / "semantic-loom" / "models.json"
    assert path.read_text() == '{"entries": [], "active": null}'
    assert path.stat().st_mode & 0o777 == 0o600
    assert (legacy / "models.json").exists()  # the old directory is left as it was
    monkeypatch.setenv("SOG_CONFIG_DIR", str(tmp_path / "old"))
    assert models.config_path() == tmp_path / "old" / "models.json"
    monkeypatch.setenv("LOOM_CONFIG_DIR", str(tmp_path / "new"))
    assert models.config_path() == tmp_path / "new" / "models.json"
