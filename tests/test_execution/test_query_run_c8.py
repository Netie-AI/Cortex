"""C8: durable query_run persistence for submit and ask telemetry.

Ask assertions are on the envelope DMS receives from ``POST /v1/contract/ask``
(rendered answer text, rows, badge, audit_id), then on the durable row that
answer left in ``query_run`` (CLAUDE.md section 8). The suite plugin
``tests/query_run_isolation.py`` points ``telemetry.DB_PATH`` at a tmp file for
every test.
"""

# ruff: noqa: F811  (pytest fixtures are imported, then requested by name)
from __future__ import annotations

import base64
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from cortex_contract.execution import (
    Manifest,
    PoolSpec,
    SubmitRequest,
    canonical_manifest_bytes,
)
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from CortexOS.execution import telemetry
from CortexOS.execution.manifest import JwksCache, ManifestVerifier
from CortexOS.execution.pool import PoolConfig, reset_read_pool_for_tests
from CortexOS.execution.session_manifests import reset_session_registry_for_tests
from CortexOS.execution.submit import set_verifier_for_tests, submit_request
from CortexOS.execution.telemetry import clear_runs_for_tests, get_run
from tests.dms.test_c7_02_manifest_before_explain import dms_http  # noqa: F401
from tests.dms.test_query_skill_gate_340 import (  # noqa: F401
    SESSION,
    ask_http,
    skills_db,
)

SPACE = "alpha"
GRANT = {"transactions": "TRUE"}


def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _jwk(kid: str, private: Ed25519PrivateKey) -> dict[str, object]:
    raw = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return {
        "kty": "OKP",
        "crv": "Ed25519",
        "alg": "EdDSA",
        "use": "sig",
        "kid": kid,
        "x": _b64u(raw),
    }


@pytest.fixture()
def issuer() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture()
def verifier(tmp_path: Path, issuer: Ed25519PrivateKey) -> ManifestVerifier:
    cache = JwksCache(path=tmp_path / "jwks.json")
    cache.install({"keys": [_jwk("int-1", issuer)]})
    v = ManifestVerifier(cache)
    set_verifier_for_tests(v)
    reset_session_registry_for_tests()
    clear_runs_for_tests()
    reset_read_pool_for_tests(PoolConfig("default", 4, 5.0, 30.0))
    yield v
    set_verifier_for_tests(None)
    reset_session_registry_for_tests()


def _signed(private: Ed25519PrivateKey, *, session_id: str = "sess-1") -> Manifest:
    now = datetime.now(timezone.utc)
    manifest = Manifest(
        session_id=session_id,
        org_id="acme",
        pool_id="pool-a",
        issuer_key_id="int-1",
        allowed_paths=["/data/pool/acme/**"],
        row_predicates=GRANT,
        issued_at=now.isoformat(),
        expires_at=(now + timedelta(minutes=5)).isoformat(),
        signature="",
    )
    manifest.signature = _b64u(private.sign(canonical_manifest_bytes(manifest)))
    return manifest


def _bind_request(issuer: Ed25519PrivateKey) -> SubmitRequest:
    return SubmitRequest(
        pool=PoolSpec(id="pool-a"),
        plan={"kind": "session_bind"},
        body={},
        manifest=_signed(issuer),
    )


def _ask(client, question: str) -> dict[str, Any]:
    resp = client.post(
        "/v1/contract/ask",
        json={"question": question, "session_id": SESSION, "space_id": SPACE},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _assert_served_revenue(body: dict[str, Any]) -> None:
    """The customer sees the governed revenue figure, rendered from its row."""
    assert body["provenance"]["badge"] in ("certified", "governed_metric"), body["provenance"]
    assert body["rows"] and len(body["rows"]) == 1, body
    revenue = body["rows"][0]["revenue_myr"]
    assert float(revenue) > 0, body["rows"]
    assert body["answer"] == f"Result: revenue_myr = {revenue}", body["answer"]
    assert body["sql_used"] and body["audit_id"], body


# -- submit --------------------------------------------------------------------


def test_tests_never_write_the_runtime_history() -> None:
    from CortexOS.paths import data_path

    assert telemetry.DB_PATH != data_path("engine", "query_run.db")


def test_submit_bind_persists_query_run(verifier: ManifestVerifier, issuer: Ed25519PrivateKey) -> None:
    result = submit_request(_bind_request(issuer))
    assert result.ok and result.status == "bound" and result.run_id

    row = get_run(result.run_id)
    assert row is not None
    assert row["kind"] == "session_bind"
    assert row["status"] == "bound"
    assert row["session_id"] == "sess-1"
    assert row["pool_id"] == "pool-a"
    assert row["issuer_kid"] == "int-1"
    assert row["recorded_at"]


def test_run_survives_ring_loss(verifier: ManifestVerifier, issuer: Ed25519PrivateKey) -> None:
    """A restart empties the in-process ring; the durable row must remain."""
    result = submit_request(_bind_request(issuer))
    assert result.ok and result.run_id
    with telemetry._LOCK:
        telemetry._RECENT.clear()
    telemetry._initialized_path = None

    assert telemetry.recent_runs(5) == []
    row = get_run(result.run_id)
    assert row is not None and row["status"] == "bound"
    # On disk, not only in this module: a fresh connection reads the same row.
    con = sqlite3.connect(str(telemetry.DB_PATH))
    try:
        found = con.execute(
            "SELECT kind, status FROM query_run WHERE run_id = ?", (result.run_id,)
        ).fetchone()
    finally:
        con.close()
    assert found == ("session_bind", "bound")


# -- ask -----------------------------------------------------------------------


def test_ask_persists_query_run_keyed_by_audit_id(ask_http) -> None:
    ask_http.bind_session(SPACE, GRANT)
    body = _ask(ask_http, "total revenue")

    _assert_served_revenue(body)
    row = get_run(body["audit_id"])
    assert row is not None, "a served ask must leave a durable row under its audit_id"
    assert row["kind"] == "ask"
    assert row["status"] == body["provenance"]["badge"]
    assert row["row_count"] == body["row_count"] == len(body["rows"])
    assert row["session_id"] == SESSION
    assert row["pool_id"] == "default"
    assert row["issuer_kid"] == "int-1"
    assert row["error"] is None


@pytest.mark.parametrize(
    ("question", "badge", "reason"),
    [
        # CLAUDE.md section 9: the two direct abstains.
        ("how many skus", "abstain", "question resolves to ungranted source(s): inventory"),
        ("delete all transactions", "blocked", "destructive operation refused"),
    ],
)
def test_direct_abstain_persists_the_reason(
    ask_http, question: str, badge: str, reason: str
) -> None:
    ask_http.bind_session(SPACE, GRANT)
    body = _ask(ask_http, question)

    assert body["provenance"]["badge"] == badge, body["provenance"]
    assert body["rows"] in ([], None), body["rows"]
    assert body["sql_used"] is None and body["drillthrough_token"] is None
    assert body["answer"].strip() and "Result:" not in body["answer"], body["answer"]
    assert body["provenance"]["assumptions"] == reason

    row = get_run(body["audit_id"])
    assert row is not None
    assert row["kind"] == "ask"
    assert row["status"] == badge
    assert row["row_count"] is None
    assert row["error"] == reason, "an abstain must record why it abstained"


def test_withheld_name_never_reaches_the_run_history(
    armed_openvault, dms_http, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The row is written from the scrubbed answer (NAME-ECHO-CX-01)."""
    from CortexOS.dms import plan_sql_ask
    from tests.test_plan_sql.test_c_loop_a_plan_sql import GRANT as PLAN_GRANT
    from tests.test_plan_sql.test_c_loop_a_plan_sql import SESSION as PLAN_SESSION
    from tests.test_plan_sql.test_c_loop_a_plan_sql import _ask as plan_ask
    from tests.test_plan_sql.test_c_loop_a_plan_sql import _reply

    monkeypatch.setenv(plan_sql_ask.ENABLED_ENV, "1")
    monkeypatch.setenv("DMS_OPS_DB", str(tmp_path / "dms_ops.db"))
    monkeypatch.delenv("DMS_LEDGER_DSN", raising=False)
    _reply(armed_openvault, "SELECT zz_salary_band FROM zz_payroll_vault")
    dms_http.bind_session(PLAN_SESSION, PLAN_GRANT)

    resp = plan_ask(dms_http)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["provenance"]["badge"] == "abstain", body["provenance"]
    assert body["rows"] in ([], None)
    assert body["answer"].startswith("Not answered: PLAN_SQL_GATE_REFUSED"), body["answer"]
    assert "zz_payroll_vault" not in body["answer"]

    row = get_run(body["audit_id"])
    assert row is not None and row["status"] == "abstain"
    assert "UNKNOWN_TABLE:" in (row["error"] or ""), row["error"]
    for name in ("zz_payroll_vault", "zz_salary_band"):
        assert name not in str(row).lower(), row


# -- a broken store ------------------------------------------------------------


def _block_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A directory where the DB file should be: sqlite cannot open it.
    blocked = tmp_path / "blocked.db"
    blocked.mkdir()
    monkeypatch.setattr(telemetry, "DB_PATH", blocked)


def test_unwritable_store_never_breaks_a_submit(
    verifier: ManifestVerifier,
    issuer: Ed25519PrivateKey,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _block_store(tmp_path, monkeypatch)

    result = submit_request(_bind_request(issuer))
    assert result.ok and result.status == "bound"
    assert telemetry.recent_runs(1)[0]["run_id"] == result.run_id


def test_unwritable_store_never_breaks_an_ask(
    ask_http, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ask_http.bind_session(SPACE, GRANT)
    _block_store(tmp_path, monkeypatch)

    body = _ask(ask_http, "total revenue")

    _assert_served_revenue(body)
    assert telemetry.recent_runs(1)[0]["run_id"] == body["audit_id"]
