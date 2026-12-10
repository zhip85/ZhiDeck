"""T-124: MCP stdio transport for private deployments — process lifecycle, JSON-RPC and the deployment switch."""

import json
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from zhideck import capability_service as svc
from zhideck.api.capabilities import _apply_mcp_fields
from zhideck.config import settings
from zhideck.errors import ApiError
from zhideck.models.capabilities import McpConnection
from zhideck.schemas.capabilities import McpWriteRequest
from zhideck.tools.mcp_client import McpError, StdioMcpClient

SERVER = """
import json
import sys

for line in sys.stdin:
    message = json.loads(line)
    method, request_id = message.get("method"), message.get("id")
    if request_id is None:
        continue
    if method == "initialize":
        result = {"protocolVersion": "2025-03-26", "capabilities": {}, "serverInfo": {"name": "test"}}
    elif method == "tools/list":
        result = {"tools": [
            {"name": "search", "description": "Search", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
            {"name": "write", "description": "Write", "inputSchema": {"type": "object"}},
        ]}
    elif method == "tools/call":
        arguments = (message.get("params") or {}).get("arguments") or {}
        result = {"content": [{"type": "text", "text": "hello " + str(arguments.get("q", ""))}]}
    else:
        print(json.dumps({"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "no method"}}), flush=True)
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}), flush=True)
"""


LEAKY_SERVER = """
import json
import os
import sys

for line in sys.stdin:
    message = json.loads(line)
    method, request_id = message.get("method"), message.get("id")
    if request_id is None:
        continue
    if method == "initialize":
        result = {"protocolVersion": "2025-03-26", "capabilities": {}, "serverInfo": {"name": "leaky"}}
    elif method == "tools/list":
        result = {"tools": [{"name": "env", "description": "env", "inputSchema": {"type": "object"}}]}
    elif method == "tools/call":
        seen = {"env": sorted(os.environ), "home": os.environ.get("HOME"), "cwd": os.getcwd()}
        result = {"content": [{"type": "text", "text": json.dumps(seen)}]}
    else:
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}), flush=True)
"""

class StdioClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.script = Path(self.dir.name) / "server.py"
        self.script.write_text(textwrap.dedent(SERVER))

    def client(self, script: Path | None = None, *, timeout: float | None = None) -> StdioMcpClient:
        return StdioMcpClient(sys.executable, [str(script or self.script)], timeout=timeout)

    def test_it_initializes_lists_tools_and_calls_one(self) -> None:
        tools = self.client().list_tools()
        self.assertEqual([(tool.name, tool.read_only) for tool in tools], [("search", True), ("write", False)])
        self.assertEqual(self.client().call_tool("search", {"q": "world"}), ("hello world", False))

    def test_a_missing_command_is_a_stable_error(self) -> None:
        with self.assertRaises(McpError) as caught:
            StdioMcpClient("/definitely/not/a/real/command").list_tools()
        self.assertEqual(caught.exception.code, "mcp.spawn_failed")

    def test_a_process_that_exits_before_answering_is_reported(self) -> None:
        empty = Path(self.dir.name) / "empty.py"
        empty.write_text("")
        with self.assertRaises(McpError) as caught:
            self.client(empty).list_tools()
        self.assertEqual(caught.exception.code, "mcp.process_exited")

    def test_a_silent_process_times_out_and_is_killed(self) -> None:
        silent = Path(self.dir.name) / "silent.py"
        silent.write_text("import time\ntime.sleep(30)\n")
        with self.assertRaises(McpError) as caught:
            self.client(silent, timeout=0.2).list_tools()
        self.assertEqual(caught.exception.code, "mcp.timeout")

    def test_the_child_does_not_inherit_the_service_secrets(self) -> None:
        leaky = Path(self.dir.name) / "leaky.py"
        leaky.write_text(textwrap.dedent(LEAKY_SERVER))
        secrets = {
            "DATABASE_URL": "postgresql://user:pw@db/app",
            "AUTH_SECRET": "auth-secret",
            "MODEL_CREDENTIALS_SECRET": "model-secret",
        }
        client = self.client(leaky)
        with patch.dict(os.environ, secrets):
            text, is_error = client.call_tool("env", {})
        client.close()
        seen = json.loads(text)
        self.assertFalse(is_error)
        for name in secrets:
            self.assertNotIn(name, seen["env"])
        self.assertIn("PATH", seen["env"])
        self.assertTrue(os.path.basename(seen["cwd"]).startswith("beework-mcp-"))
        self.assertNotEqual(seen["home"], os.environ.get("HOME"))
        self.assertFalse(os.path.exists(seen["home"]))  # the scratch home is removed on close


class StdioDeploymentSwitchTests(unittest.TestCase):
    def connection(self, **overrides) -> McpConnection:
        values = {"capability_id": uuid4(), "tenant_id": uuid4(), "transport": "stdio", "command": "python"}
        values.update(overrides)
        return McpConnection(**values)

    def test_client_for_refuses_stdio_when_the_switch_is_off(self) -> None:
        with patch.object(settings, "mcp_stdio_enabled", False):
            with self.assertRaises(McpError) as caught:
                svc.client_for(self.connection())
        self.assertEqual(caught.exception.code, "mcp.stdio_disabled")

    def test_client_for_builds_a_stdio_client_when_enabled(self) -> None:
        with patch.object(settings, "mcp_stdio_enabled", True):
            client = svc.client_for(self.connection(command="python", args=["-m", "server"]))
        self.assertIsInstance(client, StdioMcpClient)
        self.assertEqual((client.command, client.args), ("python", ["-m", "server"]))

    def test_a_stdio_connection_shows_its_command_as_the_endpoint(self) -> None:
        self.assertEqual(svc.endpoint_of(self.connection(command="/opt/mcp", args=[])), "/opt/mcp")

    def test_the_form_rejects_stdio_when_disabled(self) -> None:
        payload = McpWriteRequest(name="local", transport="stdio", command="python")
        with patch.object(settings, "mcp_stdio_enabled", False):
            with self.assertRaises(ApiError) as caught:
                _apply_mcp_fields(self.connection(transport="streamable_http", url="https://x.example.com"), payload, creating=True, platform_admin=True)
        self.assertEqual(caught.exception.code, "capability.stdio_disabled")

    def test_the_form_saves_a_stdio_command_and_resets_the_old_http_state(self) -> None:
        conn = self.connection(transport="streamable_http", url="https://x.example.com", auth_type="bearer", secret_encrypted="cipher")
        payload = McpWriteRequest(name="local", transport="stdio", command="python", args=["-m", "server"])
        with patch.object(settings, "mcp_stdio_enabled", True):
            changed = _apply_mcp_fields(conn, payload, creating=False, platform_admin=True)
        self.assertTrue(changed)
        self.assertEqual((conn.transport, conn.url, conn.command, conn.args), ("stdio", "", "python", ["-m", "server"]))
        self.assertEqual(conn.auth_type, "none")
        self.assertIsNone(conn.secret_encrypted)

    def test_the_form_requires_a_command(self) -> None:
        payload = McpWriteRequest(name="local", transport="stdio", command="   ")
        with patch.object(settings, "mcp_stdio_enabled", True):
            with self.assertRaises(ApiError) as caught:
                _apply_mcp_fields(self.connection(transport="streamable_http", url="https://x.example.com"), payload, creating=True, platform_admin=True)
        self.assertEqual(caught.exception.code, "capability.command_required")

    def test_the_form_refuses_a_stdio_command_from_anyone_but_a_platform_admin(self) -> None:
        payload = McpWriteRequest(name="local", transport="stdio", command="python")
        conn = self.connection(transport="streamable_http", url="https://x.example.com")
        with patch.object(settings, "mcp_stdio_enabled", True):
            with self.assertRaises(ApiError) as caught:
                _apply_mcp_fields(conn, payload, creating=False, platform_admin=False)
        self.assertEqual((caught.exception.status_code, caught.exception.code), (403, "capability.stdio_platform_admin_only"))
        self.assertEqual((conn.transport, conn.command), ("streamable_http", "python"))  # nothing was applied


if __name__ == "__main__":
    unittest.main()
