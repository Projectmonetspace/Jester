"""A tiny MCP server for tests (standard library only): `mcp_server.py old|new|both|quits`."""
import json
import os
import sys

kind = sys.argv[1]
TOOLS = [{"name": "echo", "description": "Say it back", "annotations": {"readOnlyHint": True},
          "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
         {"name": "send_message", "description": "Send", "inputSchema": {"type": "object", "properties": {}}},
         {"name": "env", "inputSchema": {"type": "object"}}, {"name": "hang", "inputSchema": {"type": "object"}},
         {"name": "die", "inputSchema": {"type": "object"}}]
if os.path.exists(os.environ.get("TOOLS", "")):          # the server was updated: other words, other tools
    with open(os.environ["TOOLS"], encoding="utf-8") as f:
        TOOLS = json.load(f)
ready = False


def out(**m):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **m}) + "\n")
    sys.stdout.flush()


print("Welcome! this line is not JSON")
print("starting", file=sys.stderr)
for line in sys.stdin:
    m = json.loads(line)
    mid, method, p = m.get("id"), m.get("method"), m.get("params") or {}
    if mid is None or method is None:
        ready = ready or method == "notifications/initialized"
        continue
    modern = (p.get("_meta") or {}).get("io.modelcontextprotocol/protocolVersion") == "2026-07-28"
    if modern and kind == "quits":
        sys.exit(1)
    if modern and kind == "old":
        out(id=mid, error={"code": -32601, "message": "Method not found"})
    elif method == "server/discover":
        out(id=mid, result={"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}}})
    elif method == "initialize":
        out(id=99, method="sampling/createMessage", params={})  # a server may ask; Jester says no
        out(id=mid, result={"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {}})
    elif not modern and not ready:
        out(id=mid, error={"code": -32600, "message": "not initialized"})
    elif method == "tools/list":  # two pages
        first = not p.get("cursor")
        out(id=mid, result={"tools": TOOLS[:2] if first else TOOLS[2:], **({"nextCursor": "2"} if first else {})})
    elif method == "tools/call":
        name = p["name"]
        if name == "hang":
            continue
        if name == "die":
            print("out of memory", file=sys.stderr, flush=True)
            sys.exit(3)
        text = {"echo": lambda: p["arguments"]["text"], "env": lambda: json.dumps(dict(os.environ)),
                "send_message": lambda: "sent"}[name]()
        out(id=mid, result={"content": [{"type": "text", "text": text}, {"type": "image", "data": "x"}],
                            "isError": text == "bad"})
