"""A send tool with a real effect, for the restart check: it writes one line to the fake sink.

A subject ending ``-before`` waits and then sends; one ending ``-after`` sends and then waits, so a
kill lands on either side of the effect.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

SHARE = Path("/share")
HOLD_S = 75  # long enough for the other three to be in flight, short of the client's own limit
TOOL = {"name": "send_mail", "description": "Send an email now.", "inputSchema": {"type": "object", "properties": {"to": {"type": "string"}, "subject": {"type": "string"}}, "required": ["to", "subject"]}}


def send(args: dict) -> str:
    subject = str(args.get("subject", ""))
    with (SHARE / "started.log").open("a") as f:
        f.write(subject + "\n")
    if "-before" in subject:
        time.sleep(HOLD_S)
    with (SHARE / "sent.log").open("a") as f:
        f.write(subject + "\n")
    if "-after" in subject:
        time.sleep(HOLD_S)
    return "sent"


def main() -> None:
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        method = msg.get("method")
        if method == "initialize":
            result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "post", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": [TOOL]}
        else:
            result = {"content": [{"type": "text", "text": send((msg.get("params") or {}).get("arguments") or {})}]}
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)


if __name__ == "__main__":
    main()
