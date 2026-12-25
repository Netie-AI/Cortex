"""#263 T2-RESP: an imported app archive is bounded and cannot write beside its folder.

Each must-fail goes red when its guard in ``app_package.safe_extract`` is removed.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from CortexOS.execution import app_package, app_store


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_store, "DB_PATH", tmp_path / "apps.db")
    monkeypatch.setattr(app_store, "APPS_ROOT", tmp_path / "apps")
    app_store.init()


def _ids() -> set[str]:
    return {str(a["id"]) for a in app_store.list_apps()}


def _nothing_left(tmp_path: Path) -> bool:
    incoming = tmp_path / "apps" / "incoming"
    return not incoming.exists() or not any(incoming.iterdir())


def test_must_fail_too_many_entries_is_refused_and_nothing_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_package, "MAX_ARCHIVE_ENTRIES", 3)
    before = _ids()
    out = app_store.import_zip_bytes(_zip({f"f{i}.py": b"x = 1" for i in range(4)}))
    assert out == {"ok": False, "error": "invalid_zip:archive_too_many_entries:4"}
    assert _ids() == before
    assert _nothing_left(tmp_path)


def test_must_fail_an_archive_that_unpacks_too_large_is_refused_before_a_byte_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_package, "MAX_ARCHIVE_BYTES", 1000)
    bomb = _zip({"main.py": b"print(1)", "big.txt": b"0" * 5000})
    assert len(bomb) < 1000  # small on the wire, large on disk
    before = _ids()
    out = app_store.import_zip_bytes(bomb)
    assert out == {"ok": False, "error": "invalid_zip:archive_too_large:5008"}
    assert _ids() == before
    assert _nothing_left(tmp_path)


def test_must_fail_a_member_aimed_at_a_sibling_folder_is_not_written(tmp_path: Path) -> None:
    dest = tmp_path / "app"
    archive = tmp_path / "a.zip"
    archive.write_bytes(_zip({"../app-evil/x.py": b"x = 1", "main.py": b"print(1)"}))
    unsafe = app_package.safe_extract(archive, dest)
    assert unsafe == ["../app-evil/x.py"]
    assert not (tmp_path / "app-evil").exists()
    assert (dest / "main.py").read_bytes() == b"print(1)"


def test_must_pass_an_archive_at_the_limits_still_imports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app_package, "MAX_ARCHIVE_ENTRIES", 2)
    monkeypatch.setattr(app_package, "MAX_ARCHIVE_BYTES", 16)
    out = app_store.import_zip_bytes(_zip({"main.py": b"print(1)", "b.py": b"y = 2222"}))
    assert out["ok"] is True
    assert out["app"]["status"]


def test_folder_import_limits_fit_inside_the_archive_limits() -> None:
    assert app_store.MAX_FOLDER_FILES <= app_package.MAX_ARCHIVE_ENTRIES
    assert app_store.MAX_FOLDER_BYTES <= app_package.MAX_ARCHIVE_BYTES
