import asyncio
import hashlib
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.agents import (
    ArchitectureAnalyzer,
    ArchitectureComponent,
    BugAnalyzer,
    BugFinding,
    DependencyAnalyzer,
    DocParameter,
    DocumentationGenerator,
    LLMArchitectureReport,
    LLMBugAnalysisReport,
    LLMDocumentationOutput,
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


class _RoutedClassifierLLM:
    def with_structured_output(self, _: Any):
        async def _invoke(prompt_value: Any) -> LLMQueryClassification:
            q = prompt_value.to_string().split("User question:")[-1].lower()
            if "authentication" in q:
                return LLMQueryClassification(
                    category="CODE_QA", confidence=0.95, reasoning="Auth code question"
                )
            if "architecture" in q:
                return LLMQueryClassification(
                    category="ARCHITECTURE", confidence=0.94, reasoning="Architecture question"
                )
            if "bugs" in q:
                return LLMQueryClassification(
                    category="BUG_ANALYSIS", confidence=0.93, reasoning="Bug analysis request"
                )
            if "dependencies" in q:
                return LLMQueryClassification(
                    category="DEPENDENCY_ANALYSIS", confidence=0.92, reasoning="Dependencies request"
                )
            if "documentation" in q:
                return LLMQueryClassification(
                    category="DOCUMENTATION", confidence=0.95, reasoning="Docs request"
                )
            return LLMQueryClassification(
                category="GENERAL", confidence=0.88, reasoning="Repository overview question"
            )

        return RunnableLambda(_invoke)


class _StructuredModelStub:
    def __init__(self, output: Any) -> None:
        self._output = output

    def with_structured_output(self, _: Any):
        async def _invoke(_: Any) -> Any:
            return self._output

        return RunnableLambda(_invoke)


def _build_complete_agent_for_sample_repo(tmp_path):
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"),
        RETRIEVAL_TOP_K=4,
        MAX_REFERENCE_REVISIONS=2,
    )
    chunker = CodeChunker.from_settings(settings)
    emb_service = EmbeddingService(settings, embeddings_model=_DeterministicEmbeddings())
    vector_store = VectorStoreService(settings)
    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=vector_store,
        default_top_k=settings.RETRIEVAL_TOP_K,
    )
    llm_service = LLMService(settings)

    docs = [
        LoadedDocument(
            owner="acme",
            repository="repomind-demo",
            branch="main",
            path="README.md",
            directory="",
            name="README.md",
            extension=".md",
            language="Markdown",
            size=120,
            content="# RepoMind Demo\nA FastAPI service for JWT authentication and user profiles.\n",
        ),
        LoadedDocument(
            owner="acme",
            repository="repomind-demo",
            branch="main",
            path="app/main.py",
            directory="app",
            name="main.py",
            extension=".py",
            language="Python",
            size=90,
            content="from fastapi import FastAPI\napp = FastAPI(title='RepoMind Demo')\n",
        ),
        LoadedDocument(
            owner="acme",
            repository="repomind-demo",
            branch="main",
            path="app/auth/jwt.py",
            directory="app/auth",
            name="jwt.py",
            extension=".py",
            language="Python",
            size=150,
            content=(
                "def verify_jwt_token(token: str) -> bool:\n"
                '    """Verify JWT bearer token."""\n'
                "    return token.startswith('Bearer ')\n"
            ),
        ),
        LoadedDocument(
            owner="acme",
            repository="repomind-demo",
            branch="main",
            path="requirements.txt",
            directory="",
            name="requirements.txt",
            extension=".txt",
            language="Text",
            size=40,
            content="fastapi>=0.115.0\npydantic>=2.9.0\n",
        ),
    ]
    chunk_res = chunker.chunk_documents(docs)
    emb_res = asyncio.run(emb_service.embed_documents(chunk_res.chunks))
    vector_store.upsert_chunks(
        owner="acme", repository="repomind-demo", chunks=emb_res.items
    )

    def qa_llm(prompt_value: Any) -> AIMessage:
        if "what does this repository do" in prompt_value.to_string().lower():
            return AIMessage(
                content=(
                    "Based on `README.md` and `app/main.py`, this repository is a FastAPI service "
                    "for JWT authentication and user profiles."
                )
            )
        return AIMessage(
            content=(
                "Authentication is handled by `verify_jwt_token` in `app/auth/jwt.py`."
            )
        )

    qa_chain = CodebaseQAChain(
        retriever=retriever,
        llm_service=llm_service,
        model_name="gemini-2.5-flash",
        llm=RunnableLambda(qa_llm),
    )
    arch_analyzer = ArchitectureAnalyzer(
        vector_store=vector_store,
        retriever=retriever,
        llm_service=llm_service,
        llm=_StructuredModelStub(
            LLMArchitectureReport(
                architecture_overview="FastAPI backend with modular auth and configuration.",
                major_components=[
                    ArchitectureComponent(
                        name="Auth Module",
                        layer="backend",
                        responsibility="Validates JWT tokens",
                        file_paths=["app/auth/jwt.py"],
                    )
                ],
                important_file_references=["app/main.py", "app/auth/jwt.py"],
                execution_flow="Requests enter app/main.py and are verified in app/auth/jwt.py.",
                architectural_observations=["Clean separation of entry point and auth logic."],
            )
        ),
    )
    bug_analyzer = BugAnalyzer(
        retriever=retriever,
        llm_service=llm_service,
        llm=_StructuredModelStub(
            LLMBugAnalysisReport(
                summary="Found one potential token validation weakness.",
                findings=[
                    BugFinding(
                        title="Naive prefix check in verify_jwt_token",
                        description="Checking only startswith('Bearer ') does not verify cryptographic signature.",
                        severity="high",
                        category="security",
                        confidence="confirmed",
                        affected_file="app/auth/jwt.py",
                        start_line=1,
                        end_line=3,
                        evidence="return token.startswith('Bearer ')",
                        suggested_fix="Decode and verify the JWT signature with PyJWT.",
                    )
                ],
            )
        ),
    )
    dep_analyzer = DependencyAnalyzer(vector_store=vector_store)
    doc_generator = DocumentationGenerator(
        retriever=retriever,
        llm_service=llm_service,
        llm=_StructuredModelStub(
            LLMDocumentationOutput(
                target_name="verify_jwt_token",
                overview="Validates a JWT bearer token string.",
                parameters=[
                    DocParameter(name="token", type_hint="str", description="Bearer token string.")
                ],
                return_value="`bool` indicating whether the token is valid.",
                internal_logic="Checks whether `token` starts with `'Bearer '`.",
                exceptions_and_side_effects=[],
                usage_example="```python\nverify_jwt_token('Bearer abc')\n```",
            )
        ),
    )

    classifier = QueryClassifier(llm=_RoutedClassifierLLM(), use_llm=True)
    return build_repomind_graph(
        classifier=classifier,
        qa_chain=qa_chain,
        architecture_analyzer=arch_analyzer,
        bug_analyzer=bug_analyzer,
        dependency_analyzer=dep_analyzer,
        documentation_generator=doc_generator,
        max_revisions=settings.MAX_REFERENCE_REVISIONS,
    )


@pytest.mark.parametrize(
    ("question", "expected_category", "expected_handler", "expected_substring"),
    [
        (
            "How does authentication work?",
            "CODE_QA",
            "code_qa_node",
            "verify_jwt_token",
        ),
        (
            "Explain the architecture.",
            "ARCHITECTURE",
            "architecture_node",
            "Architecture Overview",
        ),
        (
            "Identify possible bugs in the code.",
            "BUG_ANALYSIS",
            "bug_analysis_node",
            "Naive prefix check",
        ),
        (
            "Explain the dependencies.",
            "DEPENDENCY_ANALYSIS",
            "dependency_analysis_node",
            "fastapi",
        ),
        (
            "Generate documentation for a function.",
            "DOCUMENTATION",
            "documentation_node",
            "### Overview",
        ),
        (
            "What does this repository do?",
            "GENERAL",
            "general_node",
            "FastAPI service",
        ),
    ],
)
def test_complete_agent_handles_all_six_workflows(
    tmp_path,
    question: str,
    expected_category: str,
    expected_handler: str,
    expected_substring: str,
) -> None:
    graph = _build_complete_agent_for_sample_repo(tmp_path)

    final_state = asyncio.run(
        run_repomind_workflow(
            question=question,
            owner="acme",
            repository="repomind-demo",
            branch="main",
            graph=graph,
        )
    )

    assert final_state["error"] is None
    assert final_state["query_category"] == expected_category
    assert final_state["analysis_results"]["handled_by"] == expected_handler
    assert final_state["analysis_results"]["finalized"] is True
    assert final_state["analysis_results"]["verification_status"] == "verified"
    assert final_state["reference_verification"]["passed"] is True
    assert expected_substring in (final_state["final_response"] or "")
