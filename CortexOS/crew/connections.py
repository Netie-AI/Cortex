"""Pull a company's own records from an online service, read only.

Only GET, only to the service's own fixed address, no redirect followed. The key is
used for this one pull and then forgotten: it is not stored, logged or put in an error.
What comes back is rows, handed to ``gather`` as a JSON file like any other source.

The idea of describing a service as data (fields, steps, how pages work) follows
OpenWorker's connector descriptors (MIT, Copyright (c) 2024 Andrew Ng). No code is copied.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlsplit

TIMEOUT_S = 30
MAX_PAGES = 200
MAX_ROWS = 50_000
MAX_PAGE_BYTES = 20_000_000
CELL_CHARS = 2000

Opener = Callable[[urllib.request.Request], tuple[dict[str, str], bytes]]


class ConnectionProblem(Exception):
    """Plain words for the person. Never holds the key."""


@dataclass(frozen=True)
class Service:
    id: str
    title: str
    gives: str
    fields: tuple[dict[str, str], ...]  # the last one is always the key
    steps: tuple[str, ...]
    tables: tuple[str, ...]
    host: str = ""
    patterns: dict[str, str] = field(default_factory=dict)


KEY = {"id": "key", "label": "Key", "secret": "yes"}
SERVICES: dict[str, Service] = {
    s.id: s
    for s in (
        Service(
            "hubspot", "HubSpot", "companies, contacts and deals", (KEY,),
            ("In HubSpot open Settings, then Integrations, then Private apps.",
             "Make an app that can only read companies, contacts and deals.",
             "Copy its access token and paste it here."),
            ("companies", "contacts", "deals"), "api.hubapi.com",
        ),
        Service(
            "stripe", "Stripe", "customers and invoices", (KEY,),
            ("In Stripe open Developers, then API keys.",
             "Make a restricted key with Read for customers and invoices only.",
             "Copy the key and paste it here."),
            ("customers", "invoices"), "api.stripe.com",
        ),
        Service(
            "shopify", "Shopify", "customers, orders and products",
            ({"id": "shop", "label": "Shop name", "secret": "", "hint": "the part before .myshopify.com"}, KEY),
            ("In Shopify admin open Settings, then Apps, then Develop apps.",
             "Make an app that can only read customers, orders and products.",
             "Copy its Admin API access token and paste it here."),
            ("customers", "orders", "products"), "{shop}.myshopify.com",
            {"shop": r"[a-z0-9][a-z0-9-]{0,59}"},
        ),
        Service(
            "airtable", "Airtable", "one table from a base",
            ({"id": "base", "label": "Base id", "secret": "", "hint": "starts with app"},
             {"id": "table", "label": "Table name", "secret": ""}, KEY),
            ("In Airtable open Builder hub, then Personal access tokens.",
             "Make a token that can only read records of this base.",
             "Copy the token and paste it here."),
            ("records",), "api.airtable.com",
            {"base": r"app[A-Za-z0-9]{5,30}", "table": r"[^/\\?#%\x00-\x1f]{1,100}"},
        ),
    )
}
SHOPIFY_VERSION = "2026-10"
HUBSPOT_FIELDS = {
    "companies": "name,domain,phone,city,country,industry,createdate",
    "contacts": "firstname,lastname,email,phone,company,createdate",
    "deals": "dealname,dealstage,amount,deal_currency_code,closedate,createdate",
}


def catalogue() -> list[dict[str, Any]]:
    return [
        {"id": s.id, "title": s.title, "gives": s.gives, "fields": list(s.fields), "steps": list(s.steps)}
        for s in SERVICES.values()
    ]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a: Any, **_k: Any) -> None:
        return None


def _open(req: urllib.request.Request) -> tuple[dict[str, str], bytes]:
    with urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT_S) as res:
        body = res.read(MAX_PAGE_BYTES + 1)
        if len(body) > MAX_PAGE_BYTES:
            raise ConnectionProblem("One page from this service is too large to read safely.")
        return {k.lower(): v for k, v in res.headers.items()}, body


def flat(row: dict[str, Any], prefix: str = "", depth: int = 0) -> dict[str, Any]:
    """One level of columns: ``customer.name``. Lists become a count and their text."""
    out: dict[str, Any] = {}
    for key, value in row.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict) and depth < 3:
            out.update(flat(value, f"{name}.", depth + 1))
        elif isinstance(value, list | dict):
            out[name] = json.dumps(value, ensure_ascii=False)[:CELL_CHARS]
        else:
            out[name] = value[:CELL_CHARS] if isinstance(value, str) else value
    return out


def _first(service: Service, table: str, values: dict[str, str], host: str) -> str:
    if service.id == "hubspot":
        return f"https://{host}/crm/v3/objects/{table}?" + urlencode(
            {"limit": 100, "properties": HUBSPOT_FIELDS[table]}
        )
    if service.id == "stripe":
        return f"https://{host}/v1/{table}?limit=100"
    if service.id == "shopify":
        extra = "&status=any" if table == "orders" else ""
        return f"https://{host}/admin/api/{SHOPIFY_VERSION}/{table}.json?limit=250{extra}"
    return f"https://{host}/v0/{values['base']}/{quote(values['table'], safe='')}?pageSize=100"


def _page(
    service: Service, table: str, first: str, headers: dict[str, str], body: Any
) -> tuple[list[dict[str, Any]], str]:
    """The rows on this page and the address of the next one, or ''."""
    if service.id == "hubspot":
        rows = [{"id": r.get("id"), **(r.get("properties") or {})} for r in body.get("results") or []]
        after = ((body.get("paging") or {}).get("next") or {}).get("after")
        return rows, f"{first}&{urlencode({'after': after})}" if after else ""
    if service.id == "stripe":
        rows = body.get("data") or []
        more = body.get("has_more") and rows
        return rows, f"{first}&{urlencode({'starting_after': rows[-1]['id']})}" if more else ""
    if service.id == "shopify":
        nxt = re.search(r'<([^>]+)>\s*;\s*rel="next"', headers.get("link", ""))
        info = (parse_qs(urlsplit(nxt[1]).query).get("page_info") or [""])[0] if nxt else ""
        base = first.split("?")[0]
        return body.get(table) or [], f"{base}?{urlencode({'limit': 250, 'page_info': info})}" if info else ""
    rows = [{"id": r.get("id"), **(r.get("fields") or {})} for r in body.get("records") or []]
    offset = body.get("offset")
    return rows, f"{first}&{urlencode({'offset': offset})}" if offset else ""


_WORDS = {
    401: "did not accept this key. Check that it was copied in full.",
    403: "accepted the key but it may not read this. Add read access for it.",
    404: "could not find this. Check the shop, base or table name.",
    429: "asked us to slow down. Try again in a few minutes.",
}


def pull(service_id: str, values: dict[str, str], opener: Opener = _open) -> dict[str, Any]:
    """``{tables: {name: rows}, notes: [text]}``. A table that stops early says so."""
    service = SERVICES.get(service_id)
    if service is None:
        raise ConnectionProblem("This service is not one we can read yet.")
    clean = {f["id"]: str(values.get(f["id"]) or "").strip() for f in service.fields}
    for f in service.fields:
        value, rule = clean[f["id"]], service.patterns.get(f["id"])
        if not value:
            raise ConnectionProblem(f"{f['label']} is missing.")
        if (rule and not re.fullmatch(rule, value)) or not value.isprintable():
            raise ConnectionProblem(f"{f['label']} does not look right.")
    key = clean["key"]
    if not re.fullmatch(r"[\x21-\x7e]{8,500}", key):
        raise ConnectionProblem("Key does not look right.")
    host = service.host.format(shop=clean.get("shop", ""))
    auth = {"X-Shopify-Access-Token": key} if service.id == "shopify" else {"Authorization": f"Bearer {key}"}
    tables: dict[str, list[dict[str, Any]]] = {}
    notes: list[str] = []
    for table in service.tables:
        first = url = _first(service, table, clean, host)
        rows: list[dict[str, Any]] = []
        pages = 0
        while url:
            if pages >= MAX_PAGES or len(rows) >= MAX_ROWS:
                notes.append(f"{table}: stopped at {len(rows)} rows, there are more in {service.title}.")
                break
            req = urllib.request.Request(url, headers={**auth, "Accept": "application/json"}, method="GET")
            try:
                headers, body = opener(req)
                rows_here, nxt = _page(service, table, first, headers, json.loads(body))
            except urllib.error.HTTPError as exc:
                why = _WORDS.get(exc.code, f"answered with error {exc.code}.")
                raise ConnectionProblem(f"{service.title} {why} ({table})") from None
            except (urllib.error.URLError, TimeoutError, OSError):
                raise ConnectionProblem(f"Could not reach {service.title}. Check the internet and try again.") from None
            except (ValueError, KeyError, AttributeError, TypeError):
                raise ConnectionProblem(f"{service.title} sent something we could not read ({table}).") from None
            if nxt == url:
                notes.append(f"{table}: {service.title} sent the same page twice, so we stopped.")
                break
            rows.extend(flat(r) for r in rows_here if isinstance(r, dict))
            url, pages = nxt, pages + 1
        tables[table] = rows
    return {"tables": tables, "notes": notes}
