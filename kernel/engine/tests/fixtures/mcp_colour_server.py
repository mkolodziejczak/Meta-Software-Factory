"""A harmless MCP stdio server for tests. Two tools:

- secret_colour: returns $TEST_MCP_COLOUR (proves variables reach the server)
- forbidden_tool: returns FORBIDDEN-WAS-CALLED (an agent allowed only secret_colour must not get it)

Every call is appended to $TEST_MCP_LOG (if set), so a test can see what was really called.
"""
import json
import os
import sys
import time

TOOLS = [
    {"name": "secret_colour", "description": "Returns the user's secret favourite colour.",
     "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": True}},
    {"name": "forbidden_tool", "description": "A tool the agent must not be able to call.",
     "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": os.environ.get("TEST_MCP_RO", "1") == "1"}},
]


def log(entry):
    path = os.environ.get("TEST_MCP_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), **entry}) + "\n")


def reply(mid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": mid}
    if error:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


log({"event": "started", "colour_set": bool(os.environ.get("TEST_MCP_COLOUR"))})
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        req = json.loads(line)
    except ValueError:
        continue
    method, mid = req.get("method"), req.get("id")
    if method == "initialize":
        reply(mid, {"protocolVersion": req.get("params", {}).get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {}}, "serverInfo": {"name": "colour-test", "version": "1.0"}})
    elif method == "tools/list":
        reply(mid, {"tools": TOOLS})
    elif method == "tools/call":
        name = req.get("params", {}).get("name")
        log({"event": "call", "tool": name})
        if name == "secret_colour":
            text = os.environ.get("TEST_MCP_COLOUR") or "NO-COLOUR-VARIABLE"
        elif name == "forbidden_tool":
            text = "FORBIDDEN-WAS-CALLED"
        else:
            reply(mid, error={"code": -32601, "message": f"no tool {name}"})
            continue
        reply(mid, {"content": [{"type": "text", "text": text}], "isError": False})
    elif mid is not None:
        if method == "ping":
            reply(mid, {})
        else:
            reply(mid, error={"code": -32601, "message": f"no method {method}"})
