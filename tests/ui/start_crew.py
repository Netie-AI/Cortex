"""Launch Cortex Crew for UI tests. No provider, no engine, no vault.

Unsets provider key env names so a leftover shell secret cannot arm a hop.
Points OpenVault and the engine at a closed port. Scratch CREW_DATA_DIR.
Does not bind :8020 (R-0015). Default port is 18020.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Keys that would arm a live hop. Cleared, never printed.
_KEY_ENV = (
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
    "OPENAI_API_KEY",
    "CURSOR_API_KEY",
    "XAI_API_KEY",
    "GROQ_API_KEY",
    "GOOGLE_API_KEY",
    "CEREBRAS_API_KEY",
    "MISTRAL_API_KEY",
    "GMAIL_IMAP_USER",
    "GMAIL_APP_PASSWORD",
    "CREW_PROVIDER",
    "CREW_OPENAI_BASE_URL",
)

PORT = int(os.environ.get("CREW_PORT", "18020"))
HOST = os.environ.get("CREW_HOST", "127.0.0.1")


def _prepare() -> None:
    for name in _KEY_ENV:
        os.environ.pop(name, None)
    os.environ["CREW_OPENVAULT"] = "0"
    os.environ["CREW_LIVE_PROBES"] = "0"
    os.environ["CREW_ALLOW_OLLAMA"] = "0"
    os.environ["CREW_ENGINE_URL"] = os.environ.get("CREW_ENGINE_URL", "http://127.0.0.1:9")
    os.environ["CREW_OPENVAULT_URL"] = os.environ.get(
        "CREW_OPENVAULT_URL", "http://127.0.0.1:9"
    )
    os.environ["CREW_PORT"] = str(PORT)
    if not os.environ.get("CREW_DATA_DIR"):
        scratch = Path(tempfile.mkdtemp(prefix="crew-ui-"))
        os.environ["CREW_DATA_DIR"] = str(scratch)


def main() -> None:
    _prepare()
    import uvicorn

    from CortexOS.crew.server import create_app

    app = create_app()
    print(f"CREW_URL=http://{HOST}:{PORT}/", flush=True)
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
