import asyncio

from langchain_core.documents import Document

from app.agents import (
    DependencyAnalyzer,
    build_repomind_graph,
    run_repomind_workflow,
)
from app.core.config import Settings
from app.rag.embeddings import EmbeddedChunk
from app.rag.vector_store import VectorStoreService


def _store_manifest_files(
    tmp_path,
    *,
    owner: str,
    repository: str,
    files: list[tuple[str, str]],
) -> VectorStoreService:
    settings = Settings(_env_file=None, CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"))
    store = VectorStoreService(settings)
    chunks = [
        EmbeddedChunk(
            chunk_id=f"{owner}/{repository}:main:{path}:0",
            document=Document(
                page_content=content,
                metadata={
                    "owner": owner,
                    "repository": repository,
                    "full_name": f"{owner}/{repository}",
                    "branch": "main",
                    "file_path": path,
                    "chunk_index": 0,
                    "language": "text",
                    "start_line": 1,
                    "end_line": max(1, content.count("\n") + 1),
                },
            ),
            embedding=[0.1, 0.2, 0.3, 0.4],
        )
        for path, content in files
    ]
    store.upsert_chunks(owner=owner, repository=repository, chunks=chunks)
    return store


def test_dependency_analysis_node_parses_all_manifest_formats_and_duplicates(tmp_path) -> None:
    manifests = [
        (
            "frontend/package.json",
            '{"dependencies": {"react": "^19.0.0", "axios": "^1.7.0"}, "devDependencies": {"vitest": "^2.0.0"}}',
        ),
        (
            "backend/requirements.txt",
            "# Core deps\nfastapi>=0.115.0\nhttpx>=0.27.0\n",
        ),
        (
            "backend/pyproject.toml",
            '[project]\nname = "api"\ndependencies = ["httpx>=0.27.0", "pydantic>=2.9.0"]\n'
            '[project.optional-dependencies]\ndev = ["pytest>=8.3.0"]\n',
        ),
        (
            "java/pom.xml",
            "<project><dependencies>"
            "<dependency><groupId>org.springframework.boot</groupId>"
            "<artifactId>spring-boot-starter-web</artifactId><version>3.3.0</version></dependency>"
            "<dependency><groupId>org.junit.jupiter</groupId>"
            "<artifactId>junit-jupiter</artifactId><version>5.10.2</version><scope>test</scope></dependency>"
            "</dependencies></project>",
        ),
        (
            "go/go.mod",
            "module example.com/svc\nrequire (\n\tgithub.com/gin-gonic/gin v1.10.0\n)\n",
        ),
        (
            "rust/Cargo.toml",
            '[package]\nname = "worker"\n[dependencies]\naxum = "0.7.5"\nserde = { version = "1.0" }\n'
            '[dev-dependencies]\ntokio = "1.40"\n',
        ),
    ]

    store = _store_manifest_files(
        tmp_path, owner="acme", repository="polyglot", files=manifests
    )
    analyzer = DependencyAnalyzer(vector_store=store)
    graph = build_repomind_graph(dependency_analyzer=analyzer)

    final_state = asyncio.run(
        run_repomind_workflow(
            question="Analyze the dependencies in requirements.txt and package.json.",
            owner="acme",
            repository="polyglot",
            graph=graph,
        )
    )

    assert final_state["error"] is None
    assert final_state["query_category"] == "DEPENDENCY_ANALYSIS"
    results = final_state["analysis_results"]
    assert results["handled_by"] == "dependency_analysis_node"
    assert results["status"] == "completed"
    assert len(results["manifest_files"]) == 6
    assert results["total_dependencies"] == 14
    assert results["direct_count"] == 10
    assert results["dev_count"] == 4
    assert results["outdated_check_available"] is False

    # Framework detection
    framework_names = {fw["name"] for fw in results["major_frameworks"]}
    assert {
        "react",
        "fastapi",
        "spring-boot-starter-web",
        "github.com/gin-gonic/gin",
        "axum",
    }.issubset(framework_names)

    # Duplicate detection (httpx appears in both requirements.txt and pyproject.toml)
    dup_names = {d["name"].lower() for d in results["duplicates"]}
    assert "httpx" in dup_names

    # Category grouping
    assert "web_framework" in results["grouped_by_category"]
    assert "testing" in results["grouped_by_category"]

    assert len(final_state["citations"]) == 6
    assert "Major Frameworks" in (final_state["final_response"] or "")


def test_dependency_analysis_handles_repo_without_manifests(tmp_path) -> None:
    store = _store_manifest_files(
        tmp_path,
        owner="acme",
        repository="no-deps",
        files=[("main.py", "print('hello')\n")],
    )
    analyzer = DependencyAnalyzer(vector_store=store)
    graph = build_repomind_graph(dependency_analyzer=analyzer)

    final_state = asyncio.run(
        run_repomind_workflow(
            question="Analyze dependencies in this repo.",
            owner="acme",
            repository="no-deps",
            graph=graph,
        )
    )

    assert final_state["error"] is None
    assert final_state["analysis_results"]["status"] == "no_manifests_found"
    assert final_state["analysis_results"]["total_dependencies"] == 0
    assert "No supported dependency manifest files" in (final_state["final_response"] or "")
