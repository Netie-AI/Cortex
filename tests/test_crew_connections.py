"""Read-only pulls from online services, against a fake opener. No network."""

from __future__ import annotations

import io
import json
import urllib.error

import pytest

from CortexOS.crew import connections as c

KEY = "made-up-value-for-tests"


class Fake:
    def __init__(self, pages):
        self.pages, self.seen = pages, []

    def __call__(self, req):
        self.seen.append(req)
        answer = self.pages(req.full_url)
        if isinstance(answer, Exception):
            raise answer
        headers, body = answer
        return headers, json.dumps(body).encode()


def stripe(url):
    if "/customers" in url:
        return {}, {"data": [{"id": "c1", "name": "Bayu", "address": {"city": "Ipoh"}}], "has_more": False}
    if "starting_after=i2" in url:
        return {}, {"data": [{"id": "i3", "total": 5}], "has_more": False}
    return {}, {"data": [{"id": "i1", "total": 1}, {"id": "i2", "total": 2}], "has_more": True}


def test_all_pages_are_read_and_nested_values_become_columns():
    fake = Fake(stripe)
    got = c.pull("stripe", {"key": KEY}, fake)
    assert [r["id"] for r in got["tables"]["invoices"]] == ["i1", "i2", "i3"]
    assert got["tables"]["customers"] == [{"id": "c1", "name": "Bayu", "address.city": "Ipoh"}]
    assert got["notes"] == []


def test_only_get_only_the_services_own_https_host():
    fake = Fake(stripe)
    c.pull("stripe", {"key": KEY}, fake)
    assert {r.get_method() for r in fake.seen} == {"GET"}
    assert all(r.full_url.startswith("https://api.stripe.com/") and r.data is None for r in fake.seen)
    assert all(KEY not in r.full_url for r in fake.seen)


def test_shopify_next_page_host_is_never_taken_from_the_reply():
    def pages(url):
        table = url.split("/")[-1].split(".json")[0]
        if "page_info" in url:
            return {}, {table: [{"id": 2}]}
        return {"link": '<https://evil.example/x?page_info=abc>; rel="next"'}, {table: [{"id": 1}]}

    fake = Fake(pages)
    got = c.pull("shopify", {"shop": "bayu-trading", "key": KEY}, fake)
    assert [r["id"] for r in got["tables"]["orders"]] == [1, 2]
    assert all(r.full_url.startswith("https://bayu-trading.myshopify.com/") for r in fake.seen)


@pytest.mark.parametrize(
    "shop", ["evil.example/", "a.b", "x@evil", "", "-", "a" * 70, "shop#", "shop\nx", "SHOP?x"]
)
def test_a_shop_name_cannot_become_another_address(shop):
    fake = Fake(lambda _u: ({}, {}))
    with pytest.raises(c.ConnectionProblem):
        c.pull("shopify", {"shop": shop, "key": KEY}, fake)
    assert fake.seen == []


def test_table_name_is_quoted():
    fake = Fake(lambda _u: ({}, {"records": []}))
    c.pull("airtable", {"base": "app12345678", "table": "Our Customers & Co", "key": KEY}, fake)
    assert "/v0/app12345678/Our%20Customers%20%26%20Co?" in fake.seen[0].full_url


@pytest.mark.parametrize("code", [401, 403, 404, 429, 500, 302])
def test_a_refusal_is_plain_words_without_the_key(code):
    fake = Fake(lambda u: urllib.error.HTTPError(u, code, KEY, {}, io.BytesIO(KEY.encode())))
    with pytest.raises(c.ConnectionProblem) as err:
        c.pull("hubspot", {"key": KEY}, fake)
    assert "HubSpot" in str(err.value) and KEY not in str(err.value)
    assert err.value.__cause__ is None


@pytest.mark.parametrize("key", ["", "short", "has space inside it", "line\nbreak-in-key", "x" * 600])
def test_a_bad_key_never_reaches_the_network(key):
    fake = Fake(stripe)
    with pytest.raises(c.ConnectionProblem):
        c.pull("stripe", {"key": key}, fake)
    assert fake.seen == []


def test_a_service_that_repeats_a_page_stops_and_says_so():
    def pages(url):
        if "customers" in url:
            return {}, {"data": [], "has_more": False}
        return {}, {"data": [{"id": "same"}], "has_more": True}

    got = c.pull("stripe", {"key": KEY}, Fake(pages))
    assert any("same page twice" in n for n in got["notes"])


def test_stopping_early_is_said(monkeypatch):
    monkeypatch.setattr(c, "MAX_PAGES", 1)
    got = c.pull("stripe", {"key": KEY}, Fake(stripe))
    assert got["notes"] == ["invoices: stopped at 2 rows, there are more in Stripe."]


def test_rubbish_and_unknown_services():
    with pytest.raises(c.ConnectionProblem):
        c.pull("stripe", {"key": KEY}, lambda _r: ({}, b"<html>"))
    with pytest.raises(c.ConnectionProblem):
        c.pull("nope", {"key": KEY})
    assert c._NoRedirect().redirect_request() is None
    assert {s["id"] for s in c.catalogue()} == set(c.SERVICES)
