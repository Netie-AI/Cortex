"""Off this machine, Crew signs people in or does not start."""

from __future__ import annotations

import os

import pytest

from CortexOS.crew import signin


def test_loopback_leaves_sign_in_as_it_was(monkeypatch):
    monkeypatch.delenv(signin.FLAG, raising=False)
    for host in ("127.0.0.1", "localhost", "::1"):
        signin.guard_host(host)
    assert signin.FLAG not in os.environ


def test_beyond_this_machine_sign_in_turns_on(monkeypatch):
    monkeypatch.setenv(signin.FLAG, "")
    signin.guard_host("0.0.0.0")
    assert signin.enabled()


def test_beyond_this_machine_with_sign_in_off_does_not_start(monkeypatch):
    monkeypatch.setenv(signin.FLAG, "0")
    with pytest.raises(SystemExit, match="will not listen"):
        signin.guard_host("192.168.1.5")
