"""Say yes to the app at the vault, for a vault in a container, whose own page no browser can open.

The Vault page of the app shows a code. Give it here, on the computer where the containers run::

    docker compose -f compose.app.yml exec -T vault python - CODE < scripts/app/vault_yes.py

It does what the Approve button on OpenVault's page does: it runs beside OpenVault, reads the admin token that
OpenVault keeps for the person who looks after it, and answers the one request that the code belongs to.
It prints no secret. Standard library only, because it runs in OpenVault's image.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:" + (os.environ.get("OPENVAULT_API_PORT") or "5000")


def ask(path: str, body: dict[str, object] | None = None, token: str = "") -> dict[str, object]:
    headers = {"content-type": "application/json"} | ({"X-OpenVault-Admin": token} if token else {})
    data = None if body is None else json.dumps(body).encode()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(urllib.request.Request(BASE + path, data=data, headers=headers), timeout=10) as reply:
        return json.loads(reply.read())


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("Give the code that the Vault page of the app shows.", file=sys.stderr)
        return 2
    home = os.environ.get("OPENVAULT_ADMIN_TOKEN_PATH") or str(Path(os.environ.get("OPENVAULT_HOME") or "~/.openvault") / "admin_token")
    try:
        token = Path(home).expanduser().read_text(encoding="utf-8").strip()
        waiting = [g for g in ask("/api/local/grants").get("grants") or [] if isinstance(g, dict) and g.get("scope") == "vault"]
        for grant in waiting:
            try:
                ask(f"/api/vault/box/join/{grant['grant_id']}", {"user_code": argv[0], "approve": True}, token)
            except urllib.error.HTTPError as exc:
                if exc.code != 403 or len(waiting) == 1:
                    raise
                continue  # the code of another request
            print("Yes was said. The Vault page of the app goes on by itself.")
            return 0
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            print("That is not the code of the request that waits. Ask again on the Vault page.", file=sys.stderr)
        else:
            print(f"OpenVault did not accept it (code {exc.code}). It may be too old for the Vault page.", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"OpenVault could not be reached here ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print("No app is asking now. Press Join on the Vault page of the app first.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
