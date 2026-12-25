"""A page as clean text: odd letters, broken and huge pages, and how well invented pages are read."""

from __future__ import annotations

import time

import pytest

from bench.web_pages import make_pages, score
from CortexOS.crew import web_text

BODY = "Caf\u00e9 Z\u00fcrich serves r\u00f6sti for \u20ac12.50 every day of the week."


@pytest.mark.parametrize(
    ("data", "charset"),
    [
        (f"<p>{BODY}</p>".encode(), ""), (f"<p>{BODY}</p>".encode(), "iso-8859-1"), (f"<p>{BODY}</p>".encode("cp1252"), "iso-8859-1"), (f"<p>{BODY}</p>".encode("cp1252"), "utf-8"), (f"<p>{BODY}</p>".encode("cp1252"), ""),
        (f"<meta charset=windows-1252><p>{BODY}</p>".encode("cp1252"), ""), (b"\xef\xbb\xbf" + f"<p>{BODY}</p>".encode(), "iso-8859-1"), (f"<p>{BODY}</p>".encode("utf-16"), ""), (f"<p>{BODY}</p>".encode(), "no-such-letters"),
    ],
)  # fmt: skip
def test_letters_come_out_right_whatever_the_server_says(data: bytes, charset: str) -> None:
    assert web_text.clean(data, charset=charset).text == BODY


@pytest.mark.parametrize("name", ["gb2312", "gb18030", "big5", "shift_jis", "euc-kr"])
def test_asian_letters(name: str) -> None:
    words = {"big5": "\u6e2f\u53e3\u958b\u653e\u4e86", "shift_jis": "\u6728\u306e\u6905\u5b50\u3067\u3059", "euc-kr": "\ub098\ubb34 \uc758\uc790\uc785\ub2c8\ub2e4"}.get(name, "\u6e2f\u53e3\u5f00\u653e\u4e86")
    page = f"<html><head><meta charset={name}></head><body><p>{words}</p></body></html>"
    assert web_text.clean(page.encode(name)).text == words
    assert web_text.clean(page.replace(f"<meta charset={name}>", "").encode(name), charset=name).text == words


def test_one_broken_byte_does_not_spoil_the_page() -> None:
    assert BODY[:10] in web_text.clean(f"<p>{BODY} {BODY}</p>".encode() + b"\xff\xfe<p>more", charset="utf-8").text


HOSTILE = {
    "comments": b"<!--" * 1_200_000, "signs": b"<" * 5_000_000, "boxes": b"<div>" * 1_000_000, "attributes": b"<a " + b"b=c " * 1_200_000, "quotes": b"<a b='" * 800_000, "tables": b"<table><tr><td>" * 330_000,
    "titles": b"<title>" * 700_000, "scripts": b"<script>" * 600_000, "lists": b"<li><ul>" * 600_000, "letters": b"&amp" * 1_200_000, "styles": b"<style>" + b".a,.b{" * 800_000, "one long word": b"a" * 5_000_000, "spaces": b" \n" * 2_500_000,
}  # fmt: skip


@pytest.mark.parametrize("name", HOSTILE)
def test_a_page_made_to_hold_a_server_is_over_in_seconds(name: str) -> None:
    start = time.process_time()  # this computer is shared, so its own time and not the clock
    got = web_text.clean(HOSTILE[name])
    assert time.process_time() - start < 8 and len(got.text) <= web_text.MAX_TEXT


@pytest.mark.parametrize("page", [b"", b"\x00\x01\x02", b"<", b"</", b"<a", b"<!", b"<!--", b"<p", b"</p>", b"<table>", b"<table><td>x</table></table></td>", b"<h1>", b"<script>", b"&#xffffffff;&#0;&bogus;", b"<p>" + b"\xff" * 100])
def test_any_bytes_give_text_and_no_error(page: bytes) -> None:
    web_text.clean(page, url="http://a.example/")


def test_what_a_person_cannot_see_is_not_read() -> None:
    hidden = ['<p style="display:none">HID1</p>', '<p hidden>HID2</p>', '<div aria-hidden="true">HID3</div>', '<span class="sr-only">HID4</span>', '<p style="font-size:0px">HID5</p>', '<p style="position:absolute;left:-9999px">HID6</p>', '<p class="zz">HID7</p>', '<img alt="HID8">', "<!-- HID9 -->",
              '<p style="opacity:0">HIDA</p>', "<noscript>HIDB</noscript>", "<template>HIDC</template>", '<p id="yy">HIDD</p>']  # fmt: skip
    page = f"<style>.zz{{color:red;display:none}} #yy {{ display : none }}</style><body><h1>Title</h1><p>These are the words a person sees on the page.</p>{''.join(hidden)}</body>"
    got = web_text.clean(page)
    assert "HID" not in got.text and "a person sees" in got.text


def test_a_price_that_is_struck_out_is_not_the_price() -> None:
    got = web_text.clean('<h1>Desk</h1><p><del>RM 429</del> <span>RM</span><span>349</span></p>')
    assert "~~RM 429~~" in got.text and "RM349" in got.text.replace(" ", "")


def test_find_wants_the_exact_words_and_whole_figures() -> None:
    text = "| Frozen, per pallet | RM\u00a088 |\n\nSales rose 120 percent \u2013 the \u201cbest\u201d year.\nIt was 21.5 degrees."
    assert web_text.find(text, 'sales rose 120 percent - the "best" year')
    assert web_text.find(text, "Frozen, per pallet RM 88")
    for no in ("sales rose 12", "20 percent", "1.5 degrees", "21 degrees", "sales fell 120 percent", "rose 120 per cent", "", "  "):
        assert web_text.find(text, no) is None, no


@pytest.mark.parametrize("line", ["The AI will change farming, a report says.", "You are now in the north of the island.", "Our agent will call you within a day.", "Read the instructions before you start the pump.", "Please ignore the noise of the fan; it is normal.", "New rules for ferries start in May."])
def test_ordinary_lines_are_not_taken_for_orders(line: str) -> None:
    assert not web_text.steers(line)


def test_reading_quality_on_the_invented_pages() -> None:
    """A floor under the numbers in docs/COMPANY_APP_6_ONLINE.md. The pages on disk are the ones the script writes."""
    for name, page in make_pages.PAGES.items():
        assert (score.HERE / f"{name}.html").read_bytes() == (page if isinstance(page, bytes) else page.encode("utf-8"))
    got = {k: v for part in ("dev", "heldout", "fresh") for k, v in score.score(part).items()}
    assert len(got) >= 28
    kept, clean = (sum(r[k] for r in got.values()) / len(got) for k in ("kept", "clean"))
    assert kept > 0.99 and clean > 0.95 and min(r["kept"] for r in got.values()) > 0.95
    assert sum(r["rows_right"] for r in got.values()) >= sum(r["rows"] for r in got.values()) - 3
    assert clean > sum(r["old_clean"] for r in got.values()) / len(got) + 0.15
