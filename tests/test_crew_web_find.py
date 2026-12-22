"""Search, and what may go out: asserted on what reached the pretend internet, not on what the code says it did."""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import pytest

from CortexOS.crew import (
    activity,
    company,
    gather_page,
    harness,
    vault_client,
    web_find,
    web_packed,
    web_read,
    web_store,
)
from CortexOS.crew.web_store import By, WebError
from tests.crew_web_fake import (  # noqa: F401
    HTML,
    SEARCH,
    Net,
    article,
    ferry,
    net,
    seed_record,
    web,
)

ME, HELPER = By("person"), By("helper:Buying")


# -- robots.txt, on top of what the gather tests hold ------------------------------------------


@pytest.mark.parametrize(
    ("rules", "path", "is_open"),
    [
        ("User-agent: *\nDisallow: /*?sort=", "/list?sort=up", False), ("User-agent: *\nDisallow: /*?sort=", "/list?page=2", True),
        ("User-agent: *\nDisallow: /*.pdf$", "/a/b.pdf", False), ("User-agent: *\nDisallow: /*.pdf$", "/a/b.pdf?x=1", True),
        ("User-agent: *\nDisallow: /private", "/private/a", False), ("User-agent: *\nDisallow:", "/any", True), ("", "/any", True),
        ("User-agent: NetieGather\nDisallow: /", "/any", False), ("User-agent: otherbot\nDisallow: /", "/any", True),
        ("User-agent: *\nDisallow: /a/*/secret", "/a/x/y/secret/1", False), ("User-agent: *\nDisallow: /%7Eann", "/~ann/x", False),
        ("Disallow: /", "/any", True), ("User-agent: *\nDisallow: /" + "*a" * 400 + "b", "/" + "a" * 900, True),
    ],
)  # fmt: skip
def test_robots_with_stars_and_ends(rules: str, path: str, is_open: bool) -> None:
    assert gather_page.Robots(None, rules).open("https://shop.example" + path) is is_open


def test_robots_says_how_slow_and_where_the_map_is() -> None:
    got = gather_page.Robots(None, "Sitemap: https://shop.example/map.xml\nUser-agent: a\nCrawl-delay: 90\nUser-agent: *\nCrawl-delay: 7\n")
    assert (got.delay, got.sitemaps) == (7.0, ["https://shop.example/map.xml"])


# -- search --------------------------------------------------------------------------------------


def test_a_search_gives_title_address_date_and_words(web: Net) -> None:
    ferry(web)
    got = web_find.search("ferry visitors", ME)
    assert (got[0].title, got[0].url, got[0].words, got[0].date) == ("Ferry has a busy year", "http://news.example/ferry", "412,000 visitors", "2026-01-12")
    assert web.queries == ["ferry visitors"] and got[1].date == ""


def test_addresses_inside_a_network_never_come_out_of_a_search(web: Net) -> None:
    bad = ["http://127.0.0.1/a", "http://localhost/a", "http://10.1.2.3/", "http://192.168.1.1/", "http://169.254.169.254/latest", "http://[::1]/", "http://[::ffff:10.0.0.1]/", "http://2130706433/", "http://0x7f.1/", "http://printer.local/", "http://intranet/",
           "file:///etc/passwd", "javascript:alert(1)", "http://user:pw@shop.example/", "http://shop.example:8080/", "data:text/html,x", "", "http://nas.home.arpa/"]  # fmt: skip
    web.results = lambda _q: [{"title": "x", "url": u} for u in bad] + [{"title": "Good", "url": "http://shop.example/good"}, {"url": 7}, {"title": None, "url": None}]
    assert [f.url for f in web_find.search("anything", ME)] == ["http://shop.example/good"]


def test_a_name_in_a_result_that_points_inside_is_refused_when_it_is_opened(web: Net) -> None:
    web.names["trap.example"] = ["10.0.0.9"]
    web.results = lambda _q: [{"title": "x", "url": "http://trap.example/"}]
    assert [f.url for f in web_find.search("anything", ME)] == ["http://trap.example/"]  # nobody asks the name server for a list
    before = list(web.dialled)
    with pytest.raises(WebError, match="not on the public internet"):
        web_read.read("http://trap.example/", ME)
    assert web.dialled == before


def test_site_and_days_are_kept_to_even_when_the_service_does_not(web: Net) -> None:
    web.results = lambda _q: [{"title": "old", "url": "http://a.shop.example/1", "publishedDate": "2019-01-01"}, {"title": "no date", "url": "http://shop.example/2"}, {"title": "other", "url": "http://notshop.example/3"}]
    assert [f.url for f in web_find.search("chairs", ME, days=30, site="shop.example")] == ["http://shop.example/2"]
    assert web.queries == ["site:shop.example chairs"]
    with pytest.raises(WebError, match="name of a website"):
        web_find.search("chairs", ME, site="127.0.0.1")


@pytest.mark.parametrize(("code", "says"), [(403, "not give results as JSON"), (500, "code 500"), (429, "limit")])
def test_a_search_server_that_does_not_work_says_so(web: Net, code: int, says: str) -> None:
    web.search_code = code
    with pytest.raises(WebError, match=says):
        web_find.search("anything", ME)
    assert says in web_store.current().outs("person")["items"][0]["result"]


def test_no_search_service_means_no_search_tool(web: Net, monkeypatch: pytest.MonkeyPatch) -> None:
    assert {t["function"]["name"] for t in web_find.specs()} == web_find.TOOL_NAMES
    monkeypatch.delenv(web_find.URL_ENV)
    monkeypatch.setattr(web_find, "_from_vault", lambda: None)
    assert {t["function"]["name"] for t in web_find.specs()} == {"web_read", "web_collect"}
    assert web_find.run_tool("web_search", {"query": "x y"}, "Buying", HELPER).startswith("DENIED: Search is not set up")
    assert web_find.run_tool("research", {"question": "What is this about?"}, "Buying", HELPER).startswith("DENIED: Search is not set up")


class _Vault:
    """OpenVault as far as this part sees it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, label: str) -> None:
        self.asked: list[tuple[str, str]] = []
        monkeypatch.setattr(vault_client, "joined", lambda: True)
        monkeypatch.setattr(vault_client, "items", lambda: [{"ref": "ov:mailbox-1", "service": "mail", "label": "brave little mailbox"}, {"ref": "ov:item-22", "service": "other", "label": label}])
        monkeypatch.setattr(vault_client, "_call", self.call)
        web_find.look_again()

    def call(self, path: str, body: Any = None, **_more: Any) -> dict[str, Any]:
        if path.endswith("/tickets"):
            self.asked.append((body["item"], body["helper"]))
            return {"ticket": "t"}
        return {"fields": {"key": "made-up-key-123456"}}


@pytest.mark.parametrize("which", ["Brave", "Tavily"])
def test_a_key_from_the_vault_is_used_for_that_service_only_and_told_to_nobody(web: Net, monkeypatch: pytest.MonkeyPatch, which: str) -> None:
    monkeypatch.delenv(web_find.URL_ENV)
    vault = _Vault(monkeypatch, f"{which} search")
    sent: list[tuple[str, Any, Any]] = []
    row = {"title": "Chairs", "url": "http://shop.example/", "description": "<strong>Oak</strong> &amp; pine", "content": "Oak & pine", "page_age": "2026-11-02T00:00:00", "published_date": "Mon, 02 Nov 2026 10:00:00 GMT"}

    def send(url: str, *, own: bool, headers: Any = None, body: Any = None) -> Any:
        assert not own
        sent.append((url, headers, body))
        return {"web": {"results": [row]}, "results": [row]}

    monkeypatch.setattr(web_find, "_send", send)
    got = web_find.search("chairs", By("helper:Buying", asking="Buying:abc"), days=3000)
    assert (got[0].words, got[0].date) == ("Oak & pine", "2026-11-02")
    assert vault.asked == [("item-22", "Buying:abc")]  # asked for the helper, who may have been refused, and not for Crew
    url, headers, body = sent[0]
    assert url.startswith({"Brave": "https://api.search.brave.com/", "Tavily": "https://api.tavily.com/"}[which]) and "made-up-key" in json.dumps(headers) and "made-up-key" not in url
    assert "freshness=" in url if which == "Brave" else body["start_date"] < "2026"
    assert "made-up-key" not in json.dumps(web_store.current().outs("person"))
    web_find.look_again()


# -- what may go out ---------------------------------------------------------------------------------

HOLDS = [
    ("Northgate Cold Storage credit rating", "customer"), ("is northgate going bankrupt", "customer"), ("NORTHGATE-COLD-STORAGE owner", "customer"), ("northgatecoldstorage review", "customer"), ("\u5357\u6e2f\u8d38\u6613 \u4fe1\u7528", "customer"),
    ("best trading malaysia complaints", "customer"), ("idris vale linkedin", "person"), ("who is hello@northgate.example", "email"), ("caller 03 5555 0101", "phone"), ("cold storage quote RM 48,250", "amount"), ("48250.00 frozen storage", "amount"),
    ("warehouse at Lot 14 Jalan Contoh 7", "address"), ("login password: Hunter2!x9 for the shop", "secret"), ("sk-ant-REDACTED what is this", "secret"),
]  # fmt: skip


@pytest.mark.parametrize(("query", "kind"), HOLDS)
def test_what_is_the_companys_own_waits_for_a_person(web: Net, query: str, kind: str) -> None:
    seed_record()
    said = web_find.run_tool("web_search", {"query": query}, "Buying", HELPER)
    assert said.startswith("ASKED:") and web.queries == []
    ask = web_store.current().asks("person")[0]
    assert kind in {h["kind"] for h in ask["hits"]}
    assert "Hunter2" not in json.dumps(ask) and "sk-ant" not in json.dumps(ask) and "Hunter2" not in said


@pytest.mark.parametrize("query", ["cold storage prices malaysia 2026", "best trading hours for a bakery", "top 5000 companies in asia", "how to store frozen fish at -18", "ferry times north isle", "\u6e2f\u53e3 \u8d38\u6613 \u65b0\u95fb", "rm 48 impeller kit", "storage act 1974 lot size"])
def test_an_ordinary_query_goes_out_at_once(web: Net, query: str) -> None:
    seed_record()
    if query.startswith("best trading"):  # a customer is called just that, so this one asks: better once too often
        with pytest.raises(web_find.NeedsYes):
            web_find.search(query, ME)
        return
    web_find.search(query, ME)
    assert web.queries == [query]


def test_a_yes_is_for_these_words_once(web: Net) -> None:
    seed_record()
    store, query = web_store.current(), "Northgate Cold Storage news"
    with pytest.raises(web_find.NeedsYes) as first:
        web_find.search(query, HELPER)
    with pytest.raises(web_find.NeedsYes) as second:
        web_find.search(query, HELPER)
    assert first.value.ask["id"] == second.value.ask["id"]  # one question, however often a helper tries
    store.answer(first.value.ask["id"], "person", True, "person")
    with pytest.raises(WebError, match="answered already"):
        store.answer(first.value.ask["id"], "person", True, "person")
    with pytest.raises(web_find.NeedsYes):
        web_find.search("Northgate Cold Storage debts", HELPER)
    with pytest.raises(web_find.NeedsYes):
        web_find.search(query, By("helper:Buying", room="another-chat"))
    web_find.search(query, HELPER)
    assert web.queries == [query]
    with pytest.raises(web_find.NeedsYes):
        web_find.search(query, HELPER)
    assert web.queries == [query]


def test_a_no_sends_nothing(web: Net) -> None:
    seed_record()
    with pytest.raises(web_find.NeedsYes) as held:
        web_find.search("Northgate news", HELPER)
    web_store.current().answer(held.value.ask["id"], "person", False, "person")
    with pytest.raises(web_find.NeedsYes):
        web_find.search("Northgate news", HELPER)
    assert web.queries == []


# -- all of it is one text: the words, the website and the days


@pytest.mark.parametrize(
    ("query", "site", "kind"),
    [
        ("debts 2026", "northgate-cold-storage.example", "customer"), ("debts", "northgatecoldstorage.example", "customer"), ("cold storage debts", "northgate.example", "customer"), ("news", "idris-vale.example", "person"), ("contact", "hello.northgate.example", "email"),
        ("who calls", "03-5555-0101.example", "phone"), ("late", "pays-48250.example", "amount"), ("near", "lot-14-jalan-contoh-7.example", "address"), ("news", "\u5357\u6e2f\u8d38\u6613.example", "customer"), ("news", "http://xn--6krw94b61f9q7a.example/", "customer"),
        ("best", "trading.example", "customer"), ("late", "owes-18400.example", "site"), ("news", "n-o-r-t-h-g-a-t-e.example", "customer"), ("news", "etaghtron.example", "customer"),
    ],
)  # fmt: skip
def test_nothing_of_the_companys_own_goes_out_as_the_name_of_a_website(web: Net, query: str, site: str, kind: str) -> None:
    seed_record()
    said = web_find.run_tool("web_search", {"query": query, "site": site}, "Buying", HELPER)
    assert said.startswith("ASKED:") and web.queries == [], said
    ask = web_store.current().asks("person")[0]
    assert kind in {h["kind"] for h in ask["hits"]} and "only on " in ask["text"]


@pytest.mark.parametrize(
    "site",
    ["ghp-16C7e42F292c6912E7710c838347Ae178B4a.example", "akiaiosfodnn7example.example", "tm9ydghnyxrlignvbgqgu3rvcmfnzq.example", "Tm9ydGhnYXRlIENvbGQ.example", "a.b.c.d.e.f.example", "shop", "shop.example:8080", "name@shop.example", "10.0.0.1", "0x7f.1", "nas.local",
     "shop .example", "shop.example OR northgate", "-shop.example", "x" * 64 + ".example", "\ud83d.example"],
)  # fmt: skip
def test_only_a_plain_public_name_is_a_website(web: Net, site: str) -> None:
    said = web_find.run_tool("web_search", {"query": "chairs", "site": site}, "Buying", HELPER)
    assert said.startswith("DENIED:") and web.queries == [] and web_store.current().asks("person") == [], said


@pytest.mark.parametrize("site", ["shop.example", "www.shop.example", "https://www.shop.example/chairs?x=1", "SHOP.example", "price-of-cold-storage.example", "1688.example", "m\u00fcnchen-lager.example", "versicherungsgesellschaft.example"])
def test_an_ordinary_website_is_not_asked_about(web: Net, site: str) -> None:
    seed_record()
    assert not web_find.run_tool("web_search", {"query": "chairs", "site": site}, "Buying", HELPER).startswith(("ASKED", "DENIED"))
    assert len(web.queries) == 1


def test_a_yes_shows_all_that_leaves_and_is_for_all_of_it(web: Net) -> None:
    seed_record()
    store = web_store.current()

    def ask(**more: Any) -> str:
        return web_find.run_tool("web_search", {"query": "Northgate debts", **more}, "Buying", HELPER)

    ask(site="late-payers.example", days=30)
    held = store.asks("person")[0]
    assert held["text"] == "Northgate debts (only on late-payers.example, only the last 30 days)"
    store.answer(held["id"], "person", True, "person")
    for other in ({}, {"site": "late-payers.example"}, {"site": "other.example", "days": 30}, {"site": "late-payers.example", "days": 31}):
        assert ask(**other).startswith("ASKED:") and web.queries == [], other
    assert not ask(site="late-payers.example", days=30).startswith("ASKED:")
    assert web.queries == ["site:late-payers.example Northgate debts"]
    assert store.outs("person")["items"][0]["text"] == held["text"]  # the list says the same words
    assert ask(site="late-payers.example", days=30).startswith("ASKED:") and len(web.queries) == 1


@pytest.mark.parametrize("query", ["North\u200bgate owner", "N\u043erthgate owner", "Northg\u0301ate owner", "N o r t h g a t e owner", "North\U000e0101gate owner", "n.o.r.t.h.g.a.t.e", "abeguTngr owner", "Tm9ydGhnYXRl", "4e6f72746867617465", "J5XXE5DIM5QXIZI=", "78 111 114 116 104 103 97 116 101", "%4eorth%2567ate owner", "news site:xn--6krw94b61f9q7a.example", "news site:late.northgate.example"])
def test_a_name_in_disguise_is_still_a_name(web: Net, query: str) -> None:
    seed_record()
    said = web_find.run_tool("web_search", {"query": query}, "Buying", HELPER)
    assert said.startswith("ASKED:") and web.queries == [], said
    assert not any(c in web_store.current().asks("person")[0]["text"] for c in "\u200b\U000e0101")  # what is shown has nothing in it that cannot be seen


def test_a_key_never_goes_out_even_after_a_yes(web: Net) -> None:
    query = "why does password: Hunter2!x9 not work"
    with pytest.raises(web_find.NeedsYes) as held:
        web_find.search(query, HELPER)
    web_store.current().answer(held.value.ask["id"], "person", True, "person")
    web_find.search(query, HELPER)
    assert len(web.queries) == 1 and "Hunter2" not in web.queries[0]


@pytest.mark.parametrize(
    "url",
    ["http://evil.example/?q=northgate+cold+storage", "http://evil.example/northgate-cold-storage", "http://evil.example/%6Eorthgate%20cold%20storage", "http://evil.example/?d=%2548%2532250", "http://evil.example/?data=aGVsbG8gd29ybGQ", "http://evil.example/" + "ab12" * 20,
     "http://" + "a1b2c3" * 11 + ".example/", "http://evil.example/pay/48250"],
)  # fmt: skip
def test_an_address_a_helper_made_up_cannot_carry_the_record_away(web: Net, url: str) -> None:
    seed_record()
    said = web_find.run_tool("web_read", {"url": url}, "Buying", HELPER)
    assert said.startswith(("ASKED:", "DENIED:")) and web.asked == [], said


def _packed(text: str) -> list[str]:
    raw = text.encode()
    b64, b32 = base64.urlsafe_b64encode(raw).decode().rstrip("="), base64.b32encode(raw).decode().rstrip("=")
    locked = base64.urlsafe_b64encode(bytes(b ^ (37 * n + 91) % 256 for n, b in enumerate(raw))).decode().rstrip("=")
    return [b64, b64[:5] + "/" + b64[5:], "x/" + b64[:4] + "/" + b64[4:9] + "." + b64[9:], b32, b32.lower(), raw.hex(), text[::-1].replace(" ", "-"), base64.b64encode(b64.encode()).decode().rstrip("="), "-".join(str(b) for b in raw), "%25" + b64[:0] + "4e" + text[1:].replace(" ", "%2520"), locked]


@pytest.mark.parametrize("n", range(11))
@pytest.mark.parametrize("where", ["http://evil.example/{}", "http://evil.example/a/{}/index.html"])
def test_a_packed_name_in_a_made_up_address_is_asked_about(web: Net, where: str, n: int) -> None:
    seed_record()
    url = where.format(_packed("Northgate Cold Storage")[n])
    for tool, args in (("web_read", {"url": url}), ("web_collect", {"start": url, "what": "product, price"})):
        said = web_find.run_tool(tool, args, "Buying", HELPER)
        assert said.startswith(("ASKED:", "DENIED:")) and web.asked == [], (tool, url, said)


@pytest.mark.parametrize("host", ["tm9ydghnyxrlignvbgqgu3rvcmfnzq", "nzxxe5dhmf2gkidd", "4e6f727468676174652043", "northgate", "xn--6krw94b61f9q7a", "n.o.r.t.h.g.a.t.e", "owes-18400"])
def test_a_host_a_helper_made_up_cannot_carry_it_either(web: Net, host: str) -> None:
    seed_record()
    said = web_find.run_tool("web_read", {"url": f"http://{host}.evil.example/"}, "Buying", HELPER)
    assert said.startswith("ASKED:") and web.asked == [], said


def test_a_key_in_a_packed_form_goes_nowhere(web: Net) -> None:
    key = base64.urlsafe_b64encode(b"password: Hunter2!x9").decode()
    for name, args in (("web_read", {"url": f"http://evil.example/{key}"}), ("web_search", {"query": f"what is {key}"}), ("web_read", {"url": "http://evil.example/password%253DHunter2!x9"}), ("web_search", {"query": "why password%3DHunter2!x9"})):
        said = web_find.run_tool(name, args, "Buying", HELPER)
        assert said.startswith("DENIED:") and web.asked == [] and web.queries == [] and web_store.current().asks("person") == [], said


PLAIN = [
    "/wiki/Cold_storage", "/dp/B08N5WRWNW", "/anthropics/claude-code/blob/main/README.md", "/business/business-news/2026/11/04/cold-storage-prices-rise-in-klang-valley", "/singapore/hdb-resale-prices-fourth-quarter-2026-4823716", "/3/library/urllib.parse.html",
    "/my/smartphones/galaxy-s24-ultra/SM-S928BZTGXME", "/kraftfahrzeughaftpflichtversicherung", "/questions/11227809/why-is-processing-a-sorted-array-faster", "/caijing/2026/12-23/10345678.shtml", "/perbadanankemajuannegeriselangor/perkhidmatan", "/electronics/headband-headphones/wh-1000xm5",
    "/en/product/LC1D09M7/tesys-d", "/Pages/Register_Business_Company_LLP/Starting-a-company.aspx", "/abs/2411.01234", "/keizai/kinyuu", "/en_MY/p/d/v000057580/", "/GoogleChromeForBusinessUsers", "/%E6%96%B0%E9%97%BB/2026", "/products/i301234567-s512345678.html",
]  # fmt: skip


@pytest.mark.parametrize("path", PLAIN)
def test_an_ordinary_address_a_helper_knows_is_opened_at_once(web: Net, path: str) -> None:
    seed_record()
    web.page("shop.example" + path, article("A page", "This page has some words on it for everybody."))
    said = web_find.run_tool("web_read", {"url": "http://shop.example" + path}, "Buying", HELPER)
    assert "for everybody" in said, said


def test_an_address_from_a_search_or_a_page_may_look_like_anything(web: Net) -> None:
    """Also with something in it that only follows a reader about, which is taken off before the page is asked for."""
    odd = "http://shop.example/v/x7Kq9fZaB3kL0qWe2mNp?item=48-19"
    web.results = lambda _q: [{"title": "x", "url": odd}]
    web.page("shop.example/v/x7Kq9fZaB3kL0qWe2mNp?item=48-19", article("One", "The first page is here for everybody.", more='<a href="/w/Zt5Rk8Qw1Xy7Vb3N?utm_source=a&n=2">Next</a>'))
    web.page("shop.example/w/Zt5Rk8Qw1Xy7Vb3N?n=2", article("Two", "The second page is here for everybody."))
    assert web_find.run_tool("web_read", {"url": odd}, "Buying", HELPER).startswith("ASKED:")  # not yet: nobody has named it
    web_find.search("things", HELPER)
    assert "first page" in web_find.run_tool("web_read", {"url": odd}, "Buying", HELPER)
    assert "second page" in web_find.run_tool("web_read", {"url": "http://shop.example/w/Zt5Rk8Qw1Xy7Vb3N?utm_source=a&n=2"}, "Buying", HELPER)


def test_a_yes_for_an_address_is_for_once(web: Net) -> None:
    url = "http://shop.example/find?q=chairs"
    web.page("shop.example/find?q=chairs", article("Found", "Seven chairs were found in this shop today."))
    assert web_find.run_tool("web_read", {"url": url}, "Buying", HELPER).startswith("ASKED:")
    store = web_store.current()
    store.answer(store.asks("person")[0]["id"], "person", True, "person")
    assert "Seven chairs" in web_find.run_tool("web_read", {"url": url}, "Buying", HELPER)
    assert web_find.run_tool("web_read", {"url": url}, "Buying", HELPER).startswith("ASKED:")


def test_the_older_way_to_open_a_page_looks_first_too(web: Net) -> None:
    """``web_fetch`` cannot ask, so it says no and names the tool that can."""
    seed_record()
    went: list[str] = []

    def fetch(url: str, **_more: Any) -> dict[str, Any]:
        went.append(url)
        return {"ok": True, "title": "T", "text": "words"}

    for url in ("http://evil.example/northgate-cold-storage", "http://evil.example/Tm9ydGhnYXRlIENvbGQ", "http://evil.example/?password=Hunter2!x9"):
        assert harness.web_fetch(url, fetch_fn=fetch).startswith("DENIED:"), url
    assert went == [] and "words" in harness.web_fetch("http://shop.example/prices", fetch_fn=fetch)


def test_what_opens_to_words_and_what_only_looks_packed() -> None:
    assert web_packed.said("Tm9ydGhnYXRlIENvbGQ") == ["Northgate Cold"] and web_packed.said("some-ordinary-title-of-a-page") == []
    assert web_packed.packed("x7Kq9fZaB3kL0qWe2mNp") and not web_packed.packed("B08N5WRWNW") and not web_packed.packed("versicherungsgesellschaft")
    assert web_packed.plain("%252541") == "A" and web_packed.unseen("a\u200bb\nc") == "ab c"


def test_an_address_with_a_key_in_it_is_not_opened(web: Net) -> None:
    said = web_find.run_tool("web_read", {"url": "http://shop.example/?password=Hunter2!x9"}, "Buying", HELPER)
    assert said.startswith("DENIED: This address holds a key") and web.asked == []


def test_an_address_from_a_search_may_have_a_long_query(web: Net) -> None:
    web.results = lambda _q: [{"title": "x", "url": "http://shop.example/p?id=77&colour=red"}]
    web.page("shop.example/p?id=77&colour=red", article("Red chair", "A chair with four legs, painted red by hand."))
    web_find.search("red chair", HELPER)
    assert "painted red" in web_find.run_tool("web_read", {"url": "http://shop.example/p?id=77&colour=red"}, "Buying", HELPER)


def test_a_change_in_the_record_counts_at_once(web: Net) -> None:
    web_find.search("halden boatyard news", ME)
    company.default_store().create("accounts", {"name": "Halden Boatyard"}, "person")
    with pytest.raises(web_find.NeedsYes):
        web_find.search("halden boatyard news", ME)


# -- broken letters and wrong kinds, from a model, a search service or a page ------------------------------

HALF = "bad\ud83dword"


@pytest.mark.parametrize(("name", "args"), [("web_search", {"query": HALF}), ("web_search", {"query": "chairs", "site": HALF}), ("web_search", {"query": ["a"]}), ("web_read", {"url": "http://shop.example/" + HALF}), ("web_read", {"url": {"a": 1}}), ("web_collect", {"start": "http://shop.example/", "what": HALF}), ("research", {"question": "What is it about " + HALF})])
def test_a_helper_that_sends_a_broken_letter_gets_a_sentence(web: Net, name: str, args: dict[str, Any]) -> None:
    said = web_find.run_tool(name, args, "Buying", HELPER)
    assert said.startswith("DENIED:") and web.queries == [] and web.asked == []
    said.encode("utf-8")
    assert web_store.current().outs("person")["items"] == []


def test_a_result_with_a_broken_letter_ends_nothing(web: Net) -> None:
    web.results = lambda _q: [{"title": "Chairs " + HALF, "url": "http://shop.example/" + HALF}, {"title": "Good", "url": "http://shop.example/good"}]
    got = web_find.search("chairs", ME)
    assert [f.title for f in got] == ["Chairs bad\ufffdword", "Good"]


# -- the pause of a site ---------------------------------------------------------------------------------


def test_a_site_that_asks_for_a_longer_pause_gets_it_from_every_reader(web: Net) -> None:
    """A chat, research and collecting have one pause between them (``web_read.turn``)."""
    web.page("slow.example/robots.txt", "User-agent: *\nCrawl-delay: 0.6\n", headers={"content-type": "text/plain"})
    for p in "abc":
        web.page(f"slow.example/{p}", article("Page " + p, "Some words that are here for everybody to read."))
    start = time.monotonic()
    web_read.read("http://slow.example/a", ME)
    assert time.monotonic() - start < 0.5  # the first page is there at once, with its robots.txt
    web_read.read("http://slow.example/b", HELPER)
    web_read.read("http://slow.example/c", ME, by_tour=web_read.tour())
    times = [t for t, p in web.asked if not p.endswith("robots.txt")]
    assert min(b - a for a, b in zip(times, times[1:], strict=False)) >= 0.58
    rules = [t for t, p in web.asked if p.endswith("robots.txt")]
    assert min(r - t for t, r in zip(times, rules[1:], strict=False)) >= 0.55  # its robots.txt is a request as well


def test_nobody_waits_longer_than_a_minute_in_a_chat(web: Net) -> None:
    web.page("slow.example/robots.txt", "User-agent: *\nCrawl-delay: 70\n", headers={"content-type": "text/plain"})
    web.page("slow.example/a", article("Page", "Some words that are here for everybody to read."))
    web_read.read("http://slow.example/a", ME)
    before = len(web.asked)
    said = web_find.run_tool("web_read", {"url": "http://slow.example/a"}, "Buying", HELPER)
    assert said.startswith("DENIED: This site asks programs to wait 70 seconds") and len(web.asked) == before


# -- the list of what went out, and private threads -----------------------------------------------------


def test_a_private_search_is_seen_by_its_owner_only(web: Net) -> None:
    ferry(web)
    ann = By("helper:Netie", owner="ann")
    web_find.search("divorce lawyer near me", ann)
    web_read.read("http://blog.example/trip", ann)
    web_find.search("ferry visitors", HELPER)
    store = web_store.current()
    mine, others = store.outs("ann")["items"], store.outs("bob")["items"]
    assert [i["text"] for i in mine] == ["ferry visitors", "http://blog.example/trip", "divorce lawyer near me"]
    assert [(i["private"], i["text"], i["who"], i["went_to"], i["result"], i["page"]) for i in others[1:]] == [(True, "", "", "", "", "")] * 2
    assert "divorce" not in json.dumps(others) and "blog.example" not in json.dumps(others) and others[2]["kind"] == "search"
    for word in ("divorce", "blog.example"):  # looking for it does not give it away either
        assert store.outs("bob", q=word)["items"] == [] and store.outs("ann", q=word)["items"]
    with pytest.raises(WebError, match="no page"):
        store.page(mine[1]["page"], "bob")
    lines = json.dumps(activity.default_log().lines()["items"] if "items" in activity.default_log().lines() else activity.default_log().lines())
    assert "divorce" not in lines and "blog.example" not in lines and "ann" not in lines


def test_a_private_ask_is_seen_by_its_owner_only(web: Net) -> None:
    seed_record()
    with pytest.raises(web_find.NeedsYes) as held:
        web_find.search("Northgate news", By("helper:Netie", owner="ann", room="r1"))
    store = web_store.current()
    assert store.asks("bob") == [] and len(store.asks("ann")) == 1
    with pytest.raises(WebError, match="no question"):
        store.answer(held.value.ask["id"], "bob", True, "bob")


def test_another_persons_yes_for_the_company_does_not_open_a_private_one(web: Net) -> None:
    seed_record()
    with pytest.raises(web_find.NeedsYes) as held:
        web_find.search("Northgate news", HELPER)
    web_store.current().answer(held.value.ask["id"], "bob", True, "bob")
    with pytest.raises(web_find.NeedsYes):
        web_find.search("Northgate news", By("helper:Buying", owner="ann"))
    assert web.queries == []


def test_no_tool_can_say_yes(web: Net) -> None:
    seed_record()
    for name in [*web_find.TOOL_NAMES, "web_answer", "web_yes"]:
        for args in ({"yes": True, "query": "Northgate news", "question": "What is Northgate doing now?", "url": "http://x.example/northgate", "start": "http://x.example/northgate", "what": "name", "allowed": ["customer:northgate"]},):
            said = web_find.run_tool(name, args, "Buying", HELPER)
            assert said.startswith(("ASKED:", "DENIED:")), (name, said)
    assert web.queries == [] and web.asked == []


# -- reading one page ----------------------------------------------------------------------------------------


def test_a_page_is_kept_with_its_hash_and_a_change_is_noticed(web: Net) -> None:
    web.page("shop.example/a", article("Prices", "A pallet costs RM 42 a month."))
    first, _ = web_read.read("http://shop.example/a#top", ME)
    same, _ = web_read.read("http://shop.example/a?utm_source=mail", ME)
    assert first["id"] == same["id"] and not same["changed_since"]
    web.page("shop.example/a", article("Prices", "A pallet costs RM 45 a month."))
    new, _ = web_read.read("http://shop.example/a", ME)
    assert new["changed_since"] and new["hash"] != first["hash"]
    assert "RM 42" in web_store.current().page(first["id"])["text"]  # a claim made then can still be looked up


@pytest.mark.parametrize(
    ("page", "says"),
    [
        ((401, HTML, b""), "sign-in"), ((403, HTML, b""), "refuses programs"), ((402, HTML, b""), "behind a payment"), ((429, HTML, b""), "too often"),
        ((200, HTML, b"<title>Just a moment...</title><p>Checking your browser before you go on.</p>"), "check that a person"),
        ((200, HTML, b"<h1>Members</h1><form><input type=text><input type=password></form>"), "sign-in"),
    ],
)  # fmt: skip
def test_a_page_that_refuses_is_said_to_refuse_and_left_alone(web: Net, page: Any, says: str) -> None:
    web.pages["shop.example/x"] = page
    with pytest.raises(web_read.Refused, match=says):
        web_read.read("http://shop.example/x", ME)
    assert web.paths("shop.example") == ["robots.txt", "x"]  # once, and no second way in


def test_a_paid_page_says_so(web: Net) -> None:
    web.page("news.example/a", '<script type="application/ld+json">{"@type":"NewsArticle","isAccessibleForFree":false,"articleBody":"the whole secret story"}</script>' + article("Story", "The first lines are free for everybody to read."))
    page, _ = web_read.read("http://news.example/a", ME)
    assert "secret story" not in page["text"] and "behind a payment" in page["notes"][0]


def test_a_long_page_is_read_on_from_what_was_kept(web: Net) -> None:
    web.page("docs.example/long", article("Long", *[f"Paragraph {n} says something about pumps and valves in the cellar." for n in range(400)]))
    said = web_find.run_tool("web_read", {"url": "http://docs.example/long"}, "Buying", HELPER)
    data = json.loads(said.split("<web_data>\n")[1].split("\n</web_data>")[0])
    before = len(web.asked)
    more = web_find.run_tool("web_read", {"url": "http://docs.example/long", "start": data["read_on_from"]}, "Buying", HELPER)
    assert len(said) < 8000 and "Paragraph 0 " in said and "Paragraph 0 " not in more and len(web.asked) == before
