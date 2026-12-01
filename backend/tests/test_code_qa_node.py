import asyncio
import hashlib
from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.agents import (
    LLMQueryClassification,
    QueryClassifier,
    build_repomind_graph,
    run_repomind_workflow,
)
from app.core.config import Settings
from app.rag.chunker import CodeChunker
from app.rag.embeddings import EmbeddingService
from app.rag.hybrid_search import tokenize_code_text
from app.rag.llm import LLMService
from app.rag.qa_chain import CodebaseQAChain
from app.rag.retriever import CodeRetriever
from app.rag.vector_store import VectorStoreService
from app.schemas.repository import LoadedDocument


class _DeterministicEmbeddings:
    def __init__(self, dim: int = 16) -> None:
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in tokenize_code_text(text):
            idx = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % self.dim
            vec[idx] += 1.0
        norm = sum(v * v for v in vec) ** 0.5
        return [v / norm for v in vec] if norm > 0 else [1.0] + [0.0] * (self.dim - 1)

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return self._embed(text)


class _MockClassifierLLM:
    def with_structured_output(self, _: Any):
        async def _invoke(_: Any) -> LLMQueryClassification:
            return LLMQueryClassification(
                category="CODE_QA",
                confidence=0.95,
                reasoning="Asks how user authentication works",
            )

        return RunnableLambda(_invoke)


def _setup_indexed_auth_repo(tmp_path) -> tuple[Settings, EmbeddingService, VectorStoreService]:
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"),
        RETRIEVAL_TOP_K=4,
    )
    chunker = CodeChunker.from_settings(settings)
    emb_service = EmbeddingService(settings, embeddings_model=_DeterministicEmbeddings())
    vector_store = VectorStoreService(settings)

    docs = [
        LoadedDocument(
            owner="acme",
            repository="auth-service",
            branch="main",
            path="app/api/auth_routes.py",
            directory="app/api",
            name="auth_routes.py",
            extension=".py",
            language="Python",
            size=160,
            content=(
                "from app.auth.jwt_handler import create_access_token\n\n"
                "def login_endpoint(username: str) -> str:\n"
                '    """Authenticate user and issue JWT token."""\n'
                "    return create_access_token(username)\n"
            ),
        ),
        LoadedDocument(
            owner="acme",
            repository="auth-service",
            branch="main",
            path="app/auth/jwt_handler.py",
            directory="app/auth",
            name="jwt_handler.py",
            extension=".py",
            language="Python",
            size=180,
            content=(
                "def create_access_token(subject: str) -> str:\n"
                '    """Create signed JWT token for user."""\n'
                "    return f'jwt:{subject}'\n\n"
                "def verify_jwt_token(token: str) -> bool:\n"
                '    """Validate incoming JWT bearer token."""\n'
                "    return token.startswith('jwt:')\n"
            ),
        ),
        LoadedDocument(
            owner="acme",
            repository="auth-service",
            branch="main",
            path="app/auth/middleware.py",
            directory="app/auth",
            name="middleware.py",
            extension=".py",
            language="Python",
            size=150,
            content=(
                "from app.auth.jwt_handler import verify_jwt_token\n\n"
                "class AuthMiddleware:\n"
                '    """Verify bearer tokens on incoming requests."""\n'
                "    def check_request(self, token: str) -> bool:\n"
                "        return verify_jwt_token(token)\n"
            ),
        ),
    ]
    chunk_res = chunker.chunk_documents(docs)
    emb_res = asyncio.run(emb_service.embed_documents(chunk_res.chunks))
    vector_store.upsert_chunks(
        owner="acme",
        repository="auth-service",
        chunks=emb_res.items,
    )
    return settings, emb_service, vector_store


def test_code_qa_node_end_to_end_authentication_flow(tmp_path) -> None:
    settings, emb_service, vector_store = _setup_indexed_auth_repo(tmp_path)
    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=vector_store,
        default_top_k=settings.RETRIEVAL_TOP_K,
    )

    def fake_qa_llm(prompt_value: Any) -> AIMessage:
        rendered = prompt_value.to_string()
        assert "app/api/auth_routes.py" in rendered
        assert "app/auth/jwt_handler.py" in rendered
        return AIMessage(
            content=(
                "User authentication flows from `login_endpoint` in `app/api/auth_routes.py`, "
                "which calls `create_access_token` in `app/auth/jwt_handler.py`. Incoming requests "
                "are validated by `AuthMiddleware` in `app/auth/middleware.py` via `verify_jwt_token`."
            )
        )

    qa_chain = CodebaseQAChain(
        retriever=retriever,
        llm_service=LLMService(settings),
        model_name="gemini-2.5-flash",
        llm=RunnableLambda(fake_qa_llm),
    )
    classifier = QueryClassifier(llm=_MockClassifierLLM(), use_llm=True)
    graph = build_repomind_graph(classifier=classifier, qa_chain=qa_chain)

    final_state = asyncio.run(
        run_repomind_workflow(
            question="Explain how user authentication works in this project.",
            owner="acme",
            repository="auth-service",
            branch="main",
            graph=graph,
        )
    )

    assert final_state["error"] is None
    assert final_state["query_category"] == "CODE_QA"
    assert final_state["analysis_results"]["handled_by"] == "code_qa_node"
    assert final_state["analysis_results"]["status"] == "completed"
    assert final_state["analysis_results"]["citation_valid"] is True
    assert final_state["analysis_results"]["insufficient_context"] is False
    assert "app/auth/jwt_handler.py" in final_state["analysis_results"]["referenced_files"]
    assert len(final_state["retrieved_code"]) >= 2
    assert len(final_state["citations"]) >= 2
    assert "login_endpoint" in (final_state["final_response"] or "")


def test_code_qa_node_handles_unindexed_repository_error_gracefully(tmp_path) -> None:
    settings = Settings(_env_file=None, CHROMA_PERSIST_DIRECTORY=str(tmp_path / "empty_chroma"))
    emb_service = EmbeddingService(settings, embeddings_model=_DeterministicEmbeddings())
    vector_store = VectorStoreService(settings)
    retriever = CodeRetriever(embedding_service=emb_service, vector_store=vector_store)
    qa_chain = CodebaseQAChain(
        retriever=retriever,
        llm_service=LLMService(settings),
        llm=RunnableLambda(lambda _: AIMessage(content="unused")),
    )
    classifier = QueryClassifier(llm=_MockClassifierLLM(), use_llm=True)
    graph = build_repomind_graph(classifier=classifier, qa_chain=qa_chain)

    final_state = asyncio.run(
        run_repomind_workflow(
            question="Explain how user authentication works in this project.",
            owner="acme",
            repository="not-indexed",
            graph=graph,
        )
    )

    assert final_state["error"] is not None
    assert final_state["error"]["code"] == "NOT_FOUND"
    assert final_state["final_response"] is None
