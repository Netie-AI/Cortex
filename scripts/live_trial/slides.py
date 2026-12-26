"""Inside the trial app: make a deck with the real deck maker, then open what came out.

Figures come from the small made-up DMS, so every number here is made up. The deck and its pictures are
left in /share to be looked at.
"""

from __future__ import annotations

import io
import json
import re
import time
import urllib.request
import zipfile
from pathlib import Path

APP = "http://127.0.0.1:8021"


def call(path: str, data: dict | None = None) -> bytes:
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(APP + path, data=body, headers={"Content-Type": "application/json", "Origin": APP})
    with urllib.request.urlopen(req, timeout=600) as got:
        return got.read()


def main() -> None:
    thread = json.loads(call("/crew/netie/threads", {}))["id"]
    start = time.monotonic()
    try:
        made = json.loads(call("/crew/outputs/deck", {"space_id": thread, "title": "Trial deck"}))
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"DECK FAILED {exc.code} {exc.read()[:600]!r}") from None
    file = made["file"]
    data = call(f"/crew/outputs/files/{file['id']}")
    Path("/share/trial.pptx").write_bytes(data)
    pack = zipfile.ZipFile(io.BytesIO(data))
    slides = sorted((n for n in pack.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[0]))
    print("DECK in", round(time.monotonic() - start), "s,", len(data), "bytes,", len(slides), "slides, private", file.get("private"), "checks", json.dumps(made.get("checks"))[:160])
    for i, name in enumerate(slides, 1):
        words = re.findall(r"<a:t>([^<]*)</a:t>", pack.read(name).decode("utf-8", "replace"))
        print("SLIDE", i, " | ".join(words)[:150])
    for n in range(len(slides)):
        try:
            picture = call(f"/crew/outputs/files/{file['id']}/picture?n={n}")
            Path(f"/share/slide{n + 1}.jpg").write_bytes(picture)
            print("PICTURE", n + 1, len(picture), "bytes")
        except urllib.error.HTTPError as exc:
            print("PICTURE", n + 1, "not made:", exc.code)


if __name__ == "__main__":
    main()
