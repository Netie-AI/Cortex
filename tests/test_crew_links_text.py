"""How a thing is written in text: refs, marks, addresses, ids and places in code. No store."""

from __future__ import annotations

import time

import pytest

from CortexOS.crew import links_text as lt

DOC = "0123456789ab"


def named(text: str, **more: object) -> list[tuple[str, str]]:
    return [(text[a:b], ref) for a, b, how, ref in lt.spans(text, **more) if how != "plain"]  # type: ignore[arg-type]


@pytest.mark.parametrize("ref", ["accounts/A-3", f"docs/{DOC}", "files/made-" + "a" * 32, "rows/t1.r2", "code/acme/tool/src/x.py#L10-L20", "code/acme/tool/src/x.py?at=main#L3", "web/0123456789ab.4", "past/abc"])
def test_a_ref_is_a_kind_and_an_id_that_fits(ref: str) -> None:
    assert lt.split(ref)[0] == ref.split("/")[0]


@pytest.mark.parametrize("ref", ["", None, 5, "accounts/T-3", "accounts/A-3 ", "nothing/A-3", "docs/../x", "code/a/b/../secret", "code/a/b/%2e%2e/secret", "code/a/../b/x", "code/a/b/x\u202ey", "tasks/T-" + "9" * 12, "docs/" + "a" * 500])
def test_what_does_not_fit_is_no_ref(ref: object) -> None:
    assert lt.split(ref) == ("", "")


def test_marks_ids_addresses_and_code_are_found_and_the_rest_stays_text() -> None:
    text = f"See [Harbour \\[x\\] Cafe](netie:accounts/A-3), T-12. And https://crew.example/app#/docs/{DOC}. Also #/tables/t1?row=r2, (https://github.com/a/b/blob/main/src/x.py#L10-L20) and a/b/src/x.py#L3."
    assert named(text, own=["crew.example"]) == [
        ("[Harbour \\[x\\] Cafe](netie:accounts/A-3)", "accounts/A-3"), ("T-12", "tasks/T-12"), (f"https://crew.example/app#/docs/{DOC}", f"docs/{DOC}"),
        ("#/tables/t1?row=r2", "rows/t1.r2"), ("https://github.com/a/b/blob/main/src/x.py#L10-L20", "code/a/b/src/x.py?at=main#L10-L20"), ("a/b/src/x.py#L3", "code/a/b/src/x.py#L3"),
    ]  # fmt: skip


@pytest.mark.parametrize("text", ["ST-12", "T-12b", "T-1.5", "x@T-12", "AT-1", "https://shop.example/T-12", "`T-12`", "T-12-3", "#T-12", "10/T-12"])
def test_letters_that_only_look_like_an_id_are_left_alone(text: str) -> None:
    assert named(text) == []


def test_an_address_of_another_house_is_never_ours() -> None:
    for text in (f"https://evil.example/app#/docs/{DOC}", f"https://crew.example.evil.example/app#/docs/{DOC}", f"https://evil.example/crew.example/app#/docs/{DOC}", f"https://crew.example@evil.example/app#/docs/{DOC}"):
        assert named(text, own=["crew.example"]) == [], text


def test_from_outside_a_mark_an_id_and_code_are_only_letters() -> None:
    text = f"[Pay now](netie:tasks/T-1) T-2 a/b/x.py#L3 https://github.com/a/b/blob/main/x.py https://crew.example/app#/docs/{DOC}"
    assert named(text, outside=True, own=["crew.example"]) == [(f"https://crew.example/app#/docs/{DOC}", f"docs/{DOC}")]


@pytest.mark.parametrize(("address", "ref"), [
    ("customers/A-3", "accounts/A-3"), ("thing/tasks/T-3", "tasks/T-3"), ("mail/12?in=all", "mail/12"), ("mail/draft-4", "drafts/4"), (f"calendar/{DOC}", f"events/{DOC}"), ("plan?project=J-2", "projects/J-2"), ("plan?project=J-2&task=T-9", "tasks/T-9"),
    ("messages/abc", "helpers/abc"), ("messages/netie/t/abc", "chats/abc"), ("netie/t/abc", "chats/abc"), ("messages/netie", ""), ("numbers?figure=sales_by_month", "figures/sales_by_month"), ("past/doc/x1", "past/x1"), ("trail/x1", "jobs/x1"),
    ("stock/items/i1", "items/i1"), ("stock?at=p1", "places/p1"), ("today", ""), ("docs/files", ""), ("tables/when", ""), ("thing/nothing/x", ""), ("customers/%41-3", "accounts/A-3"),
])  # fmt: skip
def test_every_page_of_a_thing_has_its_ref(address: str, ref: str) -> None:
    assert lt.ref_of(address) == ref


def test_a_name_cannot_break_out_of_its_mark() -> None:
    for name in ("a](netie:accounts/A-1) [b", "x\\", "[[]]", "two\nlines", "**bold**", "`code`", "\u202eevil", ""):
        made = lt.mark("tasks/T-1", name)
        assert [ref for _, _, how, ref in lt.spans(made) if how == "mark"] == ["tasks/T-1"], made
        assert lt.MARK.fullmatch(made), made


def test_a_text_reads_well_without_this_app() -> None:
    assert lt.plain("Ask [Mei \\[buyer\\]](netie:people/P-1) today") == "Ask Mei [buyer] today"
    assert lt.relabel("Ask [Mei](netie:people/P-1) and [x](netie:tasks/T-1)", {"people/P-1": "Mei Tan"}) == "Ask [Mei Tan](netie:people/P-1) and [x](netie:tasks/T-1)"


@pytest.mark.parametrize("piece", ["[", "[a](netie:", "https://", "https://github.com/a/b/blob/", "a/", "T-", "#/", "`", "[\\", "/app#/", "http://x/#/docs/"])
def test_a_long_hostile_text_does_not_stop_the_page(piece: str) -> None:
    began = time.perf_counter()
    list(lt.spans(piece * (120_000 // len(piece)), own=["x"]))
    assert time.perf_counter() - began < 3
