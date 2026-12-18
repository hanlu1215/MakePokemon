from app.config import Settings


def test_defaults_stay_loopback_only():
    settings = Settings()
    assert settings.host == "127.0.0.1"
    assert settings.allowed_hosts == ["127.0.0.1", "localhost", "testserver"]


def test_from_env_reads_lan_host_and_allowed_hosts(monkeypatch):
    monkeypatch.setenv("POKEPRINT_HOST", "0.0.0.0")
    monkeypatch.setenv("POKEPRINT_ALLOWED_HOSTS", " 192.168.1.50 , nas.local ,, ")
    settings = Settings.from_env()
    assert settings.host == "0.0.0.0"
    assert settings.allowed_hosts == ["192.168.1.50", "nas.local"]

    monkeypatch.setenv("POKEPRINT_ALLOWED_HOSTS", "*")
    assert Settings.from_env().allowed_hosts == ["*"]

    monkeypatch.delenv("POKEPRINT_ALLOWED_HOSTS")
    assert Settings.from_env().allowed_hosts == ["127.0.0.1", "localhost", "testserver"]


def test_empty_allowed_hosts_falls_back_to_loopback(monkeypatch):
    assert Settings(allowed_hosts=[]).allowed_hosts == ["127.0.0.1", "localhost", "testserver"]
    monkeypatch.setenv("POKEPRINT_ALLOWED_HOSTS", " , ")
    assert Settings.from_env().allowed_hosts == ["127.0.0.1", "localhost", "testserver"]
