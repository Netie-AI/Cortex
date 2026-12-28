"""Apps in a real browser: from a sentence to a page a colleague opens, the look before it ships, and the pages themselves.

Skipped where there is no Chromium.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import (
    apps,
    apps_check,
    apps_data,
    apps_formula,
    apps_look,
    apps_make,
    apps_spec,
    company,
    outputs,
    signin,
)
from CortexOS.crew.netie_brain import Person
from tests import crew_apps_dev
from tests.test_crew_apps_locked import house  # noqa: F401 - fixture
from tests.test_crew_docs_ui import browser  # noqa: F401 - fixture

ME = Person("person", "person")
OVER = """[...document.querySelectorAll('#page *')].filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.right > innerWidth + 1 && !e.closest('.ap-screen'); }).map((e) => e.className + ' ' + Math.round(e.getBoundingClientRect().right)).slice(0, 5)"""


def tab_of(browser: Any, house: Any, who: str, width: int = 1366, height: int = 850) -> Any:  # noqa: F811
    context = browser.new_context(viewport={"width": width, "height": height})
    context.add_cookies([{"name": signin.COOKIE, "value": house.state.cookies[who], "url": house.state.base, "httpOnly": True, "sameSite": "Strict"}])
    tab = context.new_page()
    tab.wrong = []
    tab.on("pageerror", lambda e: tab.wrong.append(str(e)))
    return tab


def drawn(browser: Any, spec: dict[str, Any], *, width: int = 1280, colours: list[str] | None = None, by: Any = None) -> Any:  # noqa: F811
    """A page as it goes out, with the header it goes out with."""
    given = apps_spec.Given(by or apps_data.Sources())
    plan, wrong = apps_spec.tidy(spec, given)
    assert wrong == []
    page, wrong = apps_spec.freeze(plan, given.sources)
    assert wrong == []
    data, csp = apps_look.build({**page, "brand": {"name": "Tembusu Cold (made up)", "colors": colours or ["#0F6B5C"], "logo": ""}})
    tab = browser.new_page(viewport={"width": width, "height": 860})
    tab.wrong = []
    tab.on("pageerror", lambda e: tab.wrong.append(str(e)))
    tab.on("console", lambda m: tab.wrong.append(m.text) if m.type == "error" else None)
    tab.route("**/*", lambda r: r.fulfill(status=200, headers={"content-type": "text/html; charset=utf-8", "content-security-policy": csp}, body=data))
    tab.goto("http://page.test/")
    return tab


def test_from_a_sentence_to_a_page_a_colleague_opens(browser: Any, house: Any) -> None:  # noqa: F811
    crew_apps_dev.tables()
    outputs.current().set_brand("Tembusu Cold (made up)", ["#0F6B5C"])
    tab = tab_of(browser, house, "ann")
    tab.goto(f"{house.state.base}/app#/apps")
    tab.fill("[data-k=ask]", "a page where my buyer sees what runs low")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".ap-ship")
    # The draft is there at once, and the look runs by itself.
    tab.frame_locator(".ap-screen iframe").locator("h1").wait_for()
    assert tab.frame_locator(".ap-screen iframe").locator("h1").inner_text() == "What runs low"
    tab.wait_for_selector(".ap-check summary[data-ok=true]", timeout=60_000)
    assert "Nobody can open it yet" in tab.inner_text(".ap-lead")
    tab.click("text=Ship version 1")
    tab.wait_for_selector("text=Version 1 is live at")
    address = tab.get_attribute(".ap-lead a", "href")
    ben = tab_of(browser, house, "ben")
    ben.goto(house.state.base + address)
    assert ben.inner_text("h1") == "What runs low"
    # A change by words, then a second version, and back.
    tab.fill("[data-k=change]", "call it Orders for this week")
    tab.keyboard.press("Enter")
    tab.wait_for_selector('.ap-diff >> text=The title is now "Orders for this week"')
    ben.reload()
    assert ben.inner_text("h1") == "What runs low"
    tab.wait_for_selector(".ap-go:not([disabled])", timeout=60_000)
    tab.click("text=Ship version 2")
    tab.wait_for_selector("text=Version 2 is live at")
    ben.reload()
    assert ben.inner_text("h1") == "Orders for this week"
    tab.click("text=Back to this")
    tab.wait_for_selector("text=Version 1 is live at")
    ben.reload()
    assert ben.inner_text("h1") == "What runs low"
    # Only me: for Ben it never was.
    tab.click("text=Only me")
    tab.wait_for_selector("text=Only you can open it now")
    ben.reload()
    assert "No page here" in ben.inner_text("body")
    assert tab.wrong == [] and ben.wrong == []
    tab.context.close()
    ben.context.close()


def test_what_stops_it_is_shown_and_can_be_waved_through_where_a_person_may(browser: Any, house: Any) -> None:  # noqa: F811
    page = {"index.html": b"<!doctype html><title>Wide one</title><p style='width:1400px'>This line is much too wide for a phone</p><script src='gone.js'></script>"}
    who = next(p for p in house.state.people.people() if p["name"].startswith("Ann"))
    app_id = apps_make.current().drop(list(page.items()), Person(who["id"], who["name"], "member"))["id"]
    tab = tab_of(browser, house, "ann")
    tab.goto(f"{house.state.base}/app#/apps/{app_id}")
    tab.wait_for_selector("text=2 things to put right first", timeout=60_000)
    assert "gone.js" in tab.inner_text(".ap-check") and tab.is_disabled(".ap-go")
    for _ in range(2):
        tab.click(".ap-check li:has(input:not(:checked)) label")
    tab.click("text=Ship version 1")
    tab.wait_for_selector("text=Version 1 is live at", timeout=60_000)
    assert apps.current().view(app_id, Person(who["id"], who["name"]))["versions"][0]["accepted"] == ["opens", "phone"]
    tab.context.close()


@pytest.mark.parametrize(("width", "height"), [(1366, 650), (390, 844), (1920, 1080)])
@pytest.mark.parametrize("many", [0, 5, 499])
def test_nothing_runs_out_of_the_screen(browser: Any, house: Any, width: int, height: int, many: int) -> None:  # noqa: F811
    if many:
        crew_apps_dev.seed(many if many > 5 else 0)
        with apps.current()._write() as db:
            db.execute("UPDATE apps SET audience = 'company'")
            db.execute("UPDATE apps SET title = ? WHERE link LIKE 'price-calc%'", ("Donaudampfschifffahrtsgesellschaftskapitaensmuetzenabzeichenverordnungen" * 1,))
    tab = tab_of(browser, house, "ben", width, height)
    tab.goto(f"{house.state.base}/app#/apps")
    tab.wait_for_selector(".ap-ask")
    tab.wait_for_timeout(400)
    assert tab.evaluate(OVER) == []
    if many == 5:
        first = apps.current().listing(ME)["items"][-1]["id"]
        for page in [i["id"] for i in apps.current().listing(ME)["items"]] or [first]:
            tab.goto(f"{house.state.base}/app#/apps/{page}")
            tab.wait_for_selector(".ap-ship")
            tab.wait_for_timeout(300)
            assert tab.evaluate(OVER) == [], page
    assert tab.wrong == []
    tab.context.close()


def test_the_look_finds_what_is_wrong(house: Any) -> None:  # noqa: F811
    if why := crew_apps_dev.can_look():
        pytest.skip(why)

    def lines(files: dict[str, bytes]) -> dict[str, Any]:
        app_id = apps_make.current().drop(list(files.items()), ME)["id"]
        return {x["key"]: x for x in apps.current().check(apps.current().draft(app_id))["lines"]}

    head = b"<!doctype html><meta name=viewport content='width=device-width'><title>x</title>"
    fine = lines({"index.html": head + b"<h1>Hello</h1><script>localStorage</script>"[:14]})
    assert fine["opens"]["ok"] and fine["phone"]["ok"] and fine["outside"]["ok"] and fine["secret"]["ok"] and fine["figures"]["ok"] is None
    broken = lines({"index.html": head + b"<h1>Hello</h1><script src='a.js'></script>", "a.js": b"var a = 1;\n\nnothere();"})
    assert broken["opens"]["ok"] is False and broken["opens"]["where"] == ["a.js, line 3"]
    assert "nothing is on it" in lines({"index.html": head})["opens"]["said"]
    assert "without an end" in lines({"index.html": head + b"<p>x</p><script>for(;;);</script>"})["opens"]["said"]
    assert lines({"index.html": head + b"<p style='font-size:8px'>" + b"small words that nobody can read " * 5 + b"</p>"})["phone"]["ok"] is False
    assert "fits a phone" in lines({"index.html": b"<!doctype html><title>x</title><p>hello</p>"})["phone"]["said"]
    outside = lines({"index.html": head + b"<h1>Hello</h1><script>const i = new Image(); i.src = 'https:' + '//track' + 'er.example/x.png'</script>"})
    assert outside["outside"]["ok"] is False and "tracker.example" in outside["outside"]["said"] and outside["outside"]["may"]
    leaves = lines({"index.html": head + b"<h1>Hello</h1><script>setTimeout(() => { location.href = 'https:' + '//else' + 'where.example/' }, 50)</script>"})
    assert leaves["outside"]["ok"] is False and not leaves["outside"]["may"]
    late = lines({"index.html": head + b"<h1 id=h>x</h1><script>h.textContent = ['http:', '', '192.168' + '.7.20', ''].join('/')</script>"})
    assert late["secret"]["ok"] is False and not late["secret"]["may"]


def test_a_figure_that_is_not_in_the_data_is_seen(house: Any) -> None:  # noqa: F811
    """The finished page is read back. A drawing fault that shows another number would be found here."""
    if why := crew_apps_dev.can_look():
        pytest.skip(why)
    crew_apps_dev.tables()
    app_id = apps_make.configure(view=lambda: crew_apps_dev.FIGURES).make("", ME, start="month")["id"]
    store, body = apps.current(), apps.current().draft(app_id)
    assert next(x for x in store.check(body)["lines"] if x["key"] == "figures")["ok"] is True
    page = json.loads(store.file(body["page"]).read_text())
    wrong = store.file(body["files"][0]["sha"]).read_bytes().replace(b'"value":"203950.4"', b'"value":"303950.4"')
    files = [{**body["files"][0], "sha": store.keep(wrong), "size": len(wrong)}]
    got = next(x for x in store.check({**body, "files": files, "hash": apps.listed(files, "index.html")})["lines"] if x["key"] == "figures")
    assert page["parts"] and got["ok"] is False and "303,950" in got["said"]


SUMS = [
    "[Pieces] * [Price]", "[Pieces] / 3", "round([Pieces] * [Price] * (1 - 7.5%), 2)", "roundup([Pieces] / 40)", "rounddown(0 - [Price])", "roundup(0 - [Price])", "if([Pieces] >= 10, [Price] * 0.9, [Price])",
    "max([Pieces], [Price], 5) - min([Pieces], 4)", "average([Pieces], [Price], 1)", "if(and([Member], not([Pieces] < 2)), 1, 0)", "[Pieces] * [Pieces] * [Pieces] * 1234567.891", "0.1 + 0.2", "1 / 7 * 7", "[Item].[Rate] * [Pieces]", 'if([Item].[Kind] = "cold", 2, 1)',
]  # fmt: skip


def test_the_page_and_the_server_work_out_the_same(browser: Any) -> None:  # noqa: F811
    own = {"r": {"name": "Rates", "columns": [{"name": "Item", "kind": "text"}, {"name": "Rate", "kind": "num"}, {"name": "Kind", "kind": "text"}], "rows": [["Dry", "0.335", "Dry"], ["Frozen", "17.05", "Cold"]]}}
    inputs = [{"label": "Pieces", "kind": "number", "start": "17"}, {"label": "Price", "kind": "number", "start": "2.675"}, {"label": "Member", "kind": "yes", "start": True}, {"label": "Item", "kind": "row", "from": "own:r", "show": "Item"}]
    for at in range(0, len(SUMS), 5):
        some = SUMS[at : at + 5]
        used = [i for i in inputs if any(f"[{i['label']}]" in s for s in some)]
        tab = drawn(browser, {"title": "Sums", "own": own, "parts": [{"kind": "calc", "inputs": used, "results": [{"label": f"R{n}", "sum": s, "places": 4} for n, s in enumerate(some)]}]})
        names = {"Pieces": apps_formula.Name("a", "num"), "Price": apps_formula.Name("b", "num"), "Member": apps_formula.Name("c", "yes"), "Item": apps_formula.Name("d", "row", fields={"Rate": "num", "Kind": "text"})}
        for pieces, price in (("17", "2.675"), ("1", "0.005"), ("250", "99999.99"), ("3", "33.335")):
            if any(i["label"] == "Pieces" for i in used):
                tab.fill("input >> nth=0", pieces)
            if any(i["label"] == "Price" for i in used):
                tab.get_by_label("Price", exact=True).fill(price)
            if any(i["label"] == "Item" for i in used):
                tab.select_option("select", label="Frozen")
            here = {"a": apps_formula.whole(pieces), "b": apps_formula.whole(price), "c": True, "d.Rate": apps_formula.whole("17.05"), "d.Kind": "Cold"}
            for n, s in enumerate(some):
                want = apps_formula.plain(apps_formula.work(apps_formula.read(s, names).tree, lambda k, c, _o, here=here: here[f"{k}.{c}" if c else k]), 4)
                got = tab.evaluate("(n) => [...document.querySelectorAll('.rest div')].find((d) => d.querySelector('dt').textContent === n)?.querySelector('dd').textContent ?? document.querySelector('.big').textContent", f"R{n}")
                assert got.replace(",", "") == want, (s, pieces, price)
        assert tab.wrong == []
        tab.close()


def test_a_quotation_with_lines(browser: Any) -> None:  # noqa: F811
    own = {"p": {"name": "Prices", "columns": [{"name": "Item", "kind": "text"}, {"name": "Price", "kind": "money", "coin": "MYR"}], "rows": [[f"Thing {n}", f"{n}.35"] for n in range(1, 40)]}}
    tab = drawn(browser, {"title": "Quote", "own": own, "parts": [{"kind": "calc", "lines": True, "inputs": [{"label": "Item", "kind": "row", "from": "own:p", "show": "Item"}, {"label": "Pieces", "kind": "number", "start": "1"}, {"label": "Off", "kind": "number", "unit": "%", "start": "0", "each": False}], "results": [{"label": "Line", "sum": "[Item].[Price]*[Pieces]", "each": True}, {"label": "Total", "sum": "round(sum([Line])*(1-[Off]%),2)"}]}]})
    assert "Fill in the form" in tab.inner_text(".calc__out")
    tab.fill("[role=combobox]", "thing 12")
    tab.keyboard.press("Enter")
    assert tab.inner_text(".big") == "RM\u00a012.35"
    tab.click("text=Add a line")
    tab.fill(".line >> nth=1 >> [role=combobox]", "39")
    tab.keyboard.press("Enter")
    tab.fill(".line >> nth=1 >> input[inputmode=decimal]", "10")
    tab.get_by_label("Off", exact=True).fill("10")
    assert tab.inner_text(".big") == "RM\u00a0365.27"  # (12.35 + 393.50) less a tenth is 365.265
    tab.click(".line >> nth=0 >> .icon")
    assert tab.inner_text(".big") == "RM\u00a0354.15"
    tab.get_by_label("Off", exact=True).fill("ten")
    assert "Write a number" in tab.inner_text(".calc") and "RM" not in tab.inner_text(".calc__out")
    assert tab.wrong == []
    tab.close()


def test_five_thousand_rows_are_searched_at_once_and_all_are_printed(browser: Any) -> None:  # noqa: F811
    rows = [[f"DO-{n:05d}", str(n * 7 % 900), ("Planned", "Done")[n % 2]] for n in range(5000)]

    class Many(apps_data.Sources):
        def __init__(self, *_a: Any) -> None:
            super().__init__()

        def get(self, key: Any) -> Any:
            return apps_data.Source("table:x", "Deliveries", "Tables", [apps_data.Column("Number", "text"), apps_data.Column("Boxes", "num"), apps_data.Column("State", "choice")], rows, "2026-12-23")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(apps_spec, "Sources", Many)
        tab = drawn(browser, {"title": "Deliveries", "parts": [{"kind": "list", "from": "table:x", "filters": ["State"]}]}, by=Many())
    assert tab.inner_text(".count") == "5,000 rows" and tab.locator("tbody tr").count() < 400
    took = tab.evaluate("() => { const i = document.querySelector('input'), t = performance.now(); i.value = 'do-0123'; i.dispatchEvent(new Event('input')); return performance.now() - t; }")
    assert took < 200 and tab.inner_text(".count") == "10 of 5,000 rows"
    tab.fill("input", "")
    tab.click("text=Done")
    assert tab.inner_text(".count") == "2,500 of 5,000 rows"
    tab.click("thead >> text=Boxes")
    assert tab.inner_text("tbody tr >> nth=0").split()[1] == "1"
    tab.evaluate("dispatchEvent(new Event('beforeprint'))")
    assert tab.locator("tbody tr").count() == 2500
    tab.close()


@pytest.mark.parametrize("look", apps_spec.LOOKS)
@pytest.mark.parametrize("width", [390, 1280])
def test_long_words_and_strange_signs_stay_inside(browser: Any, look: str, width: int) -> None:  # noqa: F811
    long = "Donaudampfschifffahrtsgesellschaftskapitaensmuetzenabzeichenverordnung"
    spec = {"title": long, "lead": f"\u4ed3\u5e93 {long}", "look": look, "own": {"p": {"name": long, "columns": [{"name": long[:50], "kind": "text"}, {"name": "Price", "kind": "money", "coin": "MYR"}], "rows": [[long, "123456789012.55"], ["<b>x</b>", "-3"], ["\u5305\u88c5", None]]}}, "parts": [
        {"kind": "figures", "items": [{"label": long[:50], "from": "own:p", "column": "Price", "how": "sum"}, {"label": "Least", "from": "own:p", "column": "Price", "how": "least"}]}, {"kind": "list", "title": long, "from": "own:p"}, {"kind": "chart", "from": "own:p", "label": long[:50], "value": "Price"},
        {"kind": "steps", "items": [{"title": long, "text": long * 3}, {"title": "Two"}]}, {"kind": "contact", "items": [{"kind": "place", "value": long * 2}]}, {"kind": "text", "paras": [long * 4], "points": [long * 2]},
        {"kind": "calc", "inputs": [{"label": long[:58], "kind": "number", "start": "123456789"}], "results": [{"label": long[:50], "sum": f"[{long[:58]}] * 98765432"}]},
    ]}  # fmt: skip
    tab = drawn(browser, spec, width=width)
    tab.wait_for_timeout(200)
    assert tab.evaluate("document.documentElement.scrollWidth") <= width and tab.wrong == []
    assert tab.evaluate("[...document.querySelectorAll('.big, .fig b')].filter((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== 'inline').map((e) => e.textContent)") == []
    assert tab.evaluate("Math.min(...[...document.querySelectorAll('body *')].filter((e) => e.offsetWidth && [...e.childNodes].some((n) => n.nodeType === 3 && n.nodeValue.trim())).map((e) => parseFloat(getComputedStyle(e).fontSize)))") >= 12
    tab.close()


def test_a_picture_of_the_company_store(tmp_path: Path) -> None:
    """A photo becomes a new picture: nothing of the camera or the place stays in it."""
    from PIL import Image

    raw = crew_apps_dev.picture("#88a", (3000, 2000))
    import io

    im = Image.open(io.BytesIO(raw))
    exif = Image.Exif()
    exif[271] = "SecretCamera"
    out = io.BytesIO()
    im.save(out, "JPEG", exif=exif)
    made = apps.small_picture(out.getvalue())
    assert b"SecretCamera" in out.getvalue() and b"SecretCamera" not in made and max(Image.open(io.BytesIO(made)).size) == 1600
    for bad in (b"", b"<svg>", b"\x89PNG not really"):
        with pytest.raises(apps.AppError):
            apps.small_picture(bad)
    assert company is not None


def test_the_program_of_the_browser_is_not_the_memory_of_the_page(tmp_path: Path) -> None:
    """The file of the browser is open in each of its nine processes. Counted nine times it was 630 of the 850 MB of a page with one line,
    and on 27 Dec 2026 a machine of CI refused to ship a small page: "It takes more memory than a page should."""
    big = tmp_path / "program"
    big.write_bytes(b"x" * 300 * 1024 * 1024)
    hold = "import mmap, sys, time; f = open(sys.argv[1], 'rb'); m = mmap.mmap(f.fileno(), 0, prot=mmap.PROT_READ); sum(m[n] for n in range(0, len(m), 4096)); own = bytearray(b'y' * 60 * 1024 * 1024); print('there', flush=True); time.sleep(60)"
    run = subprocess.Popen([sys.executable, "-c", hold, str(big)], stdout=subprocess.PIPE, start_new_session=True)
    try:
        assert run.stdout is not None and run.stdout.readline().strip() == b"there"
        tab = object.__new__(apps_check._Browser)
        tab.run = run
        assert 60 <= tab._memory() >> 20 < 200  # and not the 300 of the file
    finally:
        run.kill()
        run.wait(10)


def test_a_page_that_takes_too_much_memory_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    if why := crew_apps_dev.can_look():
        pytest.skip(why)
    monkeypatch.setattr(apps_check, "MOST_MEMORY", 600 * 1024 * 1024)
    said = {}
    for kept in (1, 60):
        page = f"<!doctype html><title>x</title><h1>x</h1><script>window.k=[];const t=setInterval(()=>{{if(k.length>={kept})return clearInterval(t);const b=new Uint8Array(10*1048576);b.fill(7);k.push(b)}},5)</script>".encode()
        got = apps_check.see(lambda path, page=page: (200, {"content-type": "text/html"}, page) if path in {"", "index.html"} else (404, {}, b""))
        said[kept] = got["ran"], got["stuck"]
    assert said == {1: (True, ""), 60: (True, "It takes more memory than a page should.")}
