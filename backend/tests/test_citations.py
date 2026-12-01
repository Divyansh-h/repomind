import asyncio
from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.core.config import Settings
from app.rag.citations import validate_and_extract_citations
from app.rag.llm import LLMService
from app.rag.qa_chain import CodebaseQAChain
from app.rag.retriever import RetrievalResult, RetrievedCodeMatch


class _StaticRetriever:
    def __init__(self, matches: list[RetrievedCodeMatch]) -> None:
        self.matches = matches

    async def retrieve(self, **kwargs: Any) -> RetrievalResult:
        return RetrievalResult(
            query=kwargs["question"],
            owner=kwargs["owner"],
            repository=kwargs["repository"],
            mode=kwargs.get("mode", "hybrid"),
            top_k=kwargs.get("top_k") or 5,
            total_results=len(self.matches),
            results=self.matches,
        )


def test_citation_validator_supports_multiple_files_and_line_numbers() -> None:
    matches = [
        RetrievedCodeMatch(
            chunk_id="c1",
            content="def verify_token(): pass",
            file_path="app/auth/jwt.py",
            language="python",
            start_line=10,
            end_line=20,
            symbol_name="verify_token",
            symbol_type="function",
        ),
        RetrievedCodeMatch(
            chunk_id="c2",
            content="class AuthRouter: pass",
            file_path="app/api/auth.py",
            language="python",
            start_line=1,
            end_line=8,
            symbol_name="AuthRouter",
            symbol_type="class",
        ),
    ]
    answer = "Token validation is handled by `verify_token` in `app/auth/jwt.py` and `AuthRouter` in `app/api/auth.py`."

    res = validate_and_extract_citations(answer_text=answer, retrieved_matches=matches)

    assert res.citation_valid is True
    assert res.unverified_references == []
    assert res.supporting_chunk_ids == ["c1", "c2"]
    assert len(res.citations) == 2
    assert all(c.cited_in_answer for c in res.citations)
    assert res.citations[0].start_line == 10
    assert res.citations[0].end_line == 20


def test_citation_validator_flags_hallucinated_file_paths() -> None:
    matches = [
        RetrievedCodeMatch(
            chunk_id="c1",
            content="def health(): return 'ok'",
            file_path="app/main.py",
            language="python",
            start_line=1,
            end_line=2,
            symbol_name="health",
        )
    ]
    answer = "Health check is in `app/main.py` and config is in `app/fake_config.py`."

    res = validate_and_extract_citations(answer_text=answer, retrieved_matches=matches)

    assert res.citation_valid is False
    assert res.unverified_references == ["app/fake_config.py"]
    assert res.supporting_chunk_ids == ["c1"]


def test_qa_chain_appends_sources_when_llm_omits_paths_and_detects_insufficient_evidence() -> None:
    matches = [
        RetrievedCodeMatch(
            chunk_id="c1",
            content="def parse_url(): pass",
            file_path="app/validator.py",
            language="python",
            start_line=5,
            end_line=15,
            symbol_name="parse_url",
        )
    ]
    settings = Settings(_env_file=None)

    # Case 1: LLM gives valid answer without explicitly naming the file path
    chain_omit = CodebaseQAChain(
        retriever=_StaticRetriever(matches),  # type: ignore[arg-type]
        llm_service=LLMService(settings),
        llm=RunnableLambda(lambda _: AIMessage(content="The URL is parsed and normalized.")),
    )
    res1 = asyncio.run(chain_omit.ask(owner="acme", repository="repo", question="How are URLs parsed?"))
    assert "`app/validator.py`" in res1.answer
    assert res1.citation_valid is True
    assert res1.supporting_chunk_ids == ["c1"]

    # Case 2: LLM explicitly says context is insufficient
    chain_insuff = CodebaseQAChain(
        retriever=_StaticRetriever(matches),  # type: ignore[arg-type]
        llm_service=LLMService(settings),
        llm=RunnableLambda(
            lambda _: AIMessage(content="The retrieved context does not contain enough information about billing.")
        ),
    )
    res2 = asyncio.run(chain_insuff.ask(owner="acme", repository="repo", question="How does billing work?"))
    assert res2.insufficient_context is True
    assert res2.citations == []
    assert res2.citation_valid is True
