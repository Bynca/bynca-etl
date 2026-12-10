from etl.config import Settings


def test_secret_comes_from_the_environment_and_is_never_printed(monkeypatch):
    # #13 AC2
    monkeypatch.setenv("CRAWL4AI_API_KEY", "valore-segreto")
    settings = Settings()
    assert settings.crawl4ai_api_key.get_secret_value() == "valore-segreto"
    assert "valore-segreto" not in f"{settings!r} {settings} {settings.model_dump_json()}"
