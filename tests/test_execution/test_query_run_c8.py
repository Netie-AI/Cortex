"""C8 — durable query_run persistence for submit and ask telemetry."""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cortex_contract.answer import AskRequest
from cortex_contract.execution import (
    Manifest,
    PoolSpec,
    SubmitRequest,
    canonical_manifest_bytes,
)
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from CortexOS.api.contract_routes import contract_ask
from CortexOS.execution import telemetry
from CortexOS.execution.manifest import JwksCache, ManifestVerifier
from CortexOS.execution.pool import PoolConfig, reset_read_pool_for_tests
from CortexOS.execution.session_manifests import reset_session_registry_for_tests
from CortexOS.execution.submit import set_verifier_for_tests, submit_request
from CortexOS.execution.telemetry import clear_runs_for_tests, get_run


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


@pytest.fixture(scope="module", autouse=True)
def ensure_db():
    from bench.accuracy import _ensure_db_loaded

    _ensure_db_loaded()
    yield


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
        row_predicates={
            "inventory": "1=1",
            "suppliers": "1=1",
            "orders": "tenant_id = 'acme'",
        },
        issued_at=now.isoformat(),
        expires_at=(now + timedelta(minutes=5)).isoformat(),
        signature="",
    )
    manifest.signature = _b64u(private.sign(canonical_manifest_bytes(manifest)))
    return manifest


def _bind(issuer: Ed25519PrivateKey) -> str:
    result = submit_request(
        SubmitRequest(
            pool=PoolSpec(id="pool-a"),
            plan={"kind": "session_bind"},
            body={},
            manifest=_signed(issuer),
        )
    )
    assert result.ok and result.run_id
    return result.run_id


def _ask(question: str):
    async def _run():
        return await contract_ask(AskRequest(question=question, session_id="sess-1"))

    return asyncio.run(_run())


def test_submit_bind_persists_query_run(verifier: ManifestVerifier, issuer: Ed25519PrivateKey) -> None:
    run_id = _bind(issuer)

    row = get_run(run_id)
    assert row is not None
    assert row["kind"] == "session_bind"
    assert row["status"] == "bound"
    assert row["session_id"] == "sess-1"
    assert row["pool_id"] == "pool-a"
    assert row["issuer_kid"] == "int-1"
    assert row["recorded_at"]


def test_run_survives_ring_loss(verifier: ManifestVerifier, issuer: Ed25519PrivateKey) -> None:
    """A restart empties the in-process ring; the durable row must remain."""
    run_id = _bind(issuer)
    with telemetry._LOCK:
        telemetry._RECENT.clear()
    telemetry._initialized_path = None

    assert telemetry.recent_runs(5) == []
    row = get_run(run_id)
    assert row is not None and row["status"] == "bound"


def test_ask_persists_query_run_keyed_by_audit_id(
    verifier: ManifestVerifier, issuer: Ed25519PrivateKey
) -> None:
    _bind(issuer)
    answer = _ask("How many SKUs do we have in inventory?")

    # The customer sees an answer with rows, not only a telemetry row (§8).
    assert answer.answer and answer.answer.strip()
    assert answer.rows, answer.answer
    assert answer.audit_id

    row = get_run(answer.audit_id)
    assert row is not None
    assert row["kind"] == "ask"
    assert row["session_id"] == "sess-1"
    assert row["pool_id"] == "pool-a"
    assert row["issuer_kid"] == "int-1"
    assert row["status"] in {"certified", "governed_metric", "query_skill", "session", "generated"}
    assert row["error"] is None


def test_abstained_ask_persists_the_reason(
    verifier: ManifestVerifier, issuer: Ed25519PrivateKey
) -> None:
    _bind(issuer)
    answer = _ask("What is the weather on Mars tomorrow?")

    assert not answer.rows
    row = get_run(answer.audit_id)
    assert row is not None
    assert row["kind"] == "ask"
    assert row["status"] == "abstain"
    assert row["error"], "an abstain must record why it abstained"


def test_unwritable_store_never_breaks_the_run(
    verifier: ManifestVerifier,
    issuer: Ed25519PrivateKey,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A directory where the DB file should be: sqlite cannot open it.
    blocked = tmp_path / "blocked.db"
    blocked.mkdir()
    monkeypatch.setattr(telemetry, "DB_PATH", blocked)

    result = submit_request(
        SubmitRequest(
            pool=PoolSpec(id="pool-a"),
            plan={"kind": "session_bind"},
            body={},
            manifest=_signed(issuer),
        )
    )
    assert result.ok and result.status == "bound"
    assert telemetry.recent_runs(1)[0]["run_id"] == result.run_id
