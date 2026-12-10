"""A small MCP client over the Streamable HTTP transport (T-072, CAP-030/031).

Why not the official SDK's client: it is asynchronous and opens its own connections, while every outbound request of a
tool must go through ``safe_request`` (resolved once, pinned to a validated address, no redirects, size and time
limits). The protocol surface needed here is small — ``initialize``, ``tools/list`` and ``tools/call`` as JSON-RPC over
HTTP POST, answered either by one JSON body or by a Server-Sent-Events stream — so it is implemented directly on the
safe client. The legacy HTTP+SSE transport is not offered (deprecated by the MCP specification since 2025-03-26).
"""

import itertools
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from zhideck.tools.http import (
    CALL_TIMEOUT,
    DEFAULT_TIMEOUT,
    ToolHttpError,
    retry_after_of,
    safe_request,
)

PROTOCOL_VERSION = "2025-03-26"
CLIENT_INFO = {"name": "beework", "version": "1.0"}
MAX_TOOL_PAGES = 20
# Tests replace these; production leaves them None so the system resolver and a real connection are used.
TRANSPORT: httpx.BaseTransport | None = None
RESOLVER: Callable[[str], list[str]] | None = None


class McpError(ToolHttpError):
    """A failure talking to an MCP server; ``code`` is stable (``mcp.auth_failed``, ``mcp.protocol``, ...)."""

    def __init__(self, code: str, message: str, *, status: int | None = None, retry_after: float | None = None) -> None:
        super().__init__(code, message)
        self.status, self.retry_after = status, retry_after


@dataclass
class McpTool:
    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    read_only: bool = False  # annotations.readOnlyHint: such a tool never needs the end user's confirmation

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema, "read_only": self.read_only}


def _sse_messages(body: str) -> list[dict[str, Any]]:
    """The JSON-RPC messages carried by a ``text/event-stream`` response body."""
    messages: list[dict[str, Any]] = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        data = "\n".join(line[5:].lstrip() for line in block.split("\n") if line.startswith("data:"))
        if data:
            try:
                parsed = json.loads(data)
            except ValueError:
                continue
            messages.extend(parsed if isinstance(parsed, list) else [parsed])
    return messages


class McpClient:
    def __init__(self, url: str, headers: dict[str, str] | None = None, *, timeout: float | None = None) -> None:
        self.url = url
        self.headers = dict(headers or {})
        self.timeout = timeout
        self.session_id: str | None = None
        self._ids = itertools.count(1)
        self._initialized = False

    # -- transport ---------------------------------------------------------------

    def _post(self, payload: dict[str, Any], *, expect_response: bool = True) -> dict[str, Any] | None:
        headers = {
            **self.headers, "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        try:
            result = safe_request(
                "POST", self.url, headers=headers, json=payload, timeout=self.timeout, resolver=RESOLVER, transport=TRANSPORT
            )
        except McpError:
            raise
        except ToolHttpError as exc:
            raise McpError(exc.code, exc.message) from exc
        if result.status in (401, 403):
            raise McpError("mcp.auth_failed", "认证失败：服务拒绝了凭证")
        if result.status == 404 and self.session_id:
            raise McpError("mcp.session_expired", "MCP 会话已失效")
        if result.status >= 400:
            raise McpError("mcp.http_error", f"服务返回 HTTP {result.status}", status=result.status, retry_after=retry_after_of(result.headers))
        self.session_id = result.headers.get("mcp-session-id") or self.session_id
        if not expect_response:
            return None
        content_type = result.headers.get("content-type", "").split(";")[0].strip().lower()
        text = result.body.decode("utf-8", errors="replace")
        try:
            if content_type == "text/event-stream":
                candidates = _sse_messages(text)
            else:
                parsed = json.loads(text)
                candidates = parsed if isinstance(parsed, list) else [parsed]
        except ValueError as exc:
            raise McpError("mcp.protocol", "服务返回的内容不是 MCP 响应（协议不兼容）") from exc
        for message in candidates:
            if isinstance(message, dict) and message.get("id") == payload.get("id"):
                return message
        raise McpError("mcp.protocol", "服务没有返回对应的响应（协议不兼容）")

    def _request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        message = self._post({"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params or {}})
        assert message is not None
        if "error" in message:
            error = message["error"] or {}
            raise McpError("mcp.rpc_error", str(error.get("message") or "服务返回错误")[:200])
        return message.get("result") or {}

    # -- protocol ----------------------------------------------------------------

    def initialize(self) -> dict[str, Any]:
        result = self._request(
            "initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": CLIENT_INFO}
        )
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect_response=False)
        self._initialized = True
        return result

    def list_tools(self) -> list[McpTool]:
        if not self._initialized:
            self.initialize()
        tools: list[McpTool] = []
        cursor: str | None = None
        for _ in range(MAX_TOOL_PAGES):
            result = self._request("tools/list", {"cursor": cursor} if cursor else {})
            for raw in result.get("tools") or []:
                if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
                    continue
                annotations = raw.get("annotations") if isinstance(raw.get("annotations"), dict) else {}
                tools.append(
                    McpTool(
                        name=raw["name"][:128], description=str(raw.get("description") or "")[:1000],
                        input_schema=raw.get("inputSchema") if isinstance(raw.get("inputSchema"), dict) else {"type": "object", "properties": {}},
                        read_only=bool(annotations.get("readOnlyHint")),
                    )
                )
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    def call_tool(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """(text for the model, whether the server flagged an error)."""
        if not self._initialized:
            self.initialize()
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        parts: list[str] = []
        for item in result.get("content") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif item.get("type") == "resource" and isinstance(item.get("resource"), dict):
                parts.append(str(item["resource"].get("text") or f"[resource {item['resource'].get('uri', '')}]"))
            else:
                parts.append(f"[{item.get('type', 'content')}]")
        if not parts and result.get("structuredContent") is not None:
            parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
        return "\n".join(parts), bool(result.get("isError"))


def _tool_from_raw(raw: dict[str, Any]) -> McpTool | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
        return None
    annotations = raw.get("annotations") if isinstance(raw.get("annotations"), dict) else {}
    return McpTool(
        name=raw["name"][:128],
        description=str(raw.get("description") or "")[:1000],
        input_schema=raw.get("inputSchema") if isinstance(raw.get("inputSchema"), dict) else {"type": "object", "properties": {}},
        read_only=bool(annotations.get("readOnlyHint")),
    )


def _call_result_text(result: dict[str, Any]) -> str:
    parts: list[str] = []
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text":
            parts.append(str(item.get("text", "")))
        elif item.get("type") == "resource" and isinstance(item.get("resource"), dict):
            parts.append(str(item["resource"].get("text") or f"[resource {item['resource'].get('uri', '')}]"))
        else:
            parts.append(f"[{item.get('type', 'content')}]")
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return "\n".join(parts)


class StdioMcpClient:
    """Launch a local MCP server and speak newline-delimited JSON-RPC over its stdin / stdout.

    Only offered when ``MCP_STDIO_ENABLED`` is on (private deployments, PRD 8.3#15). The command is executed without a
    shell; whoever can edit an MCP connection can already run code as the worker, which is why this transport is not
    available in the SaaS deployment.
    """

    def __init__(self, command: str, args: list[str] | None = None, *, timeout: float | None = None) -> None:
        self.command = command
        self.args = [str(arg) for arg in (args or [])]
        self.timeout = timeout
        self.session_id: str | None = None
        self._ids = itertools.count(1)
        self._initialized = False
        self._process: subprocess.Popen[str] | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._home: str | None = None

    def _ensure_home(self) -> str:
        if self._home is None or not os.path.isdir(self._home):
            self._home = tempfile.mkdtemp(prefix="beework-mcp-")
            os.makedirs(os.path.join(self._home, "tmp"), exist_ok=True)
        return self._home

    def environment(self) -> dict[str, str]:
        """Only the variables a local server needs: inherited process secrets (DATABASE_URL, keys) stay out."""
        home = self._ensure_home()
        allowed = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE")
        env = {key: os.environ[key] for key in allowed if key in os.environ}
        env.update(
            HOME=home,
            TMPDIR=os.path.join(home, "tmp"),
            XDG_CACHE_HOME=os.path.join(home, "cache"),
            NPM_CONFIG_CACHE=os.path.join(home, "npm-cache"),
        )
        return env

    def _start(self) -> None:
        if self._process is not None:
            return
        home = self._ensure_home()
        try:
            self._process = subprocess.Popen(
                [self.command, *self.args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
                encoding="utf-8",
                cwd=home,
                env=self.environment(),
            )
        except OSError as exc:
            raise McpError("mcp.spawn_failed", f"无法启动命令：{self.command}") from exc
        threading.Thread(target=self._pump, daemon=True, name="mcp-stdio-reader").start()

    def _pump(self) -> None:
        stdout = self._process.stdout if self._process is not None else None
        if stdout is None:
            self._lines.put(None)
            return
        for line in stdout:
            self._lines.put(line)
        self._lines.put(None)

    def close(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            try:
                if process.stdin is not None:
                    process.stdin.close()
            except OSError:
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            for stream in (process.stdout, process.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except OSError:
                    pass
        if self._home is not None:
            shutil.rmtree(self._home, ignore_errors=True)
            self._home = None

    def _seconds(self) -> float:
        return self.timeout if self.timeout is not None else (CALL_TIMEOUT.get() or DEFAULT_TIMEOUT)

    def _write(self, message: dict[str, Any]) -> None:
        self._start()
        assert self._process is not None and self._process.stdin is not None
        try:
            self._process.stdin.write(json.dumps(message) + "\n")
            self._process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise McpError("mcp.process_exited", "MCP 进程已退出") from exc

    def _read(self, request_id: int) -> dict[str, Any]:
        deadline = time.monotonic() + self._seconds()
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise McpError("mcp.timeout", "MCP 进程响应超时")
            try:
                line = self._lines.get(timeout=remaining)
            except queue.Empty as exc:
                raise McpError("mcp.timeout", "MCP 进程响应超时") from exc
            if line is None:
                raise McpError("mcp.process_exited", "MCP 进程已退出")
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("id") == request_id:
                return message

    def _request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        request_id = next(self._ids)
        self._write({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})
        message = self._read(request_id)
        if "error" in message:
            error = message["error"] or {}
            raise McpError("mcp.rpc_error", str(error.get("message") or "服务返回错误")[:200])
        return message.get("result") or {}

    def _initialize(self) -> None:
        self._request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": CLIENT_INFO})
        self._write({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self._initialized = True

    def list_tools(self) -> list[McpTool]:
        try:
            if not self._initialized:
                self._initialize()
            tools: list[McpTool] = []
            cursor: str | None = None
            for _ in range(MAX_TOOL_PAGES):
                result = self._request("tools/list", {"cursor": cursor} if cursor else {})
                for raw in result.get("tools") or []:
                    tool = _tool_from_raw(raw)
                    if tool is not None:
                        tools.append(tool)
                cursor = result.get("nextCursor")
                if not cursor:
                    break
            return tools
        finally:
            self.close()

    def call_tool(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        try:
            if not self._initialized:
                self._initialize()
            result = self._request("tools/call", {"name": name, "arguments": arguments})
            return _call_result_text(result), bool(result.get("isError"))
        finally:
            self.close()

    def __enter__(self) -> "StdioMcpClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
