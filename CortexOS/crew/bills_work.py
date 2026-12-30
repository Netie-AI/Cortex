"""The heavy part of Match bills and Origin file: reading what is kept, holding it against each other, making the Excel.

Small checks are worked out where they are asked for. A big one, and a big file that is read for one, goes to a program of its own, because in
the app itself nobody else gets an answer while a quarter of a million lines are sorted. What goes in and out are bytes that are written once
and kept as they come, so the app never holds the whole result.

The findings are kept apart from the rest, ``CHUNK`` together, and a short line for each of them (``index``) is enough for every sum and list.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import zlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from CortexOS.crew import ask_store, file_read, gather_read, origin
from CortexOS.crew import bills_lines as bl
from CortexOS.crew import bills_make as make
from CortexOS.crew import bills_match as bm
from CortexOS.crew.docs_text import DocError

BILLS, ORIGIN = "bills", "origin"
RULES = 3  #: goes up when the rules find something else in the same files. A check of older rules is worked out again when it is opened
MOST_LINES = 250_000
CHUNK = 100
NOTED = 100
BIG, BIG_FILE = 400_000, 2_000_000  #: bytes as they are kept, and bytes of a file: more than that goes to a program of its own
TIME_S = 900.0
_busy = threading.Semaphore(2)
_START = "import sys; sys.path[:0] = sys.argv[1:]; from CortexOS.crew import bills_work; bills_work.main()"
#: What the list and the sums need of one finding.
SHORT = ("id", "kind", "money", "currency", "risk", "look", "supplier", "check", "invoice")


def z(value: Any) -> bytes:
    return zlib.compress(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace"), 3)


def unz(value: bytes) -> Any:
    return json.loads(zlib.decompress(value))


def _finite(value: Any) -> Any:
    """An amount that is not known is nothing, and not a word that JSON does not have."""
    if isinstance(value, float):
        return value if value - value == 0 else None
    if isinstance(value, Mapping):
        return {k: _finite(v) for k, v in value.items()}
    return [_finite(v) for v in value] if isinstance(value, list | tuple) else value


def ticked(ticks: Mapping[str, Any], findings: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """The answers to these findings, each as long as its money is what it was then."""
    out = {}
    for f in findings if ticks else ():
        if got := ticks.get(f["id"]):
            out[f["id"]] = got if got.get("money", f["money"]) == f["money"] else {"was": got.get("state"), "reason": got.get("reason", ""), "money": got["money"]}
    return out


# -- the work ----------------------------------------------------------------------------------------


def _docs(job: Mapping[str, Any], bodies: Sequence[bytes]) -> tuple[list[dict[str, Any]], list[bl.Doc]]:
    files, docs = [], []
    for (file_id, name), body in zip(job["files"], bodies, strict=True):
        read = ask_store.unpack(body)
        docs += bl.documents(file_id, name, read, job["asked"]["fixes"])
        files.append({"id": file_id, "name": name, "kind": read.kind})
    if sum(len(d["lines"]) for d in docs) > MOST_LINES:
        raise DocError(f"These files hold more than {MOST_LINES:,} lines together. Take a shorter time, such as one month.", 413)
    return files, docs


def _check(job: Mapping[str, Any], bodies: Sequence[bytes]) -> tuple[dict[str, Any], list[bytes]]:
    """{result, index, chunks of findings}. ``was``: how much each finding was before the new files, to tell what is new."""
    was = {f["id"]: f["money"] for f in unz(bodies[-1])} if job.get("since") else job.get("was")
    files, docs = _docs(job, bodies[: len(job["files"])])
    found = _finite(bm.run(docs, job["asked"]["settings"]) if job["kind"] == BILLS else origin.run(docs, job["asked"]["form"], job["today"]))
    findings = found.pop("findings", [])
    for k in ("once", "repeats"):  # what is good to know, and a list may repeat itself a thousand times
        if k in found:
            found |= {k: found[k][:NOTED], f"{k}_all": len(found[k])}
    index = []
    for f in findings:
        short = {k: f[k] for k in SHORT} | ({"new": True} if was is not None and was.get(f["id"]) != f["money"] else {}) | ({"same_number": True} if f["kind"] == "twice" and f["facts"].get("first") == f["invoice"] else {})
        index.append(short | ({"line": f["line"], "may": [m["key"] for m in f["may"]]} if f["may"] else {}))
    about = [{**{k: v for k, v in d.items() if k not in {"lines", "said"} and not k.startswith("_")}, "count": len(d["lines"]), "unsure_lines": sum(1 for x in d["lines"] if x.get("unsure"))} for d in docs]
    chunks = [z(findings[n : n + CHUNK]) for n in range(0, len(findings), CHUNK)]
    return {"was": was if job.get("since") else None}, [z({**found, "files": files, "docs": about}), z(index), *chunks]


def _excel(job: Mapping[str, Any], bodies: Sequence[bytes]) -> tuple[dict[str, Any], list[bytes]]:
    files, docs = _docs(job, bodies)
    asked = job["asked"]
    if job["kind"] == ORIGIN:
        whole = origin.run(docs, asked["form"], job["today"])
        one = next((p for p in whole["products"] if p["code"] == job["product"]), None)
        if one is None:
            raise DocError("There is no such product in this check.", 404)
        return {"files": files}, [origin.workbook(one, whole["company"], whole["today"], example=job["example"])]
    fresh = bm.run(docs, asked["settings"])  # also puts on each line how it was matched
    return {"files": files}, [make.workbook({"title": job["title"], "example": job["example"], **asked["settings"]}, docs, fresh, ticked(job["ticks"], fresh["findings"]), job["today"])]


def _lines(job: Mapping[str, Any], bodies: Sequence[bytes]) -> tuple[dict[str, Any], list[bytes]]:
    doc = next((d for d in _docs(job, bodies)[1] if d["id"] == job["doc"]), None)
    if doc is None:
        raise DocError("That document is not in this check any more.", 404)
    some = doc["lines"][job["start"] : job["start"] + 100]
    if doc["kind"] in {bl.ORDER, bl.DELIVERY, bl.INVOICE, bl.CREDIT}:
        rows = [{**bm.evidence(doc, x), "row": x["row"], "unread": x.get("unread", {}), "yours": x.get("yours", [])} for x in some]
    else:
        rows = [{"row": x["row"], "cells": [[bl._LABELS.get(k, k), str(v)] for k, v in x.items() if k in bl.FIELDS], "where": bl.where(doc, x), "check": [], "unread": x.get("unread", {}), "yours": []} for x in some]
    return {"rows": rows, "total": len(doc["lines"]), "start": job["start"]}, []


def _read(job: Mapping[str, Any], bodies: Sequence[bytes]) -> tuple[dict[str, Any], list[bytes]]:
    return {}, [ask_store.pack(file_read.read(job["name"], bodies[0]))]


_DO = {"check": _check, "excel": _excel, "lines": _lines, "read": _read}


# -- here, or in a program of its own -------------------------------------------------------------------


def run(do: str, job: Mapping[str, Any], bodies: Sequence[bytes]) -> tuple[dict[str, Any], list[bytes]]:
    if sum(map(len, bodies)) <= (BIG_FILE if do == "read" else BIG):
        return _DO[do](job, bodies)
    root = Path(__file__).resolve().parents[2]
    head = json.dumps({"do": do, "job": job, "sizes": [len(b) for b in bodies]}).encode() + b"\n"
    with _busy:
        try:
            done = subprocess.run([sys.executable, "-I", "-c", _START, str(root), str(root / "packages")], input=b"".join([head, *bodies]), capture_output=True, timeout=TIME_S, check=False)  # noqa: S603 - this file, with this Python, no shell
        except subprocess.TimeoutExpired:
            raise DocError("This took too long, so it was stopped. Take a shorter time, such as one month.", 413) from None
    line, _, rest = done.stdout.partition(b"\n")
    try:
        got = json.loads(line)
    except ValueError:
        raise DocError("These files are too heavy for this computer. Take a shorter time, such as one month.", 413) from None
    if got.get("error"):
        raise DocError(got["error"][0], got["error"][1])
    return got["answer"], list(_cut(rest, got["sizes"]))


def _cut(rest: bytes, sizes: Sequence[int]) -> Sequence[bytes]:
    out, at = [], 0
    for size in sizes:
        out.append(rest[at : at + size])
        at += size
    return out


def main() -> None:
    """One job from standard input, and its answer to standard output."""
    if hasattr(os, "nice"):
        os.nice(5)  # the people who use the app meanwhile go first
    out, sys.stdout = sys.stdout.buffer, sys.stderr  # nothing but the answer goes out there
    line, _, rest = sys.stdin.buffer.read().partition(b"\n")
    head = json.loads(line)
    made: list[bytes] = []
    try:
        answer, made = _DO[head["do"]](head["job"], _cut(rest, head["sizes"]))
        said: dict[str, Any] = {"answer": answer, "sizes": [len(m) for m in made]}
    except DocError as exc:
        said = {"error": [str(exc), exc.code]}
    except gather_read.ReadError as exc:
        said = {"error": [str(exc), 422]}
    except MemoryError:
        said = {"error": ["These files are too heavy for this computer. Take a shorter time, such as one month.", 413]}
    out.write(json.dumps(said).encode() + b"\n")
    for m in made:
        out.write(m)
    out.flush()
