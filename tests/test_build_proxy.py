import subprocess

import pytest

from agentic_os import builds

pytestmark = pytest.mark.real_proxy_check


def test_both_up_starts_nothing(monkeypatch):
    monkeypatch.setattr(builds, "_port_up", lambda p, timeout=1.0: True)
    monkeypatch.setattr(builds.subprocess, "run", lambda *a, **k: pytest.fail("started"))
    builds.ensure_proxies()


def test_down_runs_script_then_ok(monkeypatch):
    up = {5588: False, 8787: True}
    monkeypatch.setattr(builds, "_port_up", lambda p, timeout=1.0: up[p])
    ran = []

    def fake(argv, **k):
        ran.append(argv)
        up[5588] = True
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(builds.subprocess, "run", fake)
    builds.ensure_proxies()
    assert ran and ran[0][0] == "/bin/bash" and ran[0][1].endswith("start-proxy.sh")


def test_still_down_names_port(monkeypatch):
    up = {5588: True, 8787: False}
    monkeypatch.setattr(builds, "_port_up", lambda p, timeout=1.0: up[p])
    monkeypatch.setattr(builds.subprocess, "run",
                        lambda argv, **k: subprocess.CompletedProcess(argv, 0, "", ""))
    with pytest.raises(builds.ProxyDown) as e:
        builds.ensure_proxies(wait_s=0)
    assert ":8787 (headroom proxy)" in str(e.value) and "5588" not in str(e.value)


def test_script_missing(monkeypatch):
    monkeypatch.setattr(builds, "_port_up", lambda p, timeout=1.0: False)

    def boom(*a, **k):
        raise FileNotFoundError("x")
    monkeypatch.setattr(builds.subprocess, "run", boom)
    with pytest.raises(builds.ProxyDown) as e:
        builds.ensure_proxies()
    assert "not found" in str(e.value)


def test_proxy_cause_on_econnrefused(monkeypatch):
    monkeypatch.setattr(builds, "_port_up", lambda p, timeout=1.0: p != 5588)
    assert builds._proxy_cause("API Error: ECONNREFUSED").startswith("proxy down: :5588")
    monkeypatch.setattr(builds, "_port_up", lambda p, timeout=1.0: True)
    assert builds._proxy_cause("ECONNREFUSED") == ""
