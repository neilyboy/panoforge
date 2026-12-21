import pytest

from app.lumina import normalize_base_url


def test_loopback_lumina_host_is_allowed():
    assert normalize_base_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000"


def test_public_lumina_ip_is_rejected():
    with pytest.raises(ValueError, match="loopback/private LAN"):
        normalize_base_url("http://8.8.8.8:8000")


def test_allowlisted_lumina_host_is_allowed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PANOFORGE_LUMINA_HOSTS", "lumina.example.com")
    assert normalize_base_url("https://lumina.example.com") == "https://lumina.example.com"
