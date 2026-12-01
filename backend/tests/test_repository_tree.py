import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.http_client import AsyncHTTPClient, get_http_client
from app.main import create_app
from app.services.tree_parser import RepositoryTreeParser


def _build_test_client(handler, *, max_tree_items: int = 5000) -> TestClient:
    app = create_app()
    settings = Settings(
        _env_file=None,
        HTTP_MAX_RETRIES=0,
        MAX_TREE_ITEMS=max_tree_items,
    )
    mock_http_client = AsyncHTTPClient.from_settings(
        settings,
        transport=httpx.MockTransport(handler),
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_http_client] = lambda: mock_http_client
    return TestClient(app)


def test_get_repository_tree_extracts_files_languages_and_excludes_artifacts() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/acme/repomind":
            return httpx.Response(200, json={"default_branch": "main"})
        if (
            request.url.path == "/repos/acme/repomind/git/trees/main"
            and request.url.params.get("recursive") == "1"
        ):
            return httpx.Response(
                200,
                json={
                    "sha": "abc123",
                    "truncated": False,
                    "tree": [
                        {"path": "src", "type": "tree"},
                        {"path": "src/main.py", "type": "blob", "size": 1024},
                        {"path": "src/App.tsx", "type": "blob", "size": 512},
                        {"path": "README.md", "type": "blob", "size": 2048},
                        {"path": "package.json", "type": "blob", "size": 400},
                        {"path": "requirements.txt", "type": "blob", "size": 250},
                        {"path": "pyproject.toml", "type": "blob", "size": 300},
                        {"path": "Dockerfile", "type": "blob", "size": 180},
                        {"path": "docker-compose.yml", "type": "blob", "size": 320},
                        {"path": "pom.xml", "type": "blob", "size": 900},
                        {"path": "go.mod", "type": "blob", "size": 150},
                        # Should be excluded:
                        {"path": ".git/config", "type": "blob", "size": 100},
                        {"path": "node_modules/react/index.js", "type": "blob", "size": 8000},
                        {"path": "src/__pycache__/main.cpython-311.pyc", "type": "blob", "size": 400},
                        {"path": ".venv/bin/python", "type": "blob", "size": 1000},
                        {"path": "dist/bundle.min.js", "type": "blob", "size": 5000},
                        {"path": ".DS_Store", "type": "blob", "size": 64},
                    ],
                },
            )
        return httpx.Response(404)

    client = _build_test_client(handler)
    response = client.get("/api/repositories/acme/repomind/tree")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True

    data = body["data"]
    assert data["owner"] == "acme"
    assert data["repository"] == "repomind"
    assert data["default_branch"] == "main"
    assert data["sha"] == "abc123"
    assert data["truncated"] is False
    assert data["github_truncated"] is False
    assert data["total_directories"] == 1
    assert data["total_files"] == 10
    assert data["excluded_count"] == 6

    assert set(data["important_files"]) == {
        "README.md",
        "package.json",
        "requirements.txt",
        "pyproject.toml",
        "Dockerfile",
        "docker-compose.yml",
        "pom.xml",
        "go.mod",
    }

    assert data["languages"]["Python"] == 1
    assert data["languages"]["TypeScript"] == 1
    assert data["languages"]["Dockerfile"] == 1
    assert data["languages"]["Go"] == 0 if "Go" in data["languages"] else True

    main_py = next(f for f in data["files"] if f["path"] == "src/main.py")
    assert main_py == {
        "path": "src/main.py",
        "name": "main.py",
        "extension": ".py",
        "size": 1024,
        "language": "Python",
        "is_important": False,
    }


def test_get_repository_tree_detects_github_truncated_flag() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/big/mono":
            return httpx.Response(200, json={"default_branch": "master"})
        return httpx.Response(
            200,
            json={
                "sha": "def456",
                "truncated": True,
                "tree": [{"path": "README.md", "type": "blob", "size": 100}],
            },
        )

    client = _build_test_client(handler)
    response = client.get("/api/repositories/big/mono/tree")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["default_branch"] == "master"
    assert data["truncated"] is True
    assert data["github_truncated"] is True


def test_tree_parser_enforces_max_items_cap_for_large_repos() -> None:
    parser = RepositoryTreeParser()
    raw_tree = [{"path": f"src/file_{i}.py", "type": "blob", "size": 10} for i in range(150)]

    result = parser.parse(
        owner="big",
        repo="repo",
        default_branch="main",
        sha="sha1",
        raw_tree=raw_tree,
        github_truncated=False,
        max_items=100,
    )

    assert result.total_files == 100
    assert result.truncated is True
    assert result.github_truncated is False


def test_get_repository_tree_handles_empty_repo_409() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/acme/empty":
            return httpx.Response(200, json={"default_branch": "main"})
        return httpx.Response(409, json={"message": "Git Repository is empty."})

    client = _build_test_client(handler)
    response = client.get("/api/repositories/acme/empty/tree")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"


def test_get_repository_tree_handles_404_and_rate_limit() -> None:
    def not_found_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    res_404 = _build_test_client(not_found_handler).get("/api/repositories/acme/missing/tree")
    assert res_404.status_code == 404

    def rate_limit_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "60"})

    res_429 = _build_test_client(rate_limit_handler).get("/api/repositories/acme/repo/tree")
    assert res_429.status_code == 429


def test_get_repository_tree_rejects_invalid_params_and_is_in_openapi() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    client = _build_test_client(handler)
    assert client.get("/api/repositories/-bad/repo/tree").status_code == 400

    schema = client.get("/openapi.json").json()
    assert "/api/repositories/{owner}/{repo}/tree" in schema["paths"]
    assert "/api/repositories/{owner}/{repo}/file" in schema["paths"]


def test_get_repository_file_content_returns_decoded_source() -> None:
    import base64

    encoded = base64.b64encode(b"def hello():\n    return 'world'\n").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/acme/repomind/contents/src/main.py":
            return httpx.Response(
                200,
                json={
                    "type": "file",
                    "encoding": "base64",
                    "content": encoded,
                    "size": 32,
                },
            )
        return httpx.Response(404)

    client = _build_test_client(handler)
    response = client.get(
        "/api/repositories/acme/repomind/file",
        params={"path": "src/main.py", "branch": "main"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["path"] == "src/main.py"
    assert "def hello():" in payload["data"]["content"]


def test_get_repository_file_content_rejects_path_traversal() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    client = _build_test_client(handler)
    response = client.get(
        "/api/repositories/acme/repomind/file",
        params={"path": "../secrets.txt", "branch": "main"},
    )
    assert response.status_code == 400


def test_get_repository_architecture_returns_report_and_registers_openapi() -> None:
    from types import SimpleNamespace

    from app.agents.architecture import ArchitectureAnalysisReport, ArchitectureComponent, get_architecture_analyzer
    from app.rag.vector_store import get_vector_store_service

    class _FakeVS:
        def get_collection_stats(self, owner: str, repo: str):
            return SimpleNamespace(collection_name=f"repomind_{owner}_{repo}", document_count=10)

    class _FakeAnalyzer:
        async def analyze(self, *, owner: str, repository: str, question: str):
            report = ArchitectureAnalysisReport(
                owner=owner,
                repository=repository,
                architecture_overview="Modular FastAPI service.",
                major_components=[
                    ArchitectureComponent(
                        name="API Router",
                        layer="api",
                        responsibility="Routes HTTP requests",
                        file_paths=["app/api/router.py"],
                    )
                ],
                important_file_references=["app/api/router.py"],
                execution_flow="Request -> Router -> Service",
                duration_ms=12.5,
            )
            return report, []

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    client = _build_test_client(handler)
    client.app.dependency_overrides[get_vector_store_service] = lambda: _FakeVS()
    client.app.dependency_overrides[get_architecture_analyzer] = lambda: _FakeAnalyzer()

    res = client.get("/api/repositories/acme/repomind/architecture")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["data"]["architecture_overview"] == "Modular FastAPI service."
    assert body["data"]["major_components"][0]["name"] == "API Router"

    schema = client.get("/openapi.json").json()
    assert "/api/repositories/{owner}/{repo}/architecture" in schema["paths"]


def test_get_repository_bugs_and_dependencies_endpoints() -> None:
    from types import SimpleNamespace

    from app.agents.bug_analysis import BugAnalysisReport, BugFinding, get_bug_analyzer
    from app.agents.dependency_analysis import (
        DependencyAnalysisReport,
        DependencyItem,
        get_dependency_analyzer,
    )
    from app.rag.vector_store import get_vector_store_service

    class _FakeVS:
        def get_collection_stats(self, owner: str, repo: str):
            return SimpleNamespace(collection_name=f"repomind_{owner}_{repo}", document_count=8)

    class _FakeBugAnalyzer:
        async def analyze(self, *, owner: str, repository: str, question: str):
            return (
                BugAnalysisReport(
                    owner=owner,
                    repository=repository,
                    summary="Found 1 potential risk.",
                    findings=[
                        BugFinding(
                            title="Missing timeout on HTTP request",
                            description="Request lacks explicit timeout.",
                            severity="medium",
                            category="error_handling",
                            confidence="possible_risk",
                            affected_file="app/client.py",
                            start_line=10,
                            end_line=14,
                            evidence="httpx.get(url)",
                            suggested_fix="Pass timeout=10.0 to httpx.get.",
                        )
                    ],
                    confirmed_count=0,
                    possible_risk_count=1,
                    duration_ms=8.0,
                ),
                [],
            )

    class _FakeDepAnalyzer:
        async def analyze(self, *, owner: str, repository: str, question: str):
            return (
                DependencyAnalysisReport(
                    owner=owner,
                    repository=repository,
                    manifest_files=["pyproject.toml"],
                    total_dependencies=1,
                    direct_count=1,
                    dev_count=0,
                    dependencies=[
                        DependencyItem(
                            name="fastapi",
                            version=">=0.115.0",
                            ecosystem="python",
                            source_file="pyproject.toml",
                            is_dev=False,
                            is_framework=True,
                            category="web_framework",
                            purpose="High-performance Python web framework",
                        )
                    ],
                    grouped_by_category={"web_framework": ["fastapi"]},
                    duration_ms=4.5,
                ),
                [],
            )

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    client = _build_test_client(handler)
    client.app.dependency_overrides[get_vector_store_service] = lambda: _FakeVS()
    client.app.dependency_overrides[get_bug_analyzer] = lambda: _FakeBugAnalyzer()
    client.app.dependency_overrides[get_dependency_analyzer] = lambda: _FakeDepAnalyzer()

    bugs_res = client.get("/api/repositories/acme/repomind/bugs")
    assert bugs_res.status_code == 200
    assert bugs_res.json()["data"]["findings"][0]["confidence"] == "possible_risk"

    deps_res = client.get("/api/repositories/acme/repomind/dependencies")
    assert deps_res.status_code == 200
    assert deps_res.json()["data"]["dependencies"][0]["name"] == "fastapi"


def test_post_repository_documentation_endpoint() -> None:
    from types import SimpleNamespace

    from app.agents.documentation import (
        DocParameter,
        DocumentationReport,
        get_documentation_generator,
    )
    from app.rag.vector_store import get_vector_store_service

    class _FakeVS:
        def get_collection_stats(self, owner: str, repo: str):
            return SimpleNamespace(collection_name=f"repomind_{owner}_{repo}", document_count=8)

    class _FakeDocGen:
        async def generate(self, *, owner: str, repository: str, question: str, file_path: str | None = None):
            report = DocumentationReport(
                owner=owner,
                repository=repository,
                target_name="create_app",
                overview="Creates and configures the FastAPI application.",
                parameters=[
                    DocParameter(name="debug", type_hint="bool", description="Enable debug mode")
                ],
                return_value="Configured FastAPI instance",
                internal_logic="Initializes middleware, exception handlers, and routers.",
                exceptions_and_side_effects=[],
                usage_example="```python\napp = create_app()\n```",
                source_references=[file_path or "app/main.py"],
                duration_ms=9.2,
            )
            return report, []

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    client = _build_test_client(handler)
    client.app.dependency_overrides[get_vector_store_service] = lambda: _FakeVS()
    client.app.dependency_overrides[get_documentation_generator] = lambda: _FakeDocGen()

    res = client.post(
        "/api/repositories/acme/repomind/documentation",
        json={"file_path": "app/main.py", "target": "create_app"},
    )
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["report"]["target_name"] == "create_app"
    assert "## `create_app` Documentation" in data["markdown"]
