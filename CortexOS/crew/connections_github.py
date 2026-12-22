"""What GitHub holds about a team's work, as four plain tables. Read only, standard library only.

``read`` is given one function that asks GitHub a path, so the same code reads the live service
(``connections.pull``) and files somebody already downloaded (``scripts/netie_first_client.py``).

GitHub's lists always carry the text of an issue. It is dropped here: only titles are kept, with
no email address. An address for a next page is never taken from a reply, only the fact that there
is one.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any
from urllib.parse import quote, urlencode

#: ``ask(table, path)`` -> (headers in lower case, the JSON body).
Ask = Callable[[str, str], tuple[Mapping[str, str], Any]]
TABLES = ("repositories", "issues", "pull_requests", "checks")
MAX_CALLS = 1500
MAX_ROWS = 50_000
TITLE_CHARS = 300
_REPO = re.compile(r"(?!\.{1,2}$)[A-Za-z0-9._-]{1,100}")
#: GitHub's own words. A cancelled run did not pass, and GitHub marks it as failed too.
_FAILED = {"failure", "timed_out", "action_required", "startup_failure", "cancelled", "stale"}
_SKIPPED = {"skipped", "neutral"}
#: Switched off, moved, or a repository with no commits: nothing to read, which is said in a note.
_NOT_THERE = {404, 409, 410, 422, 451}


class Refused(Exception):
    """GitHub refused one path. ``code`` is its HTTP code, and the text is safe to show."""

    def __init__(self, text: str, code: int) -> None:
        super().__init__(text)
        self.code = code


class _Full(Exception):
    """The call budget is used up."""


def author(user: Any) -> tuple[str, str]:
    """(name, person | bot | unknown). A bot is what GitHub calls one, or a name ending in [bot]."""
    if not isinstance(user, Mapping) or not user.get("login"):
        return "(deleted account)", "unknown"
    name = str(user["login"])
    return name, "bot" if user.get("type") == "Bot" or name.lower().endswith("[bot]") else "person"


def review_state(reviews: list[Any], by: str) -> str:
    """Where an open pull request stands. Each reviewer's last verdict counts, a comment is none."""
    last: dict[str, str] = {}
    commented = False
    for review in sorted((r for r in reviews if isinstance(r, Mapping)), key=lambda r: str(r.get("submitted_at") or "")):
        who, said = author(review.get("user"))[0], str(review.get("state") or "").upper()
        if who == by:
            continue
        if said in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            last[who] = said
        elif said == "COMMENTED":
            commented = True
    if "CHANGES_REQUESTED" in last.values():
        return "changes requested"
    if "APPROVED" in last.values():
        return "approved"
    return "commented" if commented else "no review yet"


def _names(items: Any, key: str) -> str:
    return ", ".join(str(i.get(key)) for i in items or [] if isinstance(i, Mapping) and i.get(key))


def _title(item: Mapping[str, Any]) -> str:
    return " ".join(str(item.get("title") or "").split())[:TITLE_CHARS]


def _tally(runs: list[Mapping[str, Any]]) -> dict[str, Any]:
    done = [str(r.get("conclusion") or "") for r in runs if r.get("status") == "completed"]
    failed, skipped = sum(d in _FAILED for d in done), sum(d in _SKIPPED for d in done)
    passed, running = sum(d == "success" for d in done), len(runs) - len(done)
    state = "failing" if failed else "running" if running else "passing" if passed else "no checks"
    return {"state": state, "checks": len(runs), "passed": passed, "failed": failed, "skipped": skipped, "running": running}


class _Reader:
    def __init__(self, owner: str, ask: Ask, read_on: str) -> None:
        self.owner, self.ask, self.read_on = owner, ask, read_on
        self.calls = 0
        self.notes: list[str] = []
        self.tables: dict[str, list[dict[str, Any]]] = {t: [] for t in TABLES}

    def _ask(self, table: str, path: str) -> tuple[Mapping[str, str], Any]:
        if self.calls >= MAX_CALLS:
            raise _Full
        self.calls += 1
        return self.ask(table, path)

    def _all(self, table: str, path: str, key: str = "", **query: Any) -> Iterator[Mapping[str, Any]]:
        """Every row over all pages. ``key`` is where a page keeps its rows when it is not a list."""
        page = 1
        while True:
            headers, body = self._ask(table, f"{path}?{urlencode({**query, 'per_page': 100, 'page': page})}")
            rows = body.get(key) if key and isinstance(body, dict) else body
            if not isinstance(rows, list):
                raise ValueError("not a list")
            yield from (r for r in rows if isinstance(r, Mapping))
            if not rows or not re.search(r'rel="next"', headers.get("link", "")):
                return
            page += 1

    def _keep(self, table: str, row: dict[str, Any]) -> None:
        if len(self.tables[table]) >= MAX_ROWS:
            raise _Full
        self.tables[table].append(row)

    def repositories(self) -> list[Mapping[str, Any]]:
        _, who = self._ask("repositories", f"/users/{self.owner}")
        if not isinstance(who, Mapping):
            raise ValueError("not an account")
        paths: list[tuple[str, dict[str, str]]] = [(f"/orgs/{self.owner}/repos", {"type": "all"})]
        if who.get("type") != "Organization":
            # A person's own list has the private ones, but it is the list of whoever made the key.
            paths = [("/user/repos", {"affiliation": "owner"}), (f"/users/{self.owner}/repos", {"type": "owner"})]
        found: dict[str, Mapping[str, Any]] = {}
        for path, query in paths:
            try:
                for repo in self._all("repositories", path, **query):
                    name, held = str(repo.get("name") or ""), repo.get("owner")
                    owner = str(held.get("login") or "") if isinstance(held, Mapping) else self.owner
                    if _REPO.fullmatch(name) and owner.lower() == self.owner.lower():
                        found.setdefault(name, repo)
            except Refused as exc:
                if path != "/user/repos" or exc.code not in {403, 404}:
                    raise
        return [found[n] for n in sorted(found, key=str.lower)]

    def repository(self, repo: Mapping[str, Any]) -> None:
        name, shelved = str(repo["name"]), bool(repo.get("archived"))
        self._keep("repositories", {
            "repository": name, "default_branch": repo.get("default_branch"), "private": bool(repo.get("private")),
            "archived": shelved, "language": repo.get("language"), "created_at": repo.get("created_at"),
            "last_push_at": repo.get("pushed_at"),
        })
        base = f"/repos/{self.owner}/{quote(name, safe='')}"
        for table, one in (("issues", self._issues), ("pull_requests", self._pulls), ("checks", self._checks)):
            try:
                one(name, base, repo, "archived" if shelved else "open")
            except Refused as exc:
                if exc.code not in _NOT_THERE:
                    raise
                self.notes.append(f"{table}: nothing could be read for {name}. It has none, or they are switched off.")

    def _issues(self, name: str, base: str, repo: Mapping[str, Any], still: str) -> None:
        for item in self._all("issues", f"{base}/issues", state="all", sort="created", direction="asc"):
            if "pull_request" in item:  # GitHub lists every pull request as an issue too
                continue
            who, kind = author(item.get("user"))
            self._keep("issues", {
                "repository": name, "number": item.get("number"), "title": _title(item),
                "state": "closed" if item.get("state") == "closed" else still, "closed_as": item.get("state_reason") if item.get("closed_at") else None,
                "created_at": item.get("created_at"), "closed_at": item.get("closed_at"), "author": who, "author_kind": kind,
                "assignees": _names(item.get("assignees"), "login"), "labels": _names(item.get("labels"), "name"), "read_on": self.read_on,
            })

    def _pulls(self, name: str, base: str, repo: Mapping[str, Any], still: str) -> None:
        for item in self._all("pull_requests", f"{base}/pulls", state="all", sort="created", direction="asc"):
            who, kind = author(item.get("user"))
            state = "merged" if item.get("merged_at") else "closed" if item.get("state") == "closed" else still
            review = ""
            if state == "open":  # one more call for each, so only where a review can still matter
                try:
                    review = review_state(list(self._all("pull_requests", f"{base}/pulls/{int(item['number'])}/reviews")), who)
                except Refused as exc:
                    if exc.code not in _NOT_THERE:
                        raise
                    review = "not known"  # "not read" sounded like nobody had looked at it
            self._keep("pull_requests", {
                "repository": name, "number": item.get("number"), "title": _title(item), "state": state, "draft": bool(item.get("draft")),
                "review_state": review, "created_at": item.get("created_at"), "merged_at": item.get("merged_at"), "closed_at": item.get("closed_at"),
                "author": who, "author_kind": kind, "read_on": self.read_on,
            })

    def _checks(self, name: str, base: str, repo: Mapping[str, Any], still: str) -> None:
        branch = str(repo.get("default_branch") or "")
        if not branch or still == "archived":
            return
        ref = quote(branch, safe="")
        try:
            runs = list(self._all("checks", f"{base}/commits/{ref}/check-runs", "check_runs"))
        except Refused as exc:
            if exc.code != 403:
                raise
            # A fine-grained key cannot be given the Checks right, so a private repository
            # answers through its Actions runs: the last run of each workflow on the newest commit.
            try:
                seen = list(self._ask("checks", f"{base}/actions/runs?{urlencode({'branch': branch, 'per_page': 100})}")[1]["workflow_runs"])
            except Refused as again:
                if again.code != 403:
                    raise
                self.notes.append(f"checks: this key may not read them for {name}. Give it read access to Actions.")
                self._keep("checks", {"repository": name, "branch": branch, "commit": None, **dict.fromkeys(_tally([])), "state": "not read", "read_on": self.read_on})
                return
            seen.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
            latest: dict[Any, Mapping[str, Any]] = {}
            for run in seen:
                if run.get("head_sha") == seen[0].get("head_sha"):
                    latest.setdefault(run.get("workflow_id"), run)
            runs = list(latest.values())
        commit = str(runs[0].get("head_sha") or "")[:10] if runs else None
        self._keep("checks", {"repository": name, "branch": branch, "commit": commit, **_tally(runs), "read_on": self.read_on})


def read(owner: str, ask: Ask, read_on: str) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """``({table: rows}, notes)`` for everything the key may see of ``owner``."""
    reader = _Reader(owner, ask, read_on)
    repos = reader.repositories()
    for done, repo in enumerate(repos):
        try:
            reader.repository(repo)
        except _Full:
            reader.notes.append(f"Stopped in {repo['name']} after {done} of {len(repos)} repositories, because there is too much to read at once.")
            break
    return reader.tables, reader.notes
