"""The page "Films" in a real browser, on the made-up company. Skipped where there is no Chromium."""

from __future__ import annotations

import shutil
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import film_voice, outputs
from tests import crew_film_dev as dev
from tests.crew_whole import chromium

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not on this computer")


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    with chromium() as made:
        yield made


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    patch = pytest.MonkeyPatch()
    patch.setattr(outputs, "_CURRENT", None)
    for name, value in {"CREW_VOICE_DIR": str(tmp_path_factory.mktemp("none")), "CREW_VIDEO_WORKERS": "1", "CREW_TESSERACT": "0", "CREW_DECK_URL": "", "CREW_AUDIENCE": ""}.items():
        patch.setenv(name, value)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = dev.build_app(tmp_path_factory.mktemp("films"))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    app.state.base = f"http://127.0.0.1:{port}"
    yield app.state
    server.should_exit = True
    thread.join(5)
    patch.undo()


@pytest.fixture()
def tab(browser: Any, site: Any) -> Iterator[Any]:
    context = browser.new_context(viewport={"width": 1366, "height": 860})
    page = context.new_page()
    page.wrong = []
    page.on("pageerror", lambda e: page.wrong.append(str(e.stack)))
    yield page
    assert not [w for w in page.wrong if "co-film" in w]
    context.close()


def go(tab: Any, site: Any, to: str) -> None:
    tab.goto(f"{site.base}/app#/{to}")
    tab.reload()
    tab.wait_for_selector("#page h1")


def until(ask: Any, seconds: float = 15) -> None:
    end = time.monotonic() + seconds
    while not ask():
        assert time.monotonic() < end, "it did not happen"
        time.sleep(0.05)


def test_from_slides_to_a_written_film(tab: Any, site: Any) -> None:
    go(tab, site, "films/new")
    tab.wait_for_selector(".fm-slides button")
    assert tab.locator('.fm-slides button[aria-pressed="true"]').count() == 3
    assert "3 slides" in tab.inner_text(".fm-sum")
    tab.locator(".fm-slides button").nth(2).click()
    assert "2 slides" in tab.inner_text(".fm-sum")
    tab.get_by_role("radio", name="The number that surprises").click()
    tab.get_by_role("radio", name="Tall").click()
    tab.get_by_role("button", name="Write it").click()
    tab.wait_for_selector(".fm-row")
    assert tab.locator(".fm-row").count() == 4
    seen = site.world.films.list("")["items"][0]
    assert (seen["shape"], seen["story"], seen["state"]) == ("9:16", "number", "draft")
    assert "No voice is installed" in tab.inner_text(".fm-why")
    assert tab.locator(".fm-say").count() == 0, "nothing offers to read aloud"


def test_a_figure_that_is_not_on_the_slides_is_stopped_while_it_is_typed(tab: Any, site: Any) -> None:
    film_id = site.world.films.new({"deck": site.world.sales["id"], "story": "before_after"}, "person", "")
    go(tab, site, "films/" + film_id)
    before = tab.inner_text(".fm-clock b")
    line = tab.locator(".fm-words").first
    line.fill("Sales were 30% higher.")
    tab.wait_for_selector(".fm-wrong >> text=30 is not on your slides")
    assert tab.locator(".fm-make").is_disabled()
    line.fill("Sales were 25% higher, and that is the most we have ever seen in one year here.")
    until(lambda: tab.locator(".fm-wrong").count() == 0)
    until(lambda: tab.inner_text(".fm-clock b") != before)
    assert tab.evaluate("document.activeElement.classList.contains('fm-words')"), "the words stay in hand while they are saved"
    assert site.world.films.view(film_id, "")["scene"][0]["line"].startswith("Sales were 25% higher")


def test_words_typed_while_a_save_is_on_its_way_are_kept(tab: Any, site: Any) -> None:
    film_id = site.world.films.new({"deck": site.world.sales["id"], "story": "before_after"}, "person", "")
    go(tab, site, "films/" + film_id)
    tab.evaluate("window.f0 = window.fetch; window.fetch = async (u, o) => { if (o && o.method === 'PATCH') await new Promise((r) => setTimeout(r, 700)); return f0(u, o); }")
    line = tab.locator(".fm-words").first
    line.fill("Come")
    tab.wait_for_timeout(800)
    line.press_sequentially(" and see us today.", delay=40)
    until(lambda: site.world.films.view(film_id, "")["scene"][0]["line"] == "Come and see us today.")
    assert line.input_value() == "Come and see us today."


def test_scenes_move_with_the_keyboard_and_come_back_with_undo(tab: Any, site: Any) -> None:
    film_id = site.world.films.new({"deck": site.world.sales["id"], "story": "question"}, "person", "")
    lines = [s["line"] for s in site.world.films.view(film_id, "")["scene"]]
    go(tab, site, "films/" + film_id)
    tab.locator(".fm-words").nth(1).focus()
    tab.keyboard.press("Alt+ArrowDown")
    until(lambda: [s["line"] for s in site.world.films.view(film_id, "")["scene"]][1:3] == [lines[2], lines[1]])
    tab.get_by_role("button", name="More for scene 1").click()
    tab.get_by_role("menuitem", name="Take it out").click()
    until(lambda: len(site.world.films.view(film_id, "")["scene"]) == 4)
    tab.locator("#said button").click()
    until(lambda: len(site.world.films.view(film_id, "")["scene"]) == 5)


def test_drop_clips_make_the_film_and_read_the_check(tab: Any, site: Any, tmp_path: Path) -> None:
    clip = dev.clip(tmp_path / "van.mp4", dev._van, 2.0, (640, 640))
    go(tab, site, "films/new")
    tab.get_by_role("button", name="Your own clips").click()
    tab.get_by_role("radio", name="Square").click()
    with tab.expect_file_chooser() as chosen:
        tab.get_by_role("button", name="Choose files").click()
    chosen.value.set_files(str(clip))
    tab.get_by_role("button", name="Write it").click()
    tab.wait_for_selector(".fm-row", timeout=20000)
    film_id = tab.evaluate("location.hash").rsplit("/", 1)[1]
    while tab.locator(".fm-row").count() > 2:  # keep the clip and the last card
        n = tab.locator(".fm-row").count()
        tab.get_by_role("button", name=f"More for scene {n - 1}").click()
        tab.get_by_role("menuitem", name="Take it out").click()
        until(lambda n=n: tab.locator(".fm-row").count() == n - 1)
    tab.locator(".fm-words").first.fill("Look who is coming.")
    until(lambda: tab.locator(".fm-make").is_enabled())
    tab.locator(".fm-make").click()
    tab.wait_for_selector(".fm-doing")
    assert tab.locator(".fm-words").first.is_disabled()
    tab.wait_for_selector(".fm-check", timeout=90000)
    seen = site.world.films.view(film_id, "")
    assert seen["state"] == "done", seen["check"]
    top = tab.inner_text(".fm-check__top")
    good = sum(1 for x in seen["check"] if x["ok"])
    assert f"{good} of {len(seen['check'])}" in top and good < len(seen["check"]), "what nobody could read is not counted as good"
    assert "was not read" in tab.inner_text(".fm-check"), "and it is shown without opening the list"
    tab.locator(".fm-check__top").click()
    assert tab.locator(".fm-check li:visible").count() == len(seen["check"])
    assert tab.get_by_role("link", name="Download").get_attribute("href") == seen["file"]["url"]
    assert tab.evaluate("(async () => { const v = document.querySelector('.fm-frame video'); await new Promise((r) => v.readyState ? r() : v.addEventListener('loadedmetadata', r)); return v.duration; })()") == pytest.approx(seen["seconds"], abs=0.4)


def test_a_fault_stands_at_its_second_and_opens_there(tab: Any, site: Any) -> None:
    films = site.world.films
    film_id = films.new({"deck": site.world.sales["id"], "story": "before_after"}, "person", "")
    films._set(film_id, state="held")
    films._run(film_id, version=1, seconds=12, held=True, check=[{"key": "plays", "title": "It plays", "ok": True, "said": "Yes.", "at": None}, {"key": "private", "title": "No key", "ok": False, "said": "At 0:07.0 there is a key.", "at": 7.0}])
    go(tab, site, "films/" + film_id)
    assert "The check says no: 1 thing" in tab.inner_text(".fm-check__top")
    assert tab.locator(".fm-line__mark").count() == 1
    assert tab.locator(".fm-frame video").count() == 0, "a film with a key in it is not given out"
    assert tab.get_by_role("link", name="Download").count() == 0 and tab.get_by_role("button", name="Put it in a mail draft").count() == 0
    assert tab.get_by_role("button", name="It is meant so").count() == 0
    tab.get_by_role("button", name="Look", exact=True).click()
    starts = [s["starts"] for s in films.view(film_id, "")["scene"]]
    want = max(i for i, s in enumerate(starts) if s <= 7.1)
    until(lambda: "is-cur" in (tab.locator(".fm-row").nth(want).get_attribute("class") or ""))


@pytest.mark.parametrize("size", [(390, 844), (1366, 860), (1920, 1080)])
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_nothing_runs_out_of_the_page(browser: Any, site: Any, size: tuple[int, int], scheme: str) -> None:
    films = site.world.films
    long = films.new({"deck": site.world.sales["id"], "story": "question", "title": "A film with a very long name that somebody typed on a Friday evening without thinking"}, "person", "")
    context = browser.new_context(viewport={"width": size[0], "height": size[1]}, color_scheme=scheme)
    tab = context.new_page()
    for to in ("films", "films/new", "films/" + long):
        go(tab, site, to)
        tab.wait_for_timeout(300)
        assert tab.evaluate("(() => { const p = document.getElementById('page'); return p.scrollWidth - p.clientWidth; })()") <= 0, to
        out = tab.evaluate("[...document.querySelectorAll('#page .btn, #page .fm-words, #page .fm-in, #page h1, #page .fm-set')].filter((e) => e.offsetParent).filter((e) => { const r = e.getBoundingClientRect(); return r.right > innerWidth + 1 || r.left < -1; }).map((e) => e.className)")
        assert out == [], to
        nameless = tab.evaluate("[...document.querySelectorAll('#page button, #page input, #page textarea, #page select')].filter((e) => e.offsetParent && !(e.innerText || e.getAttribute('aria-label') || e.labels?.length || e.title)).map((e) => e.outerHTML.slice(0, 120))")
        assert nameless == [], to
    context.close()


def test_an_empty_shelf_says_how_to_begin(browser: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site: Any) -> None:
    context = browser.new_context(viewport={"width": 1366, "height": 860})
    tab = context.new_page()
    tab.route("**/crew/film?*", lambda r: r.fulfill(json={"items": [], "total": 0, "voices": film_voice.state(tmp_path), "can_draw": "", "many": False}))
    go(tab, site, "films")
    assert "No films yet" in tab.inner_text("#page") and tab.locator("#page .blank a").count() == 1
    context.close()


def test_the_week_is_kept(tab: Any, site: Any) -> None:
    go(tab, site, "films")
    tab.get_by_role("button", name="One each weekday").click()
    tab.get_by_role("switch", name="A draft every Tuesday").check()
    tab.get_by_label("What Tuesday is about").fill("What sells")
    tab.get_by_role("button", name="Save").click()
    until(lambda: site.world.films.series()[1]["on"])
    assert site.world.films.series()[1]["theme"] == "What sells" and not site.world.films.series()[0]["on"]


def test_a_voice_is_heard_under_the_rules_of_the_real_page(tab: Any, site: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The sound is made up here. What is tested is that the page may play it: the app allows sound only from its own address."""
    import subprocess

    wav = tmp_path / "say.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=440:d=2", str(wav)], check=True)
    policy = (Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "server.py").read_text(encoding="utf-8")
    assert "media-src" not in policy
    made = {"ready": True, "why": "", "how": "", "voices": [{"id": "af_heart", "name": "Heart", "about": "a woman"}], "languages": ["en"]}
    monkeypatch.setattr(film_voice, "state", lambda _w=None: made)
    monkeypatch.setattr(film_voice, "read", lambda *_a, **_k: {"sounds": "a", "words": [], "guessed": []})
    monkeypatch.setattr(type(site.world.films), "hear", lambda *_a: wav)
    film_id = site.world.films.new({"deck": site.world.sales["id"], "story": "before_after"}, "person", "")
    refused: list[str] = []
    tab.on("console", lambda m: refused.append(m.text) if "Content Security Policy" in m.text else None)
    go(tab, site, "films/" + film_id)
    tab.get_by_role("button", name="Hear scene 1").click()
    tab.wait_for_selector(".fm-say.is-on")
    until(lambda: tab.locator(".fm-say.is-on").count() == 0, 10)
    assert refused == []


def test_the_name_in_the_top_bar_never_lies_over_a_button() -> None:
    css = (Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui" / "app.css").read_text(encoding="utf-8")
    assert css.index(".bar > .bar__name { pointer-events: none; }") > css.index(".bar > *, .bar.is-over { pointer-events: auto; }")
