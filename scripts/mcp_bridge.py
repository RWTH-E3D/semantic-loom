"""Route a local model client to one open Semantic Loom page and relay its tool calls.

The browser page owns the user's drafts, so tools run there. It registers and
long-polls for calls. The client sends a tool call over MCP (streamable HTTP,
JSON responses) with its bearer token and waits for the page's answer.
Reads answer at once; changes are proposals that the user confirms in the page.

Only loopback requests whose Host and Origin name this server are accepted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
# A page that has not polled for this long is gone (closed, reloaded or asleep).
PAGE_TIMEOUT = 40.0
POLL_WAIT = 20.0
CALL_TIMEOUT = 60.0


class BridgeError(Exception):
    """A bridge error safe to display to the user."""


class ClientTokenStore:
    """Keep only the digest on disk. Read it on demand so deletion revokes access."""

    def __init__(self, path: Path):
        self.path = path

    def digest(self) -> str:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return ""
        digest = data.get("sha256") if isinstance(data, dict) else None
        return digest if isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest) else ""

    def replace(self) -> tuple[str, str]:
        token = "loom_" + secrets.token_urlsafe(24)
        digest = self.hash_token(token)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as file:
                temporary = Path(file.name)
                if os.name == "posix":
                    os.fchmod(file.fileno(), 0o600)
                json.dump({"sha256": digest}, file)
                file.flush()
                os.fsync(file.fileno())
            temporary.replace(self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return token, digest

    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(token.encode("ascii")).hexdigest()


@dataclass
class Page:
    page_id: str
    page_token: str
    seen: float = field(default_factory=time.monotonic)
    calls: list[dict] = field(default_factory=list)
    results: dict[str, dict] = field(default_factory=dict)
    waiting: dict[str, Callable[[], bool] | None] = field(default_factory=dict)
    disconnected: str = ""


class Bridge:
    """Registered pages and pending calls, with one route for the MCP client."""

    def __init__(self, tools: dict, client_store: ClientTokenStore):
        self.tools = tools
        self.client_store = client_store
        self.pages: dict[str, Page] = {}
        self.cond = threading.Condition()
        self.on_disconnect: Callable[[Page, str], None] | None = None
        self.route: str | None = None  # The tab id survives replacement of its Page.
        self.client: dict = {}
        self._digest = ""
        self._revision = 0

    # ---- the page side

    def register(self, page_id: str) -> tuple[Page, dict]:
        """Register a page for tool calls, keeping any route to this tab."""
        if not isinstance(page_id, str) or not page_id or len(page_id) > 200:
            raise ValueError("page must be a non-empty string")
        with self.cond:
            old = self.pages.pop(page_id, None)
            if old:
                self._disconnect(old, "The Semantic Loom page was reloaded.")
            page = Page(page_id, secrets.token_urlsafe(24))
            self.pages[page_id] = page
            self.cond.notify_all()
            self._refresh_token()
            return page, self._client_status(page_id)

    def page_for_token(self, page_id: str, page_token: str) -> Page:
        with self.cond:
            page = self.pages.get(page_id) if isinstance(page_id, str) else None
            if not page or not isinstance(page_token, str) or not secrets.compare_digest(
                page.page_token.encode(), page_token.encode("utf-8", errors="surrogatepass")
            ):
                raise PermissionError("unknown page or page token")
            return page

    def new_client_token(self, page_id: str, page_token: str, *, replace: bool) -> dict:
        """Return the bearer token only when it is created."""
        with self.cond:
            self.page_for_token(page_id, page_token)
            self._refresh_token()
            if self._digest and not replace:
                return self._client_status(page_id)
            try:
                token, self._digest = self.client_store.replace()
            except OSError as error:
                raise BridgeError("Could not save the local MCP client token.") from error
            self.client = {}
            self._client_changed()
            return {**self._client_status(page_id), "clientToken": token}

    def route_client(self, page_id: str, page_token: str, on: bool) -> dict:
        """Change the route without interrupting calls already in the page."""
        with self.cond:
            self.page_for_token(page_id, page_token)
            self._refresh_token()
            if on and not self._digest:
                raise ValueError("Make a client token in Connections first.")
            if on and self.route != page_id:
                self.route = page_id
                self._client_changed()
            elif not on and self.route == page_id:
                self.route = None
                self.client = {}
                self._client_changed()
            return self._client_status(page_id)

    def leave(self, page_id: str, page_token: str) -> None:
        """Remove the page and wake its waiting calls."""
        with self.cond:
            page = self.page_for_token(page_id, page_token)
            del self.pages[page_id]
            if self.route == page_id:
                self.route = None
                self.client = {}
                self._client_changed()
            self._disconnect(page, "The Semantic Loom page is no longer connected.")

    def next_calls(self, page_id: str, page_token: str, wait: float, revision: int | None) -> dict:
        """Calls for the page, waiting up to `wait` seconds for one."""
        deadline = time.monotonic() + wait
        with self.cond:
            page = self.page_for_token(page_id, page_token)
            self._refresh_token()
            if revision is None:
                revision = self._revision
            while True:
                page.seen = time.monotonic()
                if page.calls or self._revision != revision or self.pages.get(page_id) is not page:
                    break
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.cond.wait(left)
            calls = []
            for call in page.calls:
                cancelled = page.waiting[call["id"]]
                if cancelled is None or not cancelled():
                    calls.append(call)
            page.calls = []
            self._refresh_token()
            return {"calls": calls, **self._client_status(page_id)}

    def answer(self, page_id: str, page_token: str, call_id: str, value: dict) -> None:
        with self.cond:
            page = self.page_for_token(page_id, page_token)
            if call_id in page.waiting:
                page.results[call_id] = value
                self.cond.notify_all()

    # ---- the client side

    def _client_changed(self) -> None:
        self._revision += 1
        self.cond.notify_all()

    def _refresh_token(self) -> None:
        digest = self.client_store.digest()
        if digest != self._digest:
            self._digest = digest
            self.route = None
            self.client = {}
            self._client_changed()

    def _client_status(self, page_id: str) -> dict:
        if not self._digest:
            status = "missing"
        elif self.route == page_id:
            status = "here"
        else:
            status = "other" if self.route else "off"
        return {"mcpStatus": status, "revision": self._revision, "client": dict(self.client) if status == "here" else {}}

    def page_for_client(self, token: str) -> Page | None:
        with self.cond:
            self._refresh_token()
            if self.route and token and token.isascii() and secrets.compare_digest(self._digest, self.client_store.hash_token(token)):
                return self.pages.get(self.route)
        return None

    def identify_client(self, page: Page, token: str, info: dict) -> None:
        with self.cond:
            if self.page_for_client(token) is page:
                self.client = {"name": str(info.get("name") or "MCP client")[:80],
                               "version": str(info.get("version") or "")[:40], "since": time.time()}
                self._client_changed()

    def page_problem(self, page: Page) -> str:
        if page.disconnected:
            return page.disconnected
        if self.pages.get(page.page_id) is not page:
            return "The Semantic Loom page is no longer connected."
        if time.monotonic() - page.seen > PAGE_TIMEOUT:
            return "The Semantic Loom page is not responding. Is it still open?"
        return ""

    def call(self, page: Page, tool: str, args: dict, timeout: float = CALL_TIMEOUT,
             *, first: bool | None = None, cancelled: Callable[[], bool] | None = None, client_token: str | None = None) -> dict:
        """Run a tool in the page; its answer, or BridgeError."""
        call_id = secrets.token_hex(8)
        deadline = time.monotonic() + timeout
        with self.cond:
            def check_available():
                problem = self.page_problem(page)
                if problem:
                    raise BridgeError(problem)
                if cancelled is not None and cancelled():
                    raise BridgeError("The model command was cancelled.")

            check_available()
            if client_token is not None and self.page_for_client(client_token) is not page:
                raise BridgeError("The MCP connection changed. Reconnect in Semantic Loom.")
            page.waiting[call_id] = cancelled
            page.calls.append({"id": call_id, "tool": tool, "args": args, **({"first": first} if first is not None else {})})
            self.cond.notify_all()
            try:
                while True:
                    check_available()
                    if call_id in page.results:
                        return page.results[call_id]
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise BridgeError(f"The Semantic Loom page did not answer {tool} in {timeout:.0f} s.")
                    self.cond.wait(min(left, 1.0))
            finally:
                page.waiting.pop(call_id)
                page.results.pop(call_id, None)
                page.calls = [c for c in page.calls if c["id"] != call_id]

    def _disconnect(self, page: Page, message: str) -> None:
        page.disconnected = message
        page.calls.clear()
        if self.on_disconnect is not None:
            self.on_disconnect(page, message)
        self.cond.notify_all()


def load_tools(root: Path) -> dict:
    return json.loads((root / "gui" / "tools.json").read_text(encoding="utf-8"))


def call_timeout(tool: str, args: dict) -> float:
    """How long a call may take: a waiting proposal takes as long as it asks for."""
    if tool == "proposal":
        try:
            return min(float(args.get("wait_seconds") or 0), 600.0) + CALL_TIMEOUT
        except (TypeError, ValueError):
            return CALL_TIMEOUT
    return CALL_TIMEOUT


# ---- MCP over streamable HTTP (JSON responses, no server-sent events)

def _error(rid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def mcp_handle(bridge: Bridge, page: Page, message, version: str, *, client_token: str) -> dict | None:
    """Answer one JSON-RPC message of a paired client; None for a notification."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid JSON-RPC request")
    method, rid, params = message["method"], message.get("id"), message.get("params") or {}
    if "id" not in message:
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        info = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
        bridge.identify_client(page, client_token, info)
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "loom", "title": "Semantic Loom", "version": version},
            "instructions": bridge.tools.get("instructions", ""),
        }}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        tools = [{k: t[k] for k in ("name", "description", "inputSchema")} for t in bridge.tools["tools"]]
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": tools}}
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in {t["name"] for t in bridge.tools["tools"]}:
            return _error(rid, -32602, f"Unknown tool: {name}")
        if not isinstance(args, dict):
            return _error(rid, -32602, "arguments must be an object")
        try:
            answer = bridge.call(page, name, args, call_timeout(name, args), client_token=client_token)
        except BridgeError as error:
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": str(error)}], "isError": True}}
        if "error" in answer:
            return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": str(answer["error"])}], "isError": True}}
        value = answer.get("result")
        result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}], "isError": False}
        if isinstance(value, dict):
            result["structuredContent"] = value
        return {"jsonrpc": "2.0", "id": rid, "result": result}
    return _error(rid, -32601, f"Method not found: {method}")


def local_origin_ok(host: str | None, origin: str | None, port: int) -> bool:
    """A request from this machine to this server: Host names it, and Origin (if sent) is its own page."""
    names = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if (host or "") not in names:
        return False
    return origin is None or origin in {f"http://{n}" for n in names}
