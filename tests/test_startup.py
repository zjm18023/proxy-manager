import runpy
from pathlib import Path

import pytest
import uvicorn


@pytest.mark.parametrize("trusted_ips", [None, "127.0.0.1,172.18.0.1"])
def test_startup_uses_configured_trusted_proxy_addresses(tmp_path, monkeypatch, trusted_ips):
    monkeypatch.setenv("PROXY_MANAGER_DATA", str(tmp_path))
    if trusted_ips is None:
        monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    else:
        monkeypatch.setenv("FORWARDED_ALLOW_IPS", trusted_ips)
    options = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: options.update(kwargs))

    runpy.run_path(str(Path(__file__).resolve().parents[1] / "run.py"), run_name="__main__")

    assert options["proxy_headers"] is True
    assert options["forwarded_allow_ips"] == (trusted_ips or "127.0.0.1")
