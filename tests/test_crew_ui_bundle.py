"""The app for a slow line: packed, compressed, cached by name, later pages apart, and reads sent together.

Nothing of it may open a door: what one request may not read, the same request inside a pack may not read either.
"""

from __future__ import annotations

import gzip
import json
import re
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from CortexOS.crew import ui_bundle
from tests.test_crew_signin import (  # noqa: F401  (env is a fixture)
    UI,
    env,
    join,
    make,
    owner_of,
    visitor,
)

FIGURE = "918273.55"


class World:
    app: Any
    owner: TestClient
    viewer: TestClient
    account: str
    ui: Path


def ok(r: Any) -> Any:
    assert r.status_code < 300, f"{r.request.url}: {r.status_code} {r.text[:300]}"
    return r.json()


@pytest.fixture()
def world(env: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[World]:  # noqa: F811
    env.delenv("CREW_UI_PLAIN", raising=False)
    w = World()
    w.app = make(tmp_path)
    with TestClient(w.app):
        w.owner = owner_of(w.app)
        w.viewer = join(w.app, w.owner, "viewer", "Mei Tan")
        w.account = ok(w.owner.post("/crew/company/accounts", json={"name": "Axis", "about": "owes RM 918,273.55 " + "x" * 900}))["id"]
        ok(w.owner.post("/crew/company/deals", json={"title": "Contract", "account_id": w.account, "amount": FIGURE, "currency": "MYR", "stage": "quoted"}))
        yield w


def pack(c: TestClient, *paths: str) -> list[dict[str, Any]]:
    got = c.get("/crew/pack?" + urlencode([("p", p) for p in paths]))
    assert got.status_code == 200, got.text
    items = dict(json.loads(line) for line in got.text.splitlines())
    return [items[n] for n in range(len(paths))]


def assets(page: str) -> tuple[list[str], list[str]]:
    return re.findall(r'<script src="([^"]+)"', page), re.findall(r'<link rel="stylesheet" href="([^"]+)"', page)


def test_the_page_names_one_script_and_one_stylesheet_that_are_kept_for_good(world: World) -> None:
    page = world.owner.get("/app")
    scripts, styles = assets(page.text)
    assert len(scripts) == 1 and len(styles) == 1, (scripts, styles)
    assert page.headers["cache-control"] == "no-cache" and "script-src" not in page.headers["content-security-policy"]
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert world.owner.get("/app", headers={"if-none-match": page.headers["etag"]}).status_code == 304
    for address in [*scripts, *styles]:
        got = world.owner.get(address, headers={"accept-encoding": "gzip"})
        assert got.status_code == 200 and got.headers["content-encoding"] == "gzip", address
        assert "immutable" in got.headers["cache-control"]
    whole = world.owner.get(scripts[0]).text
    assert "const Co = (() =>" in whole and 'Co.page("today"' in whole and "out = () => { if (!leaving)" in whole  # signin-app.js, only when sign-in is on
    assert 'Co.page("tables"' not in whole and 'Co.page("stock"' not in whole, "a later page came with the first load"
    first = sum(len(gzip.compress(world.owner.get(a).content, 6)) for a in [*scripts, *styles])
    assert first < 300_000, first


def comments(text: str) -> list[tuple[int, int]]:
    """Where the comments of a script begin and end, read letter by letter: what looks like one inside a text or a pattern is none."""
    found, i, last, word = [], 0, "", ""
    deep: list[int] = []  # one number for each text in backticks that is open: how many brackets stand open in its ${ }
    inside = False  # in the words of a text in backticks
    while i < len(text):
        c, two = text[i], text[i : i + 2]
        if inside:
            if c == "`":
                inside, last = False, "`"
                deep.pop()
            elif two == "${":
                inside, last, i = False, "{", i + 1
                deep[-1] = 1
            i += 2 if c == "\\" else 1
            continue
        if two in ("/*", "//"):
            end = text.index("*/", i) + 2 if two == "/*" else (text + "\n").index("\n", i)
            found.append((i, end))
            i = end
            continue
        if c in "\"'" or (c == "/" and (last == "" or last in "(,=:[!&|?{};+-*%~^<>" or word in {"return", "typeof", "case", "of", "in"})):
            j, box = i + 1, False
            while box or text[j] != c:  # a / between [ and ] does not end a pattern
                box = c == "/" and (text[j] == "[" or (box and text[j] != "]"))
                j += 2 if text[j] == "\\" else 1
            i, last, word = j + 1, '"', ""
            continue
        if c == "`":
            inside = True
            deep.append(0)
        elif deep and c in "{}":
            deep[-1] += 1 if c == "{" else -1
            if not deep[-1]:
                inside = True
        if not c.isspace():
            word = (word if last and (last.isalnum() or last in "_$") and not text[i - 1].isspace() else "") + c if c.isalnum() or c in "_$" else ""
            last = c
        i += 1
    return found


def test_only_what_is_written_for_the_reader_is_left_out() -> None:
    """A comment that stands alone does not travel: a tenth of the first load. Nothing else is touched, and an error still names the right line."""
    seen = 0
    for path in sorted([*UI.glob("*.js"), *UI.glob("*.css")]):
        text = path.read_text(encoding="utf-8")
        out = ui_bundle.without_notes(text)
        assert [line for line in out.split("\n") if line.strip()] == [a for a, b in zip(text.split("\n"), out.split("\n"), strict=True) if b.strip()], path.name
        if path.suffix == ".js":
            real = set(comments(text))
            gone = {(m.start() + len(m[0]) - len(m[0].lstrip()), m.start() + len(m[0].rstrip())) for m in ui_bundle._NOTE.finditer(text)}
            assert gone <= real, (path.name, [text[a:b][:80] for a, b in sorted(gone - real)[:3]])
            seen += len(gone)
    assert seen > 500
    trap = "const a = `\n/* a text */\n`;\n/* a note */\n"
    assert [trap[a:b] for a, b in comments(trap)] == ["/* a note */"] and len(ui_bundle._NOTE.findall(trap)) == 2, "this is how a text would be lost"


def test_the_later_parts_are_named_in_the_page_and_served(world: World) -> None:
    note = re.search(r'<meta name="netie-lazy" content="([^"]*)"', world.owner.get("/app").text)
    assert note
    parts = json.loads(note[1].replace("&quot;", '"'))
    assert set(parts) == set(ui_bundle.PARTS)
    for name, part in parts.items():
        assert world.owner.get(part["js"]).status_code == 200, name
        assert set(part["needs"]) <= set(parts), name
    assert world.owner.get("/b-tables-0000000000000000.js").status_code == 404


def test_every_later_page_has_a_stand_in_with_its_own_name(world: World) -> None:
    stands = (UI / "co-lazy.js").read_text(encoding="utf-8")
    written = {"PAST": "past", "STAR": "north-star"}
    for part, (files, _) in ui_bundle.PARTS.items():
        for file in files:
            text = (UI / f"{file}.js").read_text(encoding="utf-8")
            for quoted, constant, title in re.findall(r'Co\.page\((?:"([\w-]+)"|(PAST|STAR)), \{ title: "([^"]+)"', text):
                name = quoted or written[constant]
                assert re.search(r'(?<![\w-])"?%s"?: \["%s", "%s"' % (name, part, title), stands), f"co-lazy.js needs {name}: [{part}, {title}]"


def test_an_updated_file_gets_a_new_name(world: World, tmp_path: Path) -> None:
    ui = tmp_path / "ui-copy"
    shutil.copytree(UI, ui)
    bundles = ui_bundle.Bundles(ui)
    before = bundles.current()
    with (ui / "co-tables.js").open("a", encoding="utf-8") as f:
        f.write("\n/* changed */\n")
    after = bundles.current()
    old, new = ({n for n in b.files if n.startswith("b-tables-")} for b in (before, after))
    assert old and new and old != new and before.etag != after.etag


def test_plain_serves_the_single_files(env: pytest.MonkeyPatch, tmp_path: Path) -> None:  # noqa: F811
    env.setenv("CREW_UI_PLAIN", "1")
    app = make(tmp_path)
    with TestClient(app):
        page = owner_of(app).get("/app").text
    assert '<script src="/co-tables.js"></script>' in page and "netie-lazy" not in page and "/signin-app.js" in page


def test_a_pack_is_the_same_answers(world: World) -> None:
    one, two = pack(world.owner, "/crew/company/accounts?limit=5", f"/crew/company/accounts/{world.account}")
    assert one["status"] == 200 and json.loads(one["body"]) == world.owner.get("/crew/company/accounts?limit=5").json()
    assert two["status"] == 200 and "application/json" in two["headers"]["content-type"]
    # why a page is shut stands in a header, and the page says it in its own words

    @world.app.get("/crew/company/shut-for-now")
    def shut_for_now() -> None:
        raise HTTPException(409, "Not now.", {"x-crew-why": "elsewhere"})

    world.app.router.routes.insert(0, world.app.router.routes.pop())
    alone, (shut,) = world.owner.get("/crew/company/shut-for-now"), pack(world.owner, "/crew/company/shut-for-now")
    assert (alone.status_code, alone.headers["x-crew-why"]) == (409, "elsewhere") == (shut["status"], shut["headers"].get("x-crew-why"))


def test_a_pack_opens_no_door(world: World) -> None:
    closed = ["/crew/company/deals", "/crew/activity", "/crew/data", "/crew/signin/people", f"/crew/company/accounts/{world.account}"]
    items = pack(world.viewer, *closed)
    for path, item in zip(closed[:4], items):
        assert item["status"] == 403, (path, item)
    assert FIGURE not in json.dumps(items) and "918,273" not in json.dumps(items)
    assert items[4]["status"] == 200 and "Axis" in items[4]["body"]
    assert visitor(world.app).get("/crew/pack?p=/crew/company/accounts").status_code == 401
    assert pack(world.owner, "/app", "/crew/pack?p=/crew/activity", "/crew/trail/events") == [{"alone": True}] * 3


def test_answers_are_compressed_and_a_trimmed_one_is_still_trimmed(world: World) -> None:
    path = f"/crew/company/accounts/{world.account}"
    for c in (world.owner, world.viewer):
        got = c.get(path, headers={"accept-encoding": "gzip"})
        assert got.status_code == 200 and got.headers.get("content-encoding") == "gzip"
    assert "918,273.55" in world.owner.get(path).text
    assert "918,273.55" not in world.viewer.get(path, headers={"accept-encoding": "gzip"}).text
    assert "content-encoding" not in world.owner.get(path, headers={"accept-encoding": "identity"}).headers


def test_a_slow_answer_does_not_hold_back_the_others(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Live on 25 Dec 2026: one slow figure kept Home and All tools empty for 3.7 seconds."""
    from tests.crew_joined import Joined

    app, other_is_here = Joined(tmp_path, monkeypatch, people=False), threading.Event()
    try:
        @app.app.get("/crew/company/slow-one")
        def slow() -> dict[str, bool]:
            return {"slow": other_is_here.wait(20)}  # it ends when the other answer has reached the browser, however slow this machine is

        app.app.router.routes.insert(0, app.app.router.routes.pop())
        seen = []
        with app.owner.stream("GET", "/crew/pack", params=[("p", "/crew/company/slow-one"), ("p", "/crew/company/workspace")], timeout=60) as got:
            assert got.headers["content-encoding"] == "gzip"
            for line in got.iter_lines():
                seen.append(json.loads(line))
                other_is_here.set()
        assert [n for n, *_ in seen] == [1, 0]
        assert '"slow":true' in json.dumps(seen[1]).replace(" ", "").replace("\\", "")
    finally:
        app.close()
