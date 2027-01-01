"""For the build on GitHub: Codex's configuration gets Jester's entry, and a program holds the installed bridge open as Codex would.

python packaging/try_bridge.py connect PATH_OF_JESTER_CLI     (needs CODEX_HOME and JESTER_HOME)
python packaging/try_bridge.py hold PATH_OF_JESTER_CLI        says what becomes of the bridge, and stays itself"""
from __future__ import annotations

import json
import subprocess
import sys
import time


def main(what: str, cli: str) -> int:
    if what == "connect":
        from jester_desktop import agent_home, clients
        agent_home.command = lambda client: [cli, "mcp-stdio", "--client", client]        # as the installed Jester writes it
        agent_home.remember("codex", run="hybrid")
        agent_home.make_key("codex")
        clients.connect("codex").apply()
        print(clients.status("codex").state, clients.config("codex").read_text(encoding="utf-8"))
        return 0
    from jester_desktop import agent_home
    p = subprocess.Popen([cli, "mcp-stdio", "--client", "codex", "--at", str(agent_home.folder())], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    for doc in ({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "codex-mcp-client", "version": "1"}}},
                {"method": "notifications/initialized"}):
        p.stdin.write(json.dumps({"jsonrpc": "2.0", **doc}).encode() + b"\n")
    p.stdin.flush()
    print("the bridge is open:", json.loads(p.stdout.readline())["result"]["serverInfo"], flush=True)
    print("the bridge ended with", p.wait(), "and this program goes on", flush=True)
    time.sleep(600)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
