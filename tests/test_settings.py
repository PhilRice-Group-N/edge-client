import pytest
from pydantic import SecretStr, ValidationError

from edge.settings import Settings


def test_defaults(monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith("GV_EDGE_"):
            monkeypatch.delenv(key)
    settings = Settings(_env_file=None)
    assert (settings.host, settings.port, settings.lan_enabled) == ("127.0.0.1", 8000, False)
    assert settings.allowed_hosts == ["127.0.0.1", "localhost", "[::1]"]


def test_overrides(monkeypatch):
    monkeypatch.setenv("GV_EDGE_PORT", "8010")
    monkeypatch.setenv("GV_EDGE_ALLOWED_HOSTS", '["localhost"]')
    settings = Settings(_env_file=None)
    assert settings.port == 8010
    assert settings.allowed_hosts == ["localhost"]


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "::1", "localhost"])
def test_loopback_accepted(host):
    assert Settings(host=host, _env_file=None).host == host


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "::"])
def test_non_loopback_rejected(host):
    with pytest.raises(ValidationError):
        Settings(host=host, _env_file=None)


@pytest.mark.parametrize("port", [0, 65536])
def test_port_bounds(port):
    with pytest.raises(ValidationError):
        Settings(port=port, _env_file=None)


def test_lan_refused():
    with pytest.raises(ValidationError):
        Settings(lan_enabled=True, _env_file=None)


def test_no_secret_setting():
    assert all(field.annotation is not SecretStr for field in Settings.model_fields.values())
