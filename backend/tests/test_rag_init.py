import logging

import pytest
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

from app.core.config import Settings
from app.core.exceptions import ConfigurationError, ExternalServiceError
from app.rag.embeddings import EmbeddingService
from app.rag.llm import LLMService


def test_llm_service_initializes_gemini_chat_model(caplog) -> None:
    secret_key = "AIza_test_gemini_key_123"
    settings = Settings(
        _env_file=None,
        GEMINI_API_KEY=secret_key,
        GEMINI_MODEL="gemini-2.5-flash",
        GEMINI_TEMPERATURE=0.1,
        GEMINI_MAX_OUTPUT_TOKENS=1024,
    )

    with caplog.at_level(logging.DEBUG):
        llm = LLMService(settings).get_chat_model()

    assert isinstance(llm, ChatGoogleGenerativeAI)
    assert llm.model == "gemini-2.5-flash"
    assert llm.temperature == 0.1
    assert llm.max_output_tokens == 1024
    for record in caplog.records:
        assert secret_key not in record.getMessage()
        assert secret_key not in str(record.__dict__)


def test_embedding_service_initializes_gemini_embeddings(caplog) -> None:
    secret_key = "AIza_test_gemini_key_456"
    settings = Settings(
        _env_file=None,
        GEMINI_API_KEY=secret_key,
        GEMINI_EMBEDDING_MODEL="models/text-embedding-004",
    )

    with caplog.at_level(logging.DEBUG):
        embeddings = EmbeddingService(settings).get_embeddings_model()

    assert isinstance(embeddings, GoogleGenerativeAIEmbeddings)
    assert embeddings.model == "models/text-embedding-004"
    for record in caplog.records:
        assert secret_key not in record.getMessage()
        assert secret_key not in str(record.__dict__)


def test_llm_and_embedding_services_raise_configuration_error_when_key_missing() -> None:
    settings = Settings(_env_file=None, GEMINI_API_KEY=None)

    with pytest.raises(ConfigurationError) as llm_exc:
        LLMService(settings).get_chat_model()
    assert llm_exc.value.details == {"missing_setting": "GEMINI_API_KEY"}

    with pytest.raises(ConfigurationError) as emb_exc:
        EmbeddingService(settings).get_embeddings_model()
    assert emb_exc.value.details == {"missing_setting": "GEMINI_API_KEY"}


def test_llm_and_embedding_services_wrap_init_failures_without_leaking_key(monkeypatch) -> None:
    secret_key = "AIza_secret_should_not_leak"
    settings = Settings(_env_file=None, GEMINI_API_KEY=secret_key)

    def broken_init(*args, **kwargs):
        raise RuntimeError(f"boom with {secret_key}")

    monkeypatch.setattr("app.rag.llm.ChatGoogleGenerativeAI", broken_init)
    monkeypatch.setattr("app.rag.embeddings.GoogleGenerativeAIEmbeddings", broken_init)

    with pytest.raises(ExternalServiceError) as llm_exc:
        LLMService(settings).get_chat_model()
    assert secret_key not in llm_exc.value.message
    assert secret_key not in str(llm_exc.value.details)

    with pytest.raises(ExternalServiceError) as emb_exc:
        EmbeddingService(settings).get_embeddings_model()
    assert secret_key not in emb_exc.value.message
    assert secret_key not in str(emb_exc.value.details)
