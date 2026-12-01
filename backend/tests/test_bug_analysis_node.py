import asyncio
import hashlib
from typing import Any

from langchain_core.runnables import RunnableLambda

from app.agents import (
    BugAnalyzer,
    BugFinding,
    LLMBugAnalysisReport,
    build_repomind_graph,
    run_repomind_workflow,
)
from app.core.config import Settings
from app.rag.chunker import CodeChunker
from app.rag.embeddings import EmbeddingService
from app.rag.hybrid_search import tokenize_code_text
from app.rag.llm import LLMService
from app.rag.retriever import CodeRetriever, RetrievalResult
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


class _MockBugLLM:
    def __init__(self, report: LLMBugAnalysisReport) -> None:
        self._report = report
        self.calls = 0

    def with_structured_output(self, _: Any):
        async def _invoke(_: Any) -> LLMBugAnalysisReport:
            self.calls += 1
            return self._report

        return RunnableLambda(_invoke)


def test_bug_analysis_node_returns_structured_findings_and_distinguishes_confidence(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"),
        RETRIEVAL_TOP_K=4,
    )
    chunker = CodeChunker.from_settings(settings)
    emb_service = EmbeddingService(settings, embeddings_model=_DeterministicEmbeddings())
    vector_store = VectorStoreService(settings)
    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=vector_store,
        default_top_k=settings.RETRIEVAL_TOP_K,
    )

    docs = [
        LoadedDocument(
            owner="acme",
            repository="payments",
            branch="main",
            path="app/payment/processor.py",
            directory="app/payment",
            name="processor.py",
            extension=".py",
            language="Python",
            size=220,
            content=(
                "import time\n\n"
                "async def charge_card(user, amount_sql: str):\n"
                "    time.sleep(1)\n"
                "    return user.profile.card_id\n"
            ),
        )
    ]
    chunk_res = chunker.chunk_documents(docs)
    emb_res = asyncio.run(emb_service.embed_documents(chunk_res.chunks))
    vector_store.upsert_chunks(owner="acme", repository="payments", chunks=emb_res.items)

    mock_report = LLMBugAnalysisReport(
        summary="Identified blocking async call and potential null dereference in payment processor.",
        findings=[
            BugFinding(
                title="Blocking time.sleep inside async function",
                description="Calling synchronous time.sleep(1) blocks the event loop.",
                severity="high",
                category="async_behavior",
                confidence="confirmed",
                affected_file="app/payment/processor.py",
                start_line=4,
                end_line=4,
                evidence="time.sleep(1) inside async def charge_card",
                suggested_fix="Replace time.sleep(1) with await asyncio.sleep(1).",
            ),
            BugFinding(
                title="Potential None dereference on user.profile",
                description="user.profile may be None if profile is not loaded.",
                severity="medium",
                category="null_reference",
                confidence="possible_risk",
                affected_file="app/payment/processor.py",
                start_line=5,
                end_line=5,
                evidence="return user.profile.card_id",
                suggested_fix="Guard against user is None or user.profile is None.",
            ),
        ],
    )

    analyzer = BugAnalyzer(
        retriever=retriever,
        llm_service=LLMService(settings),
        llm=_MockBugLLM(mock_report),
    )
    graph = build_repomind_graph(bug_analyzer=analyzer)

    final_state = asyncio.run(
        run_repomind_workflow(
            question="Find possible bugs in the payment module.",
            owner="acme",
            repository="payments",
            graph=graph,
        )
    )

    assert final_state["error"] is None
    assert final_state["query_category"] == "BUG_ANALYSIS"
    results = final_state["analysis_results"]
    assert results["handled_by"] == "bug_analysis_node"
    assert results["status"] == "completed"
    assert results["confirmed_count"] == 1
    assert results["possible_risk_count"] == 1
    assert results["citation_valid"] is True
    assert len(results["findings"]) == 2
    assert "not a replacement for running automated tests" in results["disclaimer"].lower()
    assert "Confirmed Issues: **1**" in (final_state["final_response"] or "")


def test_bug_analysis_filters_out_unverified_file_paths(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"),
        RETRIEVAL_TOP_K=4,
    )
    chunker = CodeChunker.from_settings(settings)
    emb_service = EmbeddingService(settings, embeddings_model=_DeterministicEmbeddings())
    vector_store = VectorStoreService(settings)
    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=vector_store,
        default_top_k=settings.RETRIEVAL_TOP_K,
    )

    doc = LoadedDocument(
        owner="acme",
        repository="payments",
        branch="main",
        path="app/payment/processor.py",
        directory="app/payment",
        name="processor.py",
        extension=".py",
        language="Python",
        size=40,
        content="def pay():\n    return True\n",
    )
    chunk_res = chunker.chunk_documents([doc])
    emb_res = asyncio.run(emb_service.embed_documents(chunk_res.chunks))
    vector_store.upsert_chunks(owner="acme", repository="payments", chunks=emb_res.items)

    mock_report = LLMBugAnalysisReport(
        summary="Report with one fabricated file.",
        findings=[
            BugFinding(
                title="Fabricated issue",
                description="Does not exist in retrieved chunks.",
                severity="low",
                category="other",
                confidence="possible_risk",
                affected_file="app/nonexistent/fake.py",
                evidence="fake",
                suggested_fix="none",
            )
        ],
    )
    analyzer = BugAnalyzer(
        retriever=retriever,
        llm_service=LLMService(settings),
        llm=_MockBugLLM(mock_report),
    )

    report, _ = asyncio.run(
        analyzer.analyze(
            owner="acme",
            repository="payments",
            question="Find possible bugs in pay",
        )
    )

    assert report.citation_valid is False
    assert report.unverified_references == ["app/nonexistent/fake.py"]
    assert report.findings == []


def test_bug_analysis_handles_empty_retrieval_without_llm_call() -> None:
    class _EmptyRetriever:
        async def retrieve(self, **kwargs: Any) -> RetrievalResult:
            return RetrievalResult(
                query=kwargs["question"],
                owner=kwargs["owner"],
                repository=kwargs["repository"],
                top_k=4,
                total_results=0,
                results=[],
            )

    mock_llm = _MockBugLLM(LLMBugAnalysisReport(summary="unused", findings=[]))
    analyzer = BugAnalyzer(
        retriever=_EmptyRetriever(),  # type: ignore[arg-type]
        llm_service=LLMService(Settings(_env_file=None)),
        llm=mock_llm,
    )

    report, matches = asyncio.run(
        analyzer.analyze(owner="acme", repository="payments", question="Find bugs")
    )

    assert mock_llm.calls == 0
    assert matches == []
    assert report.insufficient_context is True
    assert report.findings == []
