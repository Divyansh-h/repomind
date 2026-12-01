from fastapi import Depends
from langchain_google_genai import ChatGoogleGenerativeAI

from app.core.config import Settings, get_settings
from app.core.exceptions import ConfigurationError, ExternalServiceError
from app.core.logging import get_logger

logger = get_logger(__name__)


class LLMService:
    """Reusable initialization service for Google Gemini chat models via LangChain."""

    def __init__(self, settings: Settings) -> None:
        self._api_key = settings.GEMINI_API_KEY
        self._model = settings.GEMINI_MODEL
        self._temperature = settings.GEMINI_TEMPERATURE
        self._max_output_tokens = settings.GEMINI_MAX_OUTPUT_TOKENS

    def get_chat_model(
        self,
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> ChatGoogleGenerativeAI:
        """Create and return a configured ChatGoogleGenerativeAI instance."""
        if self._api_key is None:
            raise ConfigurationError(
                "GEMINI_API_KEY is not configured",
                details={"missing_setting": "GEMINI_API_KEY"},
            )

        selected_model = model or self._model
        selected_temp = self._temperature if temperature is None else temperature
        selected_max_tokens = (
            self._max_output_tokens if max_output_tokens is None else max_output_tokens
        )

        try:
            client = ChatGoogleGenerativeAI(
                model=selected_model,
                google_api_key=self._api_key.get_secret_value(),
                temperature=selected_temp,
                max_output_tokens=selected_max_tokens,
            )
        except Exception as exc:
            logger.error(
                "Failed to initialize Gemini LLM",
                extra={"model": selected_model, "error_type": type(exc).__name__},
            )
            raise ExternalServiceError(
                "Failed to initialize Gemini LLM client",
                details={"model": selected_model, "error_type": type(exc).__name__},
            ) from exc

        logger.info(
            "Initialized Gemini LLM client",
            extra={"model": selected_model, "temperature": selected_temp},
        )
        return client


def get_llm_service(settings: Settings = Depends(get_settings)) -> LLMService:
    """FastAPI dependency returning a configured LLMService."""
    return LLMService(settings=settings)


def get_gemini_llm(service: LLMService = Depends(get_llm_service)) -> ChatGoogleGenerativeAI:
    """FastAPI dependency returning an initialized ChatGoogleGenerativeAI model."""
    return service.get_chat_model()
