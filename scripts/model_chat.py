"""In-memory commands from the Semantic Loom panel, using the page's tool bridge."""

import math
import secrets
import threading
import time
from dataclasses import dataclass, field

import mcp_bridge
import model_api


PANEL_INSTRUCTIONS = (
    'You are in Semantic Loom\'s own command panel. The user reviews and applies the proposal in the panel. '
    "A proposal from an earlier request that the user has not applied stays: propose only this "
    "request's changes, and they are added to it. Proposing again in the same request (after a "
    "blocked check) replaces only this request's changes. Use replace: true only when the user "
    "asks to drop or redo the pending changes; then send the complete set. "
    'After propose, call proposal with wait_seconds (until: "checked"); if blocked, correct it and '
    'propose again; when it is ready, end your turn with one or two sentences saying what you proposed. '
    'Never wait for the user\'s decision. A question needs no proposal: answer it, reading only what '
    'the answer needs. Answer in the user\'s language.'
)
CANCELLED_MESSAGE = "The model command was cancelled."


@dataclass
class Command:
    id: str
    provider: model_api.Provider = field(repr=False)
    history: model_api.History = field(default_factory=list, repr=False)
    events: list[dict] = field(default_factory=list, repr=False)
    turn: object | None = None


class Chat:
    def __init__(self, bridge: mcp_bridge.Bridge):
        self.bridge = bridge
        self.bridge.on_disconnect = self._disconnect
        self.commands: dict[str, Command] = {}
        self.tools = [
            {"name": tool["name"], "description": tool["description"], "input_schema": tool["inputSchema"]}
            for tool in bridge.tools["tools"]
        ]
        self.instructions = bridge.tools["instructions"] + "\n\n" + PANEL_INSTRUCTIONS

    def _append(self, command: Command, event: dict) -> None:
        command.events.append({"seq": len(command.events) + 1, **event})
        self.bridge.cond.notify_all()

    def _error(self, command: Command, code: str, message: str) -> None:
        if command.turn is not None:
            command.turn = None
            self._append(command, {"type": "error", "code": code, "message": command.provider.redact(message)})

    def _disconnect(self, page: mcp_bridge.Page, message: str) -> None:
        command = self.commands.pop(page.page_token, None)
        if command is not None:
            self._error(command, "bridge_error", message)

    def _lookup(self, page: mcp_bridge.Page, command_id: str) -> Command:
        command = self.commands.get(page.page_token)
        if command is None or command.id != command_id:
            raise model_api.ModelError("unknown_command", "The model command is no longer available.", 404)
        return command

    def start(self, page: mcp_bridge.Page, text: str, command_id: str | None, model_id: str | None) -> dict:
        if not isinstance(text, str) or not text.strip():
            raise model_api.ModelError("invalid_request", "Enter an instruction for the model.")
        if model_id is not None and (not isinstance(model_id, str) or not model_id):
            raise model_api.ModelError("invalid_request", "Select a valid model entry.")

        with self.bridge.cond:
            problem = self.bridge.page_problem(page)
            if problem:
                raise model_api.ModelError("bridge_error", problem, 409)
            if command_id is None:
                provider = model_api.ModelStore().provider(model_id)
                previous = self.commands.get(page.page_token)
                if previous is not None:
                    self._error(previous, "cancelled", CANCELLED_MESSAGE)
                command = Command(secrets.token_urlsafe(16), provider)
                self.commands[page.page_token] = command
                history = None
            else:
                command = self._lookup(page, command_id)
                if command.turn is not None:
                    raise model_api.ModelError("turn_running", "Wait for the current model turn to finish.", 409)
                if model_id is not None and model_id != command.provider.id:
                    raise model_api.ModelError("model_changed", "Start a new command to change models.", 409)
                history = command.history

            turn = command.turn = object()
            self._append(command, {"type": "turn", "text": command.provider.redact(text)})
            threading.Thread(target=self._run, args=(page, command, turn, text, history), daemon=True).start()
            return {"command": command.id, "model": command.provider.public_model}

    def _active(self, page: mcp_bridge.Page, command: Command, turn: object) -> bool:
        if command.turn is not turn:
            return False
        problem = self.bridge.page_problem(page)
        if problem:
            self._error(command, "bridge_error", problem)
            return False
        return True

    def _run(self, page: mcp_bridge.Page, command: Command, turn: object, text: str,
             history: model_api.History | None) -> None:
        def cancelled():
            with self.bridge.cond:
                return not self._active(page, command, turn)

        def on_event(event):
            with self.bridge.cond:
                if self._active(page, command, turn):
                    self._append(command, event)

        first_proposal = True

        def execute_tool(name, arguments):
            nonlocal first_proposal
            first = first_proposal if name == "propose" else None
            if name == "propose":
                first_proposal = False
            try:
                answer = self.bridge.call(page, name, arguments, mcp_bridge.call_timeout(name, arguments),
                                          cancelled=cancelled, first=first)
            except mcp_bridge.BridgeError as error:
                raise model_api.ModelError("bridge_error", str(error)) from None
            if "error" in answer:
                raise ValueError(answer["error"])
            return answer["result"]

        try:
            result = model_api.run(text, None, self.tools, execute_tool, command.provider, cancelled=cancelled,
                                    on_event=on_event, history=history, instructions=self.instructions,
                                    require_tool=False)
        except model_api.ModelError as error:
            with self.bridge.cond:
                if self._active(page, command, turn):
                    self._error(command, error.code, str(error))
        except Exception:
            with self.bridge.cond:
                if self._active(page, command, turn):
                    self._error(command, "internal", "The model command failed.")
        else:
            with self.bridge.cond:
                if self._active(page, command, turn):
                    command.history = result.history
                    command.turn = None
                    self._append(command, {"type": "done", "text": command.provider.redact(result.final_text)})

    def events(self, page: mcp_bridge.Page, command_id: str, after: int, wait: float) -> dict:
        if type(after) is not int or after < 0:
            raise model_api.ModelError("invalid_request", "after must be a non-negative integer.")
        if type(wait) not in (int, float) or isinstance(wait, float) and not math.isfinite(wait):
            raise model_api.ModelError("invalid_request", "wait must be a finite number of seconds.")
        deadline = time.monotonic() + min(max(wait, 0), mcp_bridge.POLL_WAIT)
        with self.bridge.cond:
            command = self._lookup(page, command_id)
            while command.turn is not None and self._active(page, command, command.turn):
                left = deadline - time.monotonic()
                if len(command.events) > after or left <= 0:
                    break
                self.bridge.cond.wait(min(left, 1.0))
            return {"events": command.events[after:], "running": command.turn is not None}

    def cancel(self, page: mcp_bridge.Page, command_id: str) -> dict:
        with self.bridge.cond:
            command = self._lookup(page, command_id)
            self._error(command, "cancelled", CANCELLED_MESSAGE)
            return {"ok": True}
