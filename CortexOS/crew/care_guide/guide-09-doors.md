# Let an assistant look

There are two doors, shut until the owner opens them on the Care page. Each has its own code, and one code never opens the other.

| Door | For | It can | It cannot |
|---|---|---|---|
| support | Our engineer's Claude, Grok or other MCP program | Read health, faults, versions, names of settings and this guide, run a check, file a proposal | See customers, messages, files, keys or values. Change anything |
| data | The company's own assistant | Ask about figures, customers, people, deals, tasks and projects | Change anything. See keys, messages or long notes |

**What goes through the data door goes to the AI company behind that assistant.** The owner must say that they understand this
before it opens.

1. The owner opens Care, presses **Let Netie support look**, and sends you the code privately. It is shown once, ends by
   itself after a day, and ends at once when the owner presses stop.
2. Connect. For Claude Code:

       claude mcp add netie-support -e NETIE_CARE_CODE=<the code> -- python -m CortexOS.crew.care_mcp --profile support --url http://127.0.0.1:8021

   For any other MCP program over stdio, the same in its settings file:

       {"mcpServers": {"netie-support": {
         "command": "python",
         "args": ["-m", "CortexOS.crew.care_mcp", "--profile", "support", "--url", "http://127.0.0.1:8021"],
         "env": {"NETIE_CARE_CODE": "<the code>"}}}}

3. Ask it: "Look at the health and the newest faults, and say where the bug is."

Use the Python that has Cortex installed. On a laptop without it, copy the one file `CortexOS/crew/care_mcp.py` and use
`python care_mcp.py` in place of `python -m CortexOS.crew.care_mcp`. It needs only Python 3.11.

From another computer, sign-in must be on. The address must be https or a Tailscale one, because over plain http others could read
the code. With sign-in off, come in with ssh and make a tunnel: `ssh -L 8021:127.0.0.1:8021 <server>`.

Afterwards: `claude mcp remove netie-support`, and the owner shuts the door.

A proposal is a text and, if you like, a patch. The owner reads it and says yes or no. Nothing in Netie can apply it. The fix goes
the normal way: a test, a review, a new version, an update.

Every call, and every wrong code, is a line in Activity. If that line cannot be written, nothing is given out.
