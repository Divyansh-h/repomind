import asyncio
import hashlib
from typing import Any

from langchain_core.runnables import RunnableLambda

from app.agents import (
    ArchitectureAnalyzer,
    ArchitectureComponent,
    LLMArchitectureReport,
    build_repomind_graph,
    run_repomind_workflow,
)
from app.core.config import Settings
from app.rag.chunker import CodeChunker
from app.rag.embeddings import EmbeddingService
from app.rag.hybrid_search import tokenize_code_text
from app.rag.llm import LLMService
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


class _MockArchitectureLLM:
    def __init__(self, report: LLMArchitectureReport) -> None:
        self._report = report
        self.captured_prompts: list[str] = []

    def with_structured_output(self, _: Any):
        async def _invoke(prompt_value: Any) -> LLMArchitectureReport:
            self.captured_prompts.append(prompt_value.to_string())
            return self._report

        return RunnableLambda(_invoke)


def _index_repo(
    tmp_path,
    *,
    owner: str,
    repository: str,
    files: list[tuple[str, str, str]],
) -> tuple[Settings, VectorStoreService, CodeRetriever]:
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"),
        RETRIEVAL_TOP_K=5,
    )
    chunker = CodeChunker.from_settings(settings)
    emb_service = EmbeddingService(settings, embeddings_model=_DeterministicEmbeddings())
    vector_store = VectorStoreService(settings)
    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=vector_store,
        default_top_k=settings.RETRIEVAL_TOP_K,
    )

    loaded_docs = [
        LoadedDocument(
            owner=owner,
            repository=repository,
            branch="main",
            path=path,
            directory=path.rsplit("/", 1)[0] if "/" in path else "",
            name=path.rsplit("/", 1)[-1],
            extension=f".{path.rsplit('.', 1)[-1]}" if "." in path else None,
            language=language,
            size=len(content.encode("utf-8")),
            content=content,
        )
        for path, language, content in files
    ]
    chunk_res = chunker.chunk_documents(loaded_docs)
    emb_res = asyncio.run(emb_service.embed_documents(chunk_res.chunks))
    vector_store.upsert_chunks(owner=owner, repository=repository, chunks=emb_res.items)
    return settings, vector_store, retriever


def test_architecture_node_analyzes_fullstack_repository(tmp_path) -> None:
    files = [
        ("backend/app/main.py", "Python", "from fastapi import FastAPI\napp = FastAPI()\n"),
        ("backend/app/api/routes.py", "Python", "def get_items(): return []\n"),
        ("backend/app/services/github_client.py", "Python", "class GitHubClient: pass\n"),
        ("backend/app/db/session.py", "Python", "class DatabasePool: pass\n"),
        ("backend/requirements.txt", "Text", "fastapi\nuvicorn\nhttpx\n"),
        ("frontend/src/App.tsx", "TypeScript", "export function App() { return <main />; }\n"),
        ("frontend/package.json", "JSON", '{"dependencies": {"react": "^19.0.0"}}\n'),
        ("docker-compose.yml", "YAML", "services:\n  backend:\n    ports: ['8000:8000']\n"),
    ]
    settings, vector_store, retriever = _index_repo(
        tmp_path, owner="acme", repository="fullstack-app", files=files
    )

    mock_report = LLMArchitectureReport(
        architecture_overview="Full-stack FastAPI backend with a React TypeScript frontend.",
        major_components=[
            ArchitectureComponent(
                name="API Gateway & Routes",
                layer="backend",
                responsibility="Exposes REST endpoints via FastAPI",
                file_paths=["backend/app/main.py", "backend/app/api/routes.py"],
            ),
            ArchitectureComponent(
                name="Web UI",
                layer="frontend",
                responsibility="Renders the React TypeScript interface",
                file_paths=["frontend/src/App.tsx"],
            ),
        ],
        important_file_references=[
            "backend/app/main.py",
            "frontend/src/App.tsx",
            "docker-compose.yml",
        ],
        execution_flow="Frontend App.tsx calls FastAPI routes, which delegate to GitHubClient and DatabasePool.",
        architectural_observations=[
            "Clean separation between API routes, services, and database session pool."
        ],
    )
    mock_llm = _MockArchitectureLLM(mock_report)
    analyzer = ArchitectureAnalyzer(
        vector_store=vector_store,
        retriever=retriever,
        llm_service=LLMService(settings),
        llm=mock_llm,
    )
    graph = build_repomind_graph(architecture_analyzer=analyzer)

    final_state = asyncio.run(
        run_repomind_workflow(
            question="Explain the overall architecture.",
            owner="acme",
            repository="fullstack-app",
            graph=graph,
        )
    )

    assert final_state["error"] is None
    assert final_state["query_category"] == "ARCHITECTURE"
    results = final_state["analysis_results"]
    assert results["handled_by"] == "architecture_node"
    assert results["citation_valid"] is True
    assert set(results["detected_layers"]) == {"backend", "frontend", "infrastructure"}
    assert "backend/app/main.py" in results["entry_points"]
    assert "frontend/src/App.tsx" in results["entry_points"]
    assert "backend/requirements.txt" in results["dependencies_summary"]
    assert len(results["major_components"]) == 2
    assert "Architecture Overview" in (final_state["final_response"] or "")
    assert "backend/app/main.py" in mock_llm.captured_prompts[0]


def test_architecture_node_flags_invented_paths_on_backend_only_repo(tmp_path) -> None:
    files = [
        ("app/main.py", "Python", "def run(): return 'ok'\n"),
        ("pyproject.toml", "TOML", "[project]\nname = 'py-lib'\n"),
    ]
    settings, vector_store, retriever = _index_repo(
        tmp_path, owner="acme", repository="py-lib", files=files
    )

    mock_report = LLMArchitectureReport(
        architecture_overview="Lightweight Python backend library.",
        major_components=[
            ArchitectureComponent(
                name="Core Module",
                layer="backend",
                responsibility="Provides main entry point",
                file_paths=["app/main.py", "frontend/src/App.tsx"],  # hallucinated frontend path
            )
        ],
        important_file_references=["app/main.py", "fake/db.py"],  # hallucinated db path
        execution_flow="Single entry point in app/main.py.",
        architectural_observations=["No database or frontend layer present."],
    )
    analyzer = ArchitectureAnalyzer(
        vector_store=vector_store,
        retriever=retriever,
        llm_service=LLMService(settings),
        llm=_MockArchitectureLLM(mock_report),
    )
    graph = build_repomind_graph(architecture_analyzer=analyzer)

    final_state = asyncio.run(
        run_repomind_workflow(
            question="Explain the overall architecture.",
            owner="acme",
            repository="py-lib",
            graph=graph,
        )
    )

    results = final_state["analysis_results"]
    assert results["detected_layers"] == ["backend"]
    assert results["citation_valid"] is False
    assert set(results["unverified_references"]) == {"fake/db.py", "frontend/src/App.tsx"}
    assert results["important_file_references"] == ["app/main.py"]
    assert results["major_components"][0]["file_paths"] == ["app/main.py"]
