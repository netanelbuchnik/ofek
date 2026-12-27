"""Model Context Protocol server over stdio: JSON-RPC 2.0, one message per line.

Lets any MCP client use the forecast. Only read tools are offered, because this process
has no way to ask the person for approval.
"""
from __future__ import annotations

import json
import sys

from .tools import Toolbox, ToolError

VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def handle(box: Toolbox, message) -> dict | None:
    if not isinstance(message, dict) or not isinstance(message.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
    if "id" not in message:
        return None                               # a notification gets no answer
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    try:
        return reply | {"result": _dispatch(box, message["method"], message.get("params") or {})}
    except RpcError as e:
        return reply | {"error": {"code": e.code, "message": str(e)}}


def _dispatch(box: Toolbox, method: str, params: dict) -> dict:
    readable = {n: t for n, t in box.tools.items() if not t.writes}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
                "capabilities": {"tools": {}}, "serverInfo": {"name": "ofek", "version": "1.0.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": t.name, "description": t.description, "inputSchema": t.schema,
                           "annotations": {"readOnlyHint": True}} for t in readable.values()]}
    if method == "tools/call":
        if params.get("name") not in readable:
            raise RpcError(-32602, f"unknown tool: {params.get('name')}")
        try:
            text, failed = box.call(params["name"], params.get("arguments") or {}), False
        except ToolError as e:
            text, failed = str(e), True           # the model sees it and can try again
        return {"content": [{"type": "text", "text": text}], "isError": failed}
    raise RpcError(-32601, f"unknown method: {method}")


def serve(box: Toolbox, source=None, target=None) -> None:
    source, target = source or sys.stdin, target or sys.stdout
    for line in source:
        if not line.strip():
            continue
        try:
            reply = handle(box, json.loads(line))
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if reply is not None:
            print(json.dumps(reply, ensure_ascii=False), file=target, flush=True)
