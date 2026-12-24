"""A made-up ``api.cursor.com``, built from its documentation (public beta, read 2026-12-24):
https://docs.grok.com/build/agents-window/cloud-agent/api/endpoints. It answers in this process and opens no socket.

It is as strict as the page: only documented fields, a run has its own number, the same ``agentId`` twice is a 409.
"""

from __future__ import annotations

import email.message
import io
import json
import re
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

KEY = "made-up-company-key-for-tests"
RUN = "run-00000000-0000-0000-0000-000000000001"
CREATE_FIELDS = {"prompt", "model", "env", "repos", "workOnCurrentBranch", "autoCreatePR", "skipReviewerRequest", "envVars", "mcpServers", "customSubagents", "mode", "name", "agentId"}


class FakeCursor:
    """Stands in for ``connections._open``. ``lose`` drops the answer to the next start, after or before it took effect."""

    def __init__(self) -> None:
        self.seen: list[urllib.request.Request] = []
        self.agents: dict[str, dict[str, Any]] = {}
        self.run: dict[str, Any] = {"status": "CREATING"}
        self.refuse: tuple[int, str, dict[str, str]] | None = None
        self.lose = ""

    def starts(self) -> list[dict[str, Any]]:
        return [json.loads(r.data or b"{}") for r in self.seen if r.get_method() == "POST"]

    def _no(self, req: urllib.request.Request, code: int, why: str, headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
        said = email.message.Message()
        for name, value in (headers or {}).items():
            said[name] = value
        # The key is in the refusal on purpose: it must not come out again on our side.
        return urllib.error.HTTPError(req.full_url, code, why, said, io.BytesIO(json.dumps({"error": {"code": why, "message": f"{why} {KEY}"}}).encode()))

    def __call__(self, req: urllib.request.Request) -> tuple[dict[str, str], bytes]:
        self.seen.append(req)
        where = urlsplit(req.full_url)
        assert (where.scheme, where.netloc) == ("https", "api.cursor.com") and not where.query
        if req.get_header("Authorization") != f"Bearer {KEY}":
            raise self._no(req, 401, "unauthorized")
        if self.refuse and where.path != "/v1/me":
            raise self._no(req, *self.refuse)
        body = json.loads(req.data) if req.data else None
        return {}, json.dumps(self._answer(req, req.get_method(), where.path, body)).encode()

    def _answer(self, req: urllib.request.Request, method: str, path: str, body: Any) -> dict[str, Any]:
        if (method, path) == ("GET", "/v1/me"):
            return {}  # the page does not say what is in it, so nobody may rely on it
        if (method, path) == ("POST", "/v1/agents"):
            assert set(body) <= CREATE_FIELDS and body["prompt"]["text"] and all(r["url"].startswith("https://") for r in body["repos"])
            if self.lose == "before":
                raise TimeoutError
            agent_id = body["agentId"]
            assert re.fullmatch(r"bc-[0-9a-f-]{36}", agent_id)
            if agent_id in self.agents:
                raise self._no(req, 409, "agent_id_conflict")
            self.agents[agent_id] = {
                "id": agent_id, "name": body["prompt"]["text"][:100], "status": "ACTIVE", "env": {"type": "cloud"}, "repos": body["repos"], "workOnCurrentBranch": False,
                "autoCreatePR": body.get("autoCreatePR", False), "url": f"https://cursor.com/agents/{agent_id}", "latestRunId": RUN,
            }  # fmt: skip
            if self.lose == "after":
                raise TimeoutError
            return {"agent": self.agents[agent_id], "run": {"id": RUN, "agentId": agent_id, "status": "CREATING"}}
        found = re.fullmatch(r"/v1/agents/(bc-[^/]+)(?:/runs/([^/]+))?", path)
        if method != "GET" or not found or found[1] not in self.agents or (found[2] and found[2] != RUN):
            raise self._no(req, 404, "not_found")
        return {"id": RUN, "agentId": found[1], **self.run} if found[2] else self.agents[found[1]]
