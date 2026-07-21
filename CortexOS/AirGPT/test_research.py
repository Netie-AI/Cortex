"""Offline tests for research.py (OpenResearch library).

Covers: input validation / consistent ok-shape on failure, URL
classification (arxiv/github/generic), and arXiv/GitHub metadata fetch
failure+success shapes with the network mocked out via monkeypatch.

These tests never touch the real network: an autouse fixture patches
urllib.request.urlopen to raise if anything tries to call it, and each
network test explicitly substitutes its own fake response.

Run with: myenv python -m pytest test_research.py -v
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

import research


# --------------------------------------------------------------------------
# Fixtures: isolate the on-disk research folders per test, and forbid any
# real network access unless a test explicitly wires up a fake response.
# --------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _isolated_research_dir(tmp_path, monkeypatch):
    root = tmp_path / "research"
    monkeypatch.setattr(research, "RESEARCH", root)
    monkeypatch.setattr(research, "PAPERS", root / "papers")
    monkeypatch.setattr(research, "DRAFTS", root / "drafts")
    monkeypatch.setattr(research, "FIGURES", root / "figures")
    monkeypatch.setattr(research, "SOURCES", root / "sources")
    yield


@pytest.fixture(autouse=True)
def _block_network(monkeypatch):
    def _blocked(*_a, **_k):
        raise AssertionError("offline test attempted real network access via urlopen")

    monkeypatch.setattr(urllib.request, "urlopen", _blocked)
    yield


class _FakeResponse:
    """Minimal context-manager stand-in for http.client.HTTPResponse."""

    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


ARXIV_XML_OK = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2301.12345v2</id>
    <title>  Example   Paper   Title  </title>
    <summary>  This is the abstract.
    Second line.  </summary>
    <published>2023-01-30T18:00:00Z</published>
    <author><name>Alice Example</name></author>
    <author><name>Bob Example</name></author>
  </entry>
</feed>"""

ARXIV_XML_EMPTY = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
</feed>"""

GITHUB_JSON_OK = json.dumps(
    {
        "full_name": "openai/gpt-oss",
        "description": "An open weight model",
        "stargazers_count": 1234,
        "forks_count": 56,
        "language": "Python",
        "license": {"spdx_id": "MIT"},
        "html_url": "https://github.com/openai/gpt-oss",
        "homepage": "",
        "default_branch": "main",
        "topics": ["llm", "oss"],
    }
).encode("utf-8")


# --------------------------------------------------------------------------
# Input validation / consistent ok-shape on failure
# --------------------------------------------------------------------------


def test_save_draft_handles_none_title_and_markdown():
    out = research.save_draft(None, None)
    assert out["ok"] is True
    assert out["path"].endswith(".md")


def test_save_draft_handles_non_string_category():
    out = research.save_draft("t", "body", category=123)
    assert out["ok"] is True
    assert out["category"] == "123"


def test_ingest_upload_rejects_non_bytes_data():
    out = research.ingest_upload("paper.pdf", "not-bytes")
    assert out["ok"] is False
    assert "bytes" in out["error"]


def test_ingest_upload_rejects_empty_data():
    out = research.ingest_upload("paper.pdf", b"")
    assert out["ok"] is False
    assert "empty" in out["error"]


def test_ingest_upload_rejects_oversized_data(monkeypatch):
    monkeypatch.setattr(research, "MAX_UPLOAD_BYTES", 10)
    out = research.ingest_upload("paper.pdf", b"x" * 11)
    assert out["ok"] is False
    assert "too large" in out["error"]


def test_ingest_upload_accepts_valid_bytes_and_missing_filename():
    out = research.ingest_upload(None, b"hello world")
    assert out["ok"] is True
    assert out["bytes"] == 11
    assert out["name"] == "upload"


def test_certify_source_rejects_empty_name():
    # Regression: an empty path_or_name used to match (and certify) the
    # first source file found, because "" in p.name is always True.
    research.ingest_upload("paper.pdf", b"hello")
    out = research.certify_source("")
    assert out["ok"] is False
    assert "required" in out["error"]


def test_certify_source_rejects_whitespace_only_name():
    out = research.certify_source("   ")
    assert out["ok"] is False


def test_certify_source_not_found():
    out = research.certify_source("does-not-exist")
    assert out["ok"] is False
    assert out["error"] == "source not found"


def test_certify_source_handles_corrupted_metadata():
    research.ensure()
    bad = research.SOURCES / "20240101_000000-broken.json"
    bad.write_text("{not valid json", encoding="utf-8")
    out = research.certify_source("broken")
    assert out["ok"] is False
    assert "corrupted" in out["error"]


def test_certify_source_success_roundtrip():
    up = research.ingest_upload("mypaper.pdf", b"content")
    assert up["ok"] is True
    out = research.certify_source("mypaper", note="looks good")
    assert out["ok"] is True
    assert out["source"]["review"] == "certified"
    assert out["source"]["note"] == "looks good"


def test_list_library_empty_dirs():
    out = research.list_library()
    assert out["ok"] is True
    assert out["drafts"] == []
    assert out["papers"] == []
    assert out["sources"] == []


def test_list_library_clamps_bad_limit():
    research.save_draft("a", "body")
    out = research.list_library(limit=-5)
    assert out["ok"] is True
    assert out["drafts"] == []  # clamped to 0

    out2 = research.list_library(limit="not-a-number")
    assert out2["ok"] is True
    assert len(out2["drafts"]) == 1  # falls back to default 80


def test_list_library_survives_corrupted_source_json():
    research.ensure()
    (research.SOURCES / "broken.json").write_text("{oops", encoding="utf-8")
    out = research.list_library()
    assert out["ok"] is True
    assert len(out["sources"]) == 1  # degrades to a bare path entry, no crash


def test_list_library_skips_file_that_vanishes_mid_scan(monkeypatch):
    research.save_draft("gone", "body")
    orig_stat = research._stat_or_none

    def flaky_stat(p):
        if "gone" in p.name:
            return None  # simulate a race: file deleted between glob and stat
        return orig_stat(p)

    monkeypatch.setattr(research, "_stat_or_none", flaky_stat)
    out = research.list_library()
    assert out["ok"] is True
    assert out["drafts"] == []


def test_arxiv_skeleton_never_raises_on_none_body():
    # Regression: abstract or body[:400] used to crash when abstract was
    # falsy and body was None (slicing happens before the `or` short
    # circuits).
    text = research.arxiv_skeleton("Title", None, abstract="")
    assert "Title" in text
    assert "TBD" in text


def test_slug_handles_non_string_input():
    assert research._slug(123) == "123"
    assert research._slug(None) == "note"
    assert research._slug("") == "note"
    assert research._slug("Hello, World!") == "hello-world"


# --------------------------------------------------------------------------
# URL classification
# --------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [None, "", "   ", "not a url", "notaurl", "ftp://foo.com/x"])
def test_classify_url_rejects_invalid(bad):
    out = research.classify_url(bad)
    assert out["ok"] is False


@pytest.mark.parametrize(
    "url,expected_id",
    [
        ("https://arxiv.org/abs/2301.12345", "2301.12345"),
        ("https://arxiv.org/abs/2301.12345v2", "2301.12345v2"),
        ("https://arxiv.org/pdf/2301.12345.pdf", "2301.12345"),
        ("http://arxiv.org/pdf/2301.12345v1", "2301.12345v1"),
        ("arxiv.org/abs/2301.12345", "2301.12345"),
        ("https://arxiv.org/abs/hep-th/9901001", "hep-th/9901001"),
    ],
)
def test_classify_url_arxiv(url, expected_id):
    out = research.classify_url(url)
    assert out["ok"] is True
    assert out["kind"] == "arxiv"
    assert out["id"] == expected_id


def test_classify_url_arxiv_with_no_id_in_path():
    out = research.classify_url("https://arxiv.org")
    assert out["ok"] is True
    assert out["kind"] == "arxiv"
    assert out["id"] is None


@pytest.mark.parametrize(
    "url,owner,repo",
    [
        ("https://github.com/openai/gpt-oss", "openai", "gpt-oss"),
        ("https://github.com/openai/gpt-oss.git", "openai", "gpt-oss"),
        ("github.com/openai/gpt-oss/tree/main", "openai", "gpt-oss"),
        ("https://github.com/openai/gpt-oss/issues/12", "openai", "gpt-oss"),
    ],
)
def test_classify_url_github(url, owner, repo):
    out = research.classify_url(url)
    assert out["ok"] is True
    assert out["kind"] == "github"
    assert out["owner"] == owner
    assert out["repo"] == repo


def test_classify_url_github_without_repo():
    out = research.classify_url("https://github.com/openai")
    assert out["ok"] is True
    assert out["kind"] == "github"
    assert out["owner"] is None
    assert out["repo"] is None


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/some/page",
        "https://raw.githubusercontent.com/openai/gpt-oss/main/README.md",
        "https://en.wikipedia.org/wiki/Transformer",
    ],
)
def test_classify_url_generic(url):
    out = research.classify_url(url)
    assert out["ok"] is True
    assert out["kind"] == "generic"


# --------------------------------------------------------------------------
# Network-mocked failure + success shapes
# --------------------------------------------------------------------------


def test_fetch_arxiv_metadata_rejects_unrecognizable_input():
    out = research.fetch_arxiv_metadata("not an id or url")
    assert out["ok"] is False
    assert "error" in out


def test_fetch_arxiv_metadata_handles_url_error(monkeypatch):
    def _raise(*_a, **_k):
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", _raise)
    out = research.fetch_arxiv_metadata("2301.12345")
    assert out["ok"] is False
    assert out["id"] == "2301.12345"


def test_fetch_arxiv_metadata_handles_http_error(monkeypatch):
    def _raise(*_a, **_k):
        raise urllib.error.HTTPError("http://export.arxiv.org", 500, "Server Error", None, None)

    monkeypatch.setattr(urllib.request, "urlopen", _raise)
    out = research.fetch_arxiv_metadata("2301.12345")
    assert out["ok"] is False
    assert "500" in out["error"]


def test_fetch_arxiv_metadata_handles_malformed_xml(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _FakeResponse(b"<not-xml"))
    out = research.fetch_arxiv_metadata("2301.12345")
    assert out["ok"] is False
    assert "parse" in out["error"]


def test_fetch_arxiv_metadata_handles_empty_feed(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _FakeResponse(ARXIV_XML_EMPTY))
    out = research.fetch_arxiv_metadata("2301.12345")
    assert out["ok"] is False
    assert out["id"] == "2301.12345"


def test_fetch_arxiv_metadata_success(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _FakeResponse(ARXIV_XML_OK))
    out = research.fetch_arxiv_metadata("https://arxiv.org/abs/2301.12345v2")
    assert out["ok"] is True
    assert out["id"] == "2301.12345v2"
    assert out["title"] == "Example Paper Title"
    assert "abstract" in out["summary"]
    assert out["authors"] == ["Alice Example", "Bob Example"]
    assert out["pdf_url"] == "https://arxiv.org/pdf/2301.12345v2"


def test_fetch_github_metadata_rejects_unrecognizable_input():
    out = research.fetch_github_metadata("https://example.com/not/github")
    assert out["ok"] is False


def test_fetch_github_metadata_handles_404(monkeypatch):
    def _raise(*_a, **_k):
        raise urllib.error.HTTPError("https://api.github.com", 404, "Not Found", None, None)

    monkeypatch.setattr(urllib.request, "urlopen", _raise)
    out = research.fetch_github_metadata("https://github.com/nobody/nothing")
    assert out["ok"] is False
    assert "not found" in out["error"]


def test_fetch_github_metadata_handles_rate_limit(monkeypatch):
    def _raise(*_a, **_k):
        raise urllib.error.HTTPError("https://api.github.com", 403, "Forbidden", None, None)

    monkeypatch.setattr(urllib.request, "urlopen", _raise)
    out = research.fetch_github_metadata("https://github.com/openai/gpt-oss")
    assert out["ok"] is False
    assert "rate limit" in out["error"] or "forbidden" in out["error"]


def test_fetch_github_metadata_success(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _FakeResponse(GITHUB_JSON_OK))
    out = research.fetch_github_metadata("https://github.com/openai/gpt-oss")
    assert out["ok"] is True
    assert out["owner"] == "openai"
    assert out["repo"] == "gpt-oss"
    assert out["stars"] == 1234
    assert out["license"] == "MIT"
    assert out["topics"] == ["llm", "oss"]


def test_fetch_github_metadata_tolerates_missing_license(monkeypatch):
    payload = json.dumps({"full_name": "a/b", "stargazers_count": 0}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _FakeResponse(payload))
    out = research.fetch_github_metadata("https://github.com/a/b")
    assert out["ok"] is True
    assert out["license"] == ""


def test_fetch_url_metadata_dispatches_to_arxiv(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _FakeResponse(ARXIV_XML_OK))
    out = research.fetch_url_metadata("https://arxiv.org/abs/2301.12345v2")
    assert out["ok"] is True
    assert out["kind"] == "arxiv"
    assert out["title"] == "Example Paper Title"


def test_fetch_url_metadata_dispatches_to_github(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _FakeResponse(GITHUB_JSON_OK))
    out = research.fetch_url_metadata("https://github.com/openai/gpt-oss")
    assert out["ok"] is True
    assert out["kind"] == "github"
    assert out["stars"] == 1234


def test_fetch_url_metadata_generic_never_touches_network():
    # urlopen is patched to raise by the autouse _block_network fixture,
    # so this proves generic URLs are classified without any fetch.
    out = research.fetch_url_metadata("https://example.com/some/article")
    assert out["ok"] is True
    assert out["kind"] == "generic"


def test_fetch_url_metadata_invalid_url_short_circuits():
    out = research.fetch_url_metadata("")
    assert out["ok"] is False
