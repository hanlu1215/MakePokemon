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


def test_from_env_reads_cardcorpus_settings(monkeypatch):
    defaults = Settings()
    assert defaults.cardcorpus_enabled is True
    assert defaults.cardcorpus_hd_images is True
    assert defaults.cardcorpus_catalog == "zh-hans"

    monkeypatch.setenv("CARDCORPUS_ENABLED", "false")
    monkeypatch.setenv("CARDCORPUS_HD_IMAGES", "0")
    monkeypatch.setenv("CARDCORPUS_BASE_URL", "https://mirror.example.test/v1/")
    monkeypatch.setenv("CARDCORPUS_IMAGE_CDN", "https://img.example.test/s1/")
    monkeypatch.setenv("CARDCORPUS_CATALOG_TTL", "3600")
    monkeypatch.setenv("CARDCORPUS_MIN_INTERVAL", "0.1")
    monkeypatch.setenv("POKEINVEST_BASE_URL", "https://pi.example.test/")
    monkeypatch.setenv("POKEINVEST_IMAGE_BASE_URL", "https://img.example.test/p/")
    settings = Settings.from_env()
    assert settings.cardcorpus_enabled is False
    assert settings.cardcorpus_hd_images is False
    assert settings.cardcorpus_base_url == "https://mirror.example.test/v1"
    assert settings.cardcorpus_image_cdn == "https://img.example.test/s1"
    assert settings.cardcorpus_catalog_ttl == 3600.0
    assert settings.cardcorpus_min_interval == 0.1
    assert settings.pokeinvest_base_url == "https://pi.example.test"
    assert settings.pokeinvest_image_base_url == "https://img.example.test/p"
