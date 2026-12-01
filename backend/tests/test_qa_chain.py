import asyncio
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.core.config import Settings
from app.core.exceptions import BadRequestError, ExternalServiceError, RateLimitError
from app.rag.llm import LLMService
from app.rag.prompts import CODE_QA_SYSTEM_PROMPT
from app.rag.qa_chain import CodebaseQAChain
from app.rag.retriever import RetrievalResult, RetrievedCodeMatch


class _MockRetriever:
    def __init__(self, matches: list[RetrievedCodeMatch] | None = None) -> None:
        self.matches = matches or []
        self.calls: list[dict[str, Any]] = []

    async def retrieve(self, **kwargs: Any) -> RetrievalResult:
        self.calls.append(kwargs)
        return RetrievalResult(
            query=kwargs["question"],
            owner=kwargs["owner"],
            repository=kwargs["repository"],
            mode=kwargs.get("mode", "hybrid"),
            top_k=kwargs.get("top_k") or 5,
            total_results=len(self.matches),
            results=self.matches,
        )


def test_prompt_enforces_grounding_and_citations() -> None:
    lower = CODE_QA_SYSTEM_PROMPT.lower()
    assert "only using the retrieved source code" in lower
    assert "never invent" in lower
    assert "insufficient" in lower
    assert "file paths" in lower


def test_qa_chain_explains_authentication_using_retrieved_context() -> None:
    captured_prompt_messages: list[str] = []

    def fake_llm(prompt_value: Any) -> AIMessage:
        rendered = prompt_value.to_string()
        captured_prompt_messages.append(rendered)
        return AIMessage(
            content=(
                "Authentication uses `verify_jwt_token` in `app/auth/jwt.py` (lines 10-20) "
                "and `AuthMiddleware` in `app/auth/middleware.py`."
            )
        )

    matches = [
        RetrievedCodeMatch(
            chunk_id="c1",
            content="def verify_jwt_token(token: str) -> dict:\n    return decode(token)",
            file_path="app/auth/jwt.py",
            language="python",
            start_line=10,
            end_line=20,
            symbol_name="verify_jwt_token",
            symbol_type="function",
            score=0.91,
            hybrid_score=0.95,
        ),
        RetrievedCodeMatch(
            chunk_id="c2",
            content="class AuthMiddleware:\n    async def dispatch(self, req): ...",
            file_path="app/auth/middleware.py",
            language="python",
            start_line=1,
            end_line=12,
            symbol_name="AuthMiddleware",
            symbol_type="class",
            score=0.84,
            hybrid_score=0.87,
        ),
    ]

    settings = Settings(_env_file=None, GEMINI_MODEL="gemini-2.5-flash")
    retriever = _MockRetriever(matches=matches)
    chain = CodebaseQAChain(
        retriever=retriever,  # type: ignore[arg-type]
        llm_service=LLMService(settings),
        model_name=settings.GEMINI_MODEL,
        llm=RunnableLambda(fake_llm),
    )

    response = asyncio.run(
        chain.ask(
            owner="acme",
            repository="api",
            question="Explain how authentication works in this project.",
            default_branch="main",
            languages=["Python"],
        )
    )

    assert len(captured_prompt_messages) == 1
    prompt_text = captured_prompt_messages[0]
    assert "acme/api" in prompt_text
    assert "app/auth/jwt.py" in prompt_text
    assert "verify_jwt_token" in prompt_text
    assert "AuthMiddleware" in prompt_text

    assert response.insufficient_context is False
    assert "verify_jwt_token" in response.answer
    assert response.referenced_files == ["app/auth/jwt.py", "app/auth/middleware.py"]
    assert response.referenced_symbols == ["verify_jwt_token", "AuthMiddleware"]
    assert len(response.sources) == 2
    assert response.model == "gemini-2.5-flash"


def test_qa_chain_short_circuits_when_retrieval_is_empty() -> None:
    llm_called = False

    def fake_llm(_: Any) -> AIMessage:
        nonlocal llm_called
        llm_called = True
        return AIMessage(content="Should not run")

    settings = Settings(_env_file=None)
    chain = CodebaseQAChain(
        retriever=_MockRetriever(matches=[]),  # type: ignore[arg-type]
        llm_service=LLMService(settings),
        llm=RunnableLambda(fake_llm),
    )

    response = asyncio.run(
        chain.ask(
            owner="acme",
            repository="api",
            question="How does billing work?",
        )
    )

    assert llm_called is False
    assert response.insufficient_context is True
    assert response.sources == []
    assert "could not find enough relevant code" in response.answer.lower()


def test_qa_chain_handles_llm_failures_and_validates_question() -> None:
    match = RetrievedCodeMatch(
        chunk_id="c1",
        content="x = 1",
        file_path="app/main.py",
        language="python",
    )

    def rate_limit_llm(_: Any) -> AIMessage:
        raise RuntimeError("429 ResourceExhausted: quota exceeded")

    def failing_llm(_: Any) -> AIMessage:
        raise RuntimeError("connection reset with secret_token_123")

    settings = Settings(_env_file=None)

    rate_chain = CodebaseQAChain(
        retriever=_MockRetriever(matches=[match]),  # type: ignore[arg-type]
        llm_service=LLMService(settings),
        llm=RunnableLambda(rate_limit_llm),
    )
    with pytest.raises(RateLimitError):
        asyncio.run(rate_chain.ask(owner="acme", repository="api", question="Explain main"))

    err_chain = CodebaseQAChain(
        retriever=_MockRetriever(matches=[match]),  # type: ignore[arg-type]
        llm_service=LLMService(settings),
        llm=RunnableLambda(failing_llm),
    )
    with pytest.raises(ExternalServiceError) as exc_info:
        asyncio.run(err_chain.ask(owner="acme", repository="api", question="Explain main"))
    assert "secret_token_123" not in exc_info.value.message
    assert "secret_token_123" not in str(exc_info.value.details)

    with pytest.raises(BadRequestError):
        asyncio.run(err_chain.ask(owner="acme", repository="api", question="   "))
