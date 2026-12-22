"""Crew's side of the vault: a reference and nothing else, and "locked" when OpenVault is not there."""

from __future__ import annotations

import os
import stat

import pytest

from CortexOS.crew import vault_client as vc
from tests.crew_fake_vault import fake_vault

PLANTED = "plnt-w0rd-4x9Q-zzTOP7"
MAIL = {"user": "office@kedai.example", "password": PLANTED, "host": "imap.kedai.example", "port": 993}


@pytest.fixture()
def ov(monkeypatch, tmp_path):
    with fake_vault(monkeypatch, tmp_path) as made:
        yield made


def test_put_use_describe_remove(ov):
    ref = vc.put("mail", "Office mail", MAIL)
    assert ref.startswith("ov:")
    with vc.use(ref, "mail") as fields:
        assert fields["password"] == PLANTED and fields["port"] == 993
        assert PLANTED not in repr(fields) and PLANTED not in f"{fields}"
        kept = fields
    assert dict(kept) == {}, "the fields are dropped when the with ends"
    said = vc.describe(ref)
    assert said and said["ref"] == ref and said["last4"] == PLANTED[-4:] and PLANTED not in str(said)
    assert said["last_used"]["helper"] == "mail"
    assert vc.remove(ref) is True and vc.remove(ref) is False
    assert vc.describe(ref) is None
    with pytest.raises(vc.VaultProblem):
        with vc.use(ref, "mail"):
            pass


def test_only_who_was_allowed(ov):
    ref = vc.put("mail", "Office mail", MAIL)
    with pytest.raises(vc.VaultProblem) as no, vc.use(ref, "sales-helper"):
        pass
    assert no.value.why == "not_allowed" and PLANTED not in str(no.value)
    said = vc.allow(ref, "sales-helper", "2999-01-01")
    with vc.use(ref, "sales-helper") as fields:
        assert fields["password"] == PLANTED
    grant = next(g for g in said["helpers"] if g["helper"] == "sales-helper")
    vc.disallow(ref, grant["id"])
    with pytest.raises(vc.VaultProblem), vc.use(ref, "sales-helper"):
        pass
    assert [u["result"] for u in vc.uses(ref)] == ["refused", "used", "refused"]


@pytest.mark.parametrize("how, why", [("stop", "down"), ("sealed", "sealed"), ("joined", "not_joined")])
def test_locked_in_every_way(ov, how, why):
    ref = vc.put("mail", "Office mail", MAIL)
    if how == "stop":
        ov.stop()
    else:
        setattr(ov, how, how == "sealed")
    assert vc.state()["ready"] is False and vc.state()["why"] == why
    calls = (lambda: vc.put("mail", "x", MAIL), lambda: vc.describe(ref), lambda: vc.remove(ref),
             lambda: vc.use(ref, "mail").__enter__(), vc.items)
    for call in calls:
        with pytest.raises(vc.VaultLocked) as said:
            call()
        assert said.value.why == why and "locked" in str(said.value) and PLANTED not in str(said.value)


def test_no_second_store(ov, tmp_path):
    vc.put("mail", "Office mail", MAIL)
    ov.stop()
    with pytest.raises(vc.VaultLocked):
        vc.put("mail", "Second", MAIL)
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert PLANTED.encode() not in path.read_bytes(), path


def test_only_this_machine(ov, monkeypatch):
    monkeypatch.setenv("CREW_OPENVAULT_URL", "http://10.0.0.8:5000")
    with pytest.raises(vc.VaultLocked) as said:
        vc.put("mail", "Office mail", MAIL)
    assert said.value.why == "far"


def test_an_error_that_carries_the_secret_is_replaced(ov):
    ref = vc.put("mail", "Office mail", MAIL)
    with pytest.raises(vc.VaultProblem) as said, vc.use(ref, "mail") as fields:
        raise OSError(f"LOGIN failed for {fields['user']} {fields['password']}")
    assert PLANTED not in str(said.value) and said.value.__cause__ is None
    with pytest.raises(OSError, match="connection reset"), vc.use(ref, "mail"):
        raise OSError("connection reset")
    with pytest.raises(OSError, match="office@"), vc.use(ref, "mail"):  # a name is not a secret
        raise OSError("no mailbox office@kedai.example")


def test_joining(monkeypatch, tmp_path):
    with fake_vault(monkeypatch, tmp_path, joined=False) as ov:
        assert vc.state()["why"] == "not_joined"
        begun = vc.join_start()
        assert begun["code"] == "AB12" and begun["open"].startswith("http://127.0.0.1:")
        assert vc.join_check() == {"joined": False, "status": "pending"}
        ov.asked = {k: "ready" for k in ov.asked}
        assert vc.join_check()["joined"] is True
        assert vc.state()["ready"] is True
        if os.name == "posix":
            assert stat.S_IMODE((tmp_path / "openvault-join.json").stat().st_mode) == 0o600


def test_a_reference_is_checked_before_it_is_sent(ov):
    before = len(ov.calls)
    for bad in ("", "abc", "ov:", "ov:../keys", "ov:a/b?c=d", None):
        assert vc.describe(bad) is None  # type: ignore[arg-type]
        with pytest.raises(vc.VaultProblem), vc.use(bad, "mail"):  # type: ignore[arg-type]
            pass
    assert len(ov.calls) == before


def test_a_helper_cannot_borrow_what_a_part_was_allowed(ov):
    ref = vc.put("mail", "Office mail", MAIL)
    who = vc.helper_name("Inbox helper", "3f2a1b2c9d4e5f60")
    mark = vc.ASKING.set(who)
    try:
        with pytest.raises(vc.VaultProblem, match="Inbox helper may not use this") as no, vc.use(ref, "mail"):
            pass
        assert "3f2a" not in str(no.value)
        vc.allow(ref, who, None)
        with vc.use(ref, "mail") as fields:
            assert fields["password"] == PLANTED
    finally:
        vc.ASKING.reset(mark)
    assert [u["helper"] for u in vc.uses(ref)] == [who, who]


def test_named_keeps_references_only_and_the_persons_choice(ov, tmp_path):
    named = vc.Named(tmp_path)
    fields = {"shop": "kedai", "key": PLANTED}
    assert named.get("gather:1") is None and named.shut() == ""
    ov.sealed = True
    assert "locked" in named.shut()
    ov.sealed = False
    named.put_service("gather:1", "shopify", "Shopify", fields)
    assert named.get("gather:1") == PLANTED
    ref = vc.items()[0]["ref"]
    vc.allow(ref, "Netie", None)
    named.put_service("gather:1", "shopify", "Shopify", {**fields, "key": PLANTED + "2"})
    assert named.get("gather:1") == PLANTED + "2" and len(vc.items()) == 1
    assert {h["helper"] for h in vc.items()[0]["helpers"]} == {"connections", "Netie"}
    for path in tmp_path.rglob("*"):
        assert not path.is_file() or PLANTED.encode() not in path.read_bytes()
    named.delete("gather:1")
    assert vc.items() == [] and named.get("gather:1") is None
