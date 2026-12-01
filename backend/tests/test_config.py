import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_default_settings_load_cleanly() -> None:
    settings = Settings(_env_file=None)
    assert settings.APP_NAME == "RepoMind"
    assert settings.GITHUB_API_BASE_URL == "https://api.github.com"
    assert settings.GEMINI_API_BASE_URL == "https://generativelanguage.googleapis.com"
    assert settings.CHROMA_COLLECTION_NAME == "repomind"
    assert settings.HTTP_CONNECT_TIMEOUT == 5.0
    assert settings.HTTP_MAX_RETRIES == 3


def test_secrets_are_masked_and_empty_strings_become_none() -> None:
    settings = Settings(
        _env_file=None,
        GITHUB_TOKEN="ghp_super_secret_token_123",
        GEMINI_API_KEY="AIza_super_secret_key_456",
    )
    assert settings.GITHUB_TOKEN is not None
    assert settings.GEMINI_API_KEY is not None
    assert "ghp_super_secret_token_123" not in str(settings.GITHUB_TOKEN)
    assert "AIza_super_secret_key_456" not in repr(settings)
    assert settings.GITHUB_TOKEN.get_secret_value() == "ghp_super_secret_token_123"

    empty_settings = Settings(_env_file=None, GITHUB_TOKEN="   ", GEMINI_API_KEY="")
    assert empty_settings.GITHUB_TOKEN is None
    assert empty_settings.GEMINI_API_KEY is None


def test_invalid_port_raises_validation_error() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, PORT=0)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, PORT=70000)


def test_invalid_log_level_and_env_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, LOG_LEVEL="VERBOSE")

    with pytest.raises(ValidationError):
        Settings(_env_file=None, APP_ENV="local")


def test_log_level_is_normalized_to_uppercase() -> None:
    settings = Settings(_env_file=None, LOG_LEVEL="debug")
    assert settings.LOG_LEVEL == "DEBUG"


def test_invalid_http_timeouts_and_retries_raise_validation_error() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, HTTP_CONNECT_TIMEOUT=0)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, HTTP_READ_TIMEOUT=-1.0)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, HTTP_MAX_RETRIES=-1)
