"""Local model settings and synchronous tool-calling adapters."""

import http.client
import json
import os
import re
import shutil
import tempfile
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import SplitResult, urlsplit


PROTOCOLS = ("openai-chat", "anthropic-messages")
ENTRY_FIELDS = ("id", "label", "protocol", "base_url", "model")
KEY_FIELDS = ("api_key", "api_key_env")
# Optional per-model settings. Some OpenAI-compatible gateways refuse tools together with
# their default reasoning for some models ("none" then works) and refuse "none" for others.
OPTION_FIELDS = ("reasoning_effort",)
REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh")
MAX_RESPONSE = 10 * 1024 * 1024
_settings_lock = threading.Lock()


class ModelError(Exception):
    """A stable error code and a message safe to display in the editor."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _invalid_settings() -> ModelError:
    return ModelError("invalid_settings", "Check the model settings and try again.")


def _storage_error() -> ModelError:
    return ModelError("settings_io", "Could not read or write the local model settings.", 500)


def config_dir() -> Path:
    """The settings directory: $LOOM_CONFIG_DIR, else the per-user default.

    Before the rename to Semantic Loom the settings lived in a ``sog``
    directory ($SOG_CONFIG_DIR). That variable is still read, and the first
    time the new default directory is missing, the old one is copied to it, so
    configured models, keys and the MCP token's hash carry over.
    """
    override = os.environ.get("LOOM_CONFIG_DIR") or os.environ.get("SOG_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    else:
        base = Path.home() / ".config"
    directory, legacy = base / "semantic-loom", base / "sog"
    if not directory.exists() and legacy.is_dir():
        try:
            shutil.copytree(legacy, directory)  # copy2 keeps the 0600 files private
        except OSError:
            return legacy
    return directory


def config_path() -> Path:
    return config_dir() / "models.json"


def _endpoint(base_url: str) -> SplitResult:
    parts = urlsplit(base_url)
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username is not None or parts.password is not None
            or "?" in base_url or "#" in base_url
            or re.search(r"[^\x21-\x7e]", base_url)
            or (parts.port is not None and not 0 < parts.port <= 65535)):
        raise ValueError
    return parts


def _entry_is_valid(entry: dict) -> bool:
    if not isinstance(entry, dict) or set(entry) - set(ENTRY_FIELDS + KEY_FIELDS + OPTION_FIELDS):
        return False
    if "reasoning_effort" in entry and entry["reasoning_effort"] not in REASONING_EFFORTS:
        return False
    if any(not isinstance(entry.get(name), str) or not entry[name].strip() for name in ENTRY_FIELDS):
        return False
    if entry["protocol"] not in PROTOCOLS:
        return False
    if any(name in entry and not isinstance(entry[name], str) for name in KEY_FIELDS):
        return False
    if entry.get("api_key") and not re.fullmatch(r"[!-~]+", entry["api_key"]):
        return False
    if entry.get("api_key_env") and (
        entry.get("api_key") or not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", entry["api_key_env"])
    ):
        return False
    try:
        _endpoint(entry["base_url"])
    except ValueError:
        return False
    return True


def _key(entry: dict) -> str:
    if entry.get("api_key_env"):
        return os.environ.get(entry["api_key_env"], "")
    return entry.get("api_key", "")


def _redact(value, keys: tuple[str, ...], *, names: bool = False):
    if isinstance(value, str):
        for key in keys:
            if key:
                value = value.replace(key, "[redacted]")
        return value
    if isinstance(value, list):
        return [_redact(item, keys, names=names) for item in value]
    if isinstance(value, dict):
        return {(_redact(name, keys) if names else name): _redact(item, keys, names=names)
                for name, item in value.items()}
    return value


class ModelStore:
    """Read settings on demand so the local server sees changes on the next request."""

    def _path(self) -> Path:
        path = config_path().resolve()
        checkout = Path(__file__).resolve().parents[1]
        repo = checkout.parents[1] if checkout.parent.name == ".worktrees" else checkout
        if path.is_relative_to(repo):
            raise ModelError("invalid_settings", "The model settings directory must be outside the repository.")
        return path

    def _load(self, path: Path) -> dict:
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"entries": [], "active": None}
        except (OSError, ValueError, RecursionError):
            pass
        else:
            if isinstance(state, dict) and isinstance(state.get("entries"), list):
                entries = state["entries"]
                if all(_entry_is_valid(entry) for entry in entries):
                    ids = {entry["id"] for entry in entries}
                    active = state.get("active")
                    if len(ids) == len(entries) and (active is None or isinstance(active, str) and active in ids):
                        return {"entries": entries, "active": active}
        raise _storage_error()

    def _save(self, path: Path, state: dict) -> None:
        temporary = None
        try:
            try:
                path.parent.mkdir(mode=0o700, parents=True)
            except FileExistsError:
                if not path.parent.is_dir():
                    raise
            else:
                if os.name == "posix":
                    path.parent.chmod(0o700)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
                temporary = Path(file.name)
                if os.name == "posix":
                    os.fchmod(file.fileno(), 0o600)
                json.dump(state, file)
                file.flush()
                os.fsync(file.fileno())
            temporary.replace(path)
            temporary = None
            return
        except OSError:
            pass
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        raise _storage_error()

    def _public(self, state: dict) -> dict:
        keys = tuple(sorted({_key(entry) for entry in state["entries"]}, key=len, reverse=True))
        entries = []
        for entry in state["entries"]:
            key = _key(entry)
            public = {field: entry[field] for field in ENTRY_FIELDS}
            public.update({field: entry[field] for field in OPTION_FIELDS if field in entry})
            if entry.get("api_key_env"):
                public["api_key_env"] = entry["api_key_env"]
            public = _redact(public, keys)
            hint = key[-4:] if len(key) > 4 else ""
            if any(secret and secret in hint for secret in keys):
                hint = ""
            public.update(has_key=bool(key), key_hint=hint)
            entries.append(public)
        return {"entries": entries, "active": _redact(state["active"], keys)}

    def list(self) -> dict:
        return self._public(self._load(self._path()))

    def update(self, change: dict) -> dict:
        """Accept entry fields, a deletion, and/or an explicit active ID."""
        if (not isinstance(change, dict) or not change or set(change) - {"entry", "delete", "active"}
                or "entry" in change and "delete" in change):
            raise _invalid_settings()
        path = self._path()
        with _settings_lock:
            state = self._load(path)
            entries = {entry["id"]: entry for entry in state["entries"]}
            if "entry" in change:
                patch = change["entry"]
                if not isinstance(patch, dict) or not isinstance(patch.get("id"), str):
                    raise _invalid_settings()
                entry = dict(entries.get(patch["id"], {}))
                if any(name in patch for name in KEY_FIELDS):
                    for name in KEY_FIELDS:
                        entry.pop(name, None)
                    patch = {name: value for name, value in patch.items()
                             if name not in KEY_FIELDS or value not in (None, "")}
                entry.update(patch)
                for name in OPTION_FIELDS:
                    if entry.get(name) in (None, ""):
                        entry.pop(name, None)
                if not _entry_is_valid(entry):
                    raise _invalid_settings()
                entries[entry["id"]] = entry
            if "delete" in change:
                entry_id = change["delete"]
                if not isinstance(entry_id, str) or not entry_id:
                    raise _invalid_settings()
                entries.pop(entry_id, None)
                if state["active"] == entry_id:
                    state["active"] = None
            active = change.get("active", state["active"])
            if active is not None and (not isinstance(active, str) or active not in entries):
                raise _invalid_settings()
            state = {"entries": list(entries.values()), "active": active}
            self._save(path, state)
            return self._public(state)

    def provider(self, entry_id: str | None = None, *, timeout: float = 30) -> "Provider":
        state = self._load(self._path())
        selected = state["active"] if entry_id is None else entry_id
        for entry in state["entries"]:
            if entry["id"] == selected:
                return create_provider(entry, timeout=timeout)
        raise ModelError("no_model", "Select a configured model and try again.")


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class UserTurn:
    text: str


@dataclass(frozen=True)
class AssistantTurn:
    text: str
    calls: tuple[ToolCall, ...]
    # Keep provider metadata needed for replay out of the public transcript.
    wire: dict = field(repr=False)


@dataclass(frozen=True)
class ToolResult:
    id: str
    value: object
    is_error: bool = False


History = list[UserTurn | AssistantTurn | list[ToolResult]]


def _bad_reply() -> ModelError:
    return ModelError("invalid_response", "The model returned an invalid response.", 502)


def _reject_json_constant(_value):
    raise ValueError


def _tool_call(call_id, name, arguments) -> ToolCall:
    if not isinstance(call_id, str) or not call_id or not isinstance(name, str) or not name:
        raise _bad_reply()
    try:
        if isinstance(arguments, str):
            arguments = json.loads(arguments, parse_constant=_reject_json_constant)
        if isinstance(arguments, dict):
            _json_text(arguments)
            return ToolCall(call_id, name, arguments)
    except (ValueError, RecursionError):
        pass
    raise ModelError("invalid_tool_arguments", "The model returned invalid JSON arguments for a tool.", 502)


def _json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _provider_detail(body: bytes) -> str:
    """The provider's own short explanation of an error response, if it gives one."""
    try:
        value = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        text = body.decode("utf-8", "replace")
    else:
        for key in ("error", "detail", "message"):
            if isinstance(value, dict) and key in value:
                value = value[key]
                break
        if isinstance(value, dict):
            value = value.get("message") or value.get("msg") or value.get("type") or ""
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            value = value[0].get("msg") or value[0].get("message") or ""
        text = value if isinstance(value, str) else ""
    text = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", text)).strip()
    return text[:300]


def _http_error(status: int, detail: str = "") -> ModelError:
    said = f" The provider said: {detail}" if detail else ""
    if "reasoning_effort" in detail:
        said += " Change this model's Reasoning effort in Connections."
    if status in (401, 403):
        return ModelError("bad_key", f"The model provider rejected the credentials (HTTP {status}).{said}", 502)
    if status == 429:
        return ModelError("rate_limit", f"The model provider rate limit was reached (HTTP 429).{said}", 429)
    if status >= 500:
        return ModelError("provider_unavailable", f"The model provider is unavailable (HTTP {status}).{said}", 502)
    return ModelError("provider_http", f"The model provider rejected the request (HTTP {status}).{said}", 502)


class Provider:
    """A protocol adapter that accepts normalized turns and returns one complete turn."""

    suffix: str

    def __init__(self, entry: dict, timeout: float):
        self.id = entry["id"]
        self.model = entry["model"]
        self.reasoning_effort = entry.get("reasoning_effort")
        self._url = _endpoint(entry["base_url"])
        self._api_key = _key(entry)
        self._timeout = timeout
        if entry.get("api_key_env") and not self._api_key:
            raise ModelError("missing_key", "Set the configured API key environment variable and try again.")
        if self._api_key and not re.fullmatch(r"[!-~]+", self._api_key):
            raise ModelError("invalid_key", "The configured API key is invalid.")
        self.public_model = self.redact({
            "id": self.id, "label": entry["label"], "protocol": entry["protocol"],
            "model": self.model, "endpoint_host": self._url.hostname,
        })

    def redact(self, value, *, names: bool = False):
        return _redact(value, (self._api_key,), names=names)

    def complete(self, prompt: str, history: History, tools: list[dict], *, instructions: str = "") -> AssistantTurn:
        # Older callers supply the initial prompt separately from the tool turns.
        if not history or not isinstance(history[0], UserTurn):
            history = [UserTurn(prompt), *history]
        payload = self._payload(instructions, history, tools)
        response = self._post(payload)
        try:
            turn = self._turn(response)
        except (KeyError, TypeError, IndexError, AttributeError):
            turn = None
        if turn is None or len({call.id for call in turn.calls}) != len(turn.calls):
            raise _bad_reply()
        return turn

    def _post(self, payload: dict) -> dict:
        path = self._url.path.rstrip("/")
        if self.suffix == "/v1/messages" and path.endswith("/v1"):
            path = path[:-3]
        connection_class = http.client.HTTPSConnection if self._url.scheme == "https" else http.client.HTTPConnection
        connection = connection_class(self._url.hostname, self._url.port, timeout=self._timeout)
        try:
            headers = {"Content-Type": "application/json", **self._auth_headers()}
            # http.client sends only to this URL and does not follow redirects.
            connection.request("POST", path + self.suffix, _json_text(payload).encode("utf-8"), headers)
            with connection.getresponse() as response:
                if not 200 <= response.status < 300:
                    detail = self.redact(_provider_detail(response.read(4096)))
                    raise _http_error(response.status, detail if isinstance(detail, str) else "")
                data = response.read(MAX_RESPONSE + 1)
        except TimeoutError:
            error = ModelError("timeout", "The model provider took too long to respond.", 504)
        except (OSError, http.client.HTTPException, ValueError):
            error = ModelError("connection", "Could not connect to the configured model provider.", 502)
        else:
            if len(data) <= MAX_RESPONSE:
                try:
                    return json.loads(data, parse_constant=_reject_json_constant)
                except (ValueError, RecursionError):
                    pass
            error = _bad_reply()
        finally:
            connection.close()
        raise error


class OpenAIChat(Provider):
    suffix = "/chat/completions"

    def _auth_headers(self) -> dict:
        return {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

    def _payload(self, instructions: str, history: History, tools: list[dict]) -> dict:
        messages = [{"role": "system", "content": instructions}] if instructions else []
        for turn in history:
            if isinstance(turn, UserTurn):
                messages.append({"role": "user", "content": turn.text})
            elif isinstance(turn, AssistantTurn):
                messages.append(turn.wire)
            else:
                messages.extend({"role": "tool", "tool_call_id": result.id, "content": _json_text(result.value)}
                                for result in turn)
        payload = {"model": self.model, "messages": messages}
        if self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        if tools:
            payload["tools"] = [
                {"type": "function", "function": {"name": tool["name"], "description": tool["description"],
                                                  "parameters": tool["input_schema"]}}
                for tool in tools
            ]
        return payload

    def _turn(self, response: dict) -> AssistantTurn:
        message = response["choices"][0]["message"]
        text = message.get("content")
        if text is None:
            text = ""
        if not isinstance(text, str):
            raise _bad_reply()
        calls = []
        text = self.redact(text)
        wire = {"role": "assistant", "content": text}
        if isinstance(message.get("reasoning_content"), str):
            wire["reasoning_content"] = self.redact(message["reasoning_content"])
        if isinstance(message.get("extra_content"), dict):
            wire["extra_content"] = self.redact(message["extra_content"])
        wire_calls = []
        tool_calls = message.get("tool_calls")
        if tool_calls is not None and not isinstance(tool_calls, list):
            raise _bad_reply()
        for index, tool in enumerate(tool_calls or []):
            function = tool["function"]
            call = _tool_call(self.redact(tool.get("id") or f"call_{index}"), self.redact(function["name"]),
                              function.get("arguments"))
            call = ToolCall(call.id, call.name, self.redact(call.arguments, names=True))
            calls.append(call)
            wire_call = {"id": call.id, "type": "function",
                         "function": {"name": call.name, "arguments": _json_text(call.arguments)}}
            if isinstance(tool.get("extra_content"), dict):
                wire_call["extra_content"] = self.redact(tool["extra_content"])
            wire_calls.append(wire_call)
        if wire_calls:
            wire["tool_calls"] = wire_calls
        return AssistantTurn(text, tuple(calls), wire)


class AnthropicMessages(Provider):
    suffix = "/v1/messages"

    def _auth_headers(self) -> dict:
        return {"x-api-key": self._api_key, "anthropic-version": "2023-06-01"}

    def _payload(self, instructions: str, history: History, tools: list[dict]) -> dict:
        messages = []
        for turn in history:
            if isinstance(turn, UserTurn):
                messages.append({"role": "user", "content": turn.text})
            elif isinstance(turn, AssistantTurn):
                messages.append(turn.wire)
            else:
                messages.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": result.id, "content": _json_text(result.value),
                     "is_error": result.is_error} for result in turn
                ]})
        payload = {"model": self.model, "messages": messages, "max_tokens": 4096}
        if instructions:
            payload["system"] = instructions
        if tools:
            payload["tools"] = tools
        return payload

    def _turn(self, response: dict) -> AssistantTurn:
        content = self.redact(response["content"])
        text = []
        calls = []
        if not isinstance(content, list):
            raise _bad_reply()
        for block in content:
            if block["type"] == "text":
                text.append(block["text"])
            elif block["type"] == "tool_use":
                if not isinstance(block.get("input"), dict):
                    raise ModelError("invalid_tool_arguments",
                                     "The model returned invalid JSON arguments for a tool.", 502)
                block["input"] = self.redact(block["input"], names=True)
                calls.append(_tool_call(block["id"], block["name"], block["input"]))
        return AssistantTurn("".join(text), tuple(calls), {"role": "assistant", "content": content})


def create_provider(entry: dict, *, timeout: float = 30) -> Provider:
    """Build the adapter from an entry containing local credential settings."""
    if not _entry_is_valid(entry):
        raise _invalid_settings()
    adapter = {"openai-chat": OpenAIChat, "anthropic-messages": AnthropicMessages}[entry["protocol"]]
    return adapter(entry, timeout)


@dataclass
class ChatResult:
    transcript: list[dict]
    final_text: str
    history: History = field(repr=False)

    def __iter__(self):
        yield self.transcript
        yield self.final_text


def _no_tool_call() -> ModelError:
    return ModelError("no_tool_call", "The model answered without calling a tool.", 502)


def test_connection(provider: Provider) -> None:
    """Make one request that checks connectivity and tool support without editor data."""
    tool = {"name": "connection_check", "description": "Confirm tool calling is available.",
            "input_schema": {"type": "object", "properties": {}}}
    turn = provider.complete("Call connection_check with an empty object.", [], [tool])
    if not turn.calls:
        raise _no_tool_call()
    # Only the name matters: some models (gpt-oss) add stray arguments such as {"": {}}.
    if not any(call.name == tool["name"] for call in turn.calls):
        raise ModelError("unexpected_tool_call", "The model did not call the connection test tool as requested.", 502)


def _tool_summary(name: str, result: ToolResult) -> str:
    value = result.value
    if isinstance(value, dict):
        if result.is_error:
            value = value.get("error", value)
        elif name in {"propose", "proposal"} and isinstance(value.get("phase"), str):
            phase = value["phase"]
            errors = value.get("errors")
            first = errors[0] if isinstance(errors, list) and errors else None
            reason = value.get("error") or (first.get("message") if isinstance(first, dict) else first)
            if not reason and phase == "blocked":
                reason = "Review the checks in the proposal panel."
            value = f"{phase}: {reason}" if phase == "blocked" and reason else phase
    return (value if isinstance(value, str) else _json_text(value))[:200]


def run(instruction: str, context: object, tools: Iterable[dict], execute_tool: Callable[[str, dict], object],
        provider: Provider, *, max_steps: int = 20, cancelled: Callable[[], bool] | None = None,
        require_tool: bool = True,
        on_event: Callable[[dict], None] | None = None, history: History | None = None,
        instructions: str = "") -> ChatResult:
    """Run one user turn, optionally replaying the completed conversation."""
    if not isinstance(max_steps, int) or isinstance(max_steps, bool) or max_steps < 1:
        raise ValueError("max_steps must be a positive integer")

    def check_cancelled():
        if cancelled is not None and cancelled():
            raise ModelError("cancelled", "The model command was cancelled.", 409)

    def emit(**event):
        if on_event is not None:
            on_event(provider.redact(event, names=True))

    prompt = provider.redact(instruction)
    if context is not None:
        prompt = _json_text({"instruction": prompt, "context": provider.redact(context, names=True)})
    tools = provider.redact(list(tools))
    allowed = {tool["name"] for tool in tools}
    first_turn = history is None
    conversation = [*(history or []), UserTurn(prompt)]
    options = {"instructions": provider.redact(instructions)} if instructions else {}
    transcript = [{"role": "user", "text": prompt}]
    for step in range(max_steps):
        check_cancelled()
        turn = provider.complete(prompt, conversation, tools, **options)
        check_cancelled()
        emit(type="assistant", text=turn.text)
        transcript.append({"role": "assistant", "text": turn.text, "tool_calls": [
            {"id": call.id, "name": call.name, "arguments": call.arguments} for call in turn.calls
        ]})
        if not turn.calls:
            if require_tool and first_turn and step == 0 and tools:
                raise _no_tool_call()
            return ChatResult(transcript, turn.text, [*conversation, turn])
        conversation.append(turn)
        results = []
        for call in turn.calls:
            check_cancelled()
            emit(type="tool", id=call.id, name=call.name, arguments=call.arguments)
            try:
                if call.name not in allowed:
                    raise ValueError("The requested tool is unavailable.")
                value = execute_tool(call.name, provider.redact(call.arguments, names=True))
                # Normalize JSON-compatible values and detach from callback-owned objects.
                value = provider.redact(json.loads(_json_text(value)), names=True)
                result = ToolResult(call.id, value, isinstance(value, dict) and "error" in value)
            except ModelError:
                raise
            except Exception as error:
                result = ToolResult(call.id, {"error": provider.redact(str(error)) or "The tool failed."}, True)
            check_cancelled()
            emit(type="tool_result", id=call.id, name=call.name, ok=not result.is_error,
                 summary=_tool_summary(call.name, result))
            results.append(result)
            transcript.append({"role": "tool", "tool_call_id": result.id, "name": call.name,
                               "result": result.value, "is_error": result.is_error})
        conversation.append(results)
    used: dict[str, int] = {}
    for item in transcript:
        for call in item.get("tool_calls") or []:
            used[call["name"]] = used.get(call["name"], 0) + 1
    calls = ", ".join(f"{name} ×{count}" for name, count in sorted(used.items(), key=lambda x: -x[1]))
    raise ModelError("step_limit", f"The model did not finish within {max_steps} replies ({calls}). "
                     "Send the command again, more precisely, or try another model.", 409)
