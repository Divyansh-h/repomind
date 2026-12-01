from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agents.graph import build_repomind_graph, get_repomind_graph
from app.main import create_app
from app.rag.vector_store import get_vector_store_service


class _FakeVectorStore:
    def __init__(self, document_count: int = 12) -> None:
        self._document_count = document_count

    def get_collection_stats(self, owner: str, repository: str) -> SimpleNamespace:
        return SimpleNamespace(
            collection_name=f"repomind_{owner}_{repository}",
            document_count=self._document_count,
        )


def _build_chat_test_client(*, document_count: int = 12, workflow_error: str | None = None) -> TestClient:
    app = create_app()

    async def fake_classify(state):
        if workflow_error:
            return {"error": {"code": "WORKFLOW_ERROR", "message": workflow_error}}
        return {"query_category": "ARCHITECTURE"}

    async def fake_arch(state):
        return {
            "analysis": "FastAPI app with modular routers.",
            "retrieved_chunks": [
                {
                    "chunk_id": "c1",
                    "file_path": "app/main.py",
                    "language": "Python",
                    "start_line": 1,
                    "end_line": 20,
                    "content": "app = create_app()",
                }
            ],
            "citations": [
                {
                    "chunk_id": "c1",
                    "file_path": "app/main.py",
                    "language": "Python",
                    "start_line": 1,
                    "end_line": 20,
                    "cited_in_answer": True,
                }
            ],
            "final_response": "The project uses `create_app()` in `app/main.py`.",
        }

    async def fake_check(state):
        return {"reference_verification": {"status": "verified"}}

    graph = build_repomind_graph(
        classify_node=fake_classify,
        max_revisions=0,
        node_overrides={
            "architecture_node": fake_arch,
            "check_references": fake_check,
        },
    )

    app.dependency_overrides[get_vector_store_service] = lambda: _FakeVectorStore(
        document_count=document_count
    )
    app.dependency_overrides[get_repomind_graph] = lambda: graph
    return TestClient(app)


def test_post_chat_executes_langgraph_and_returns_citations() -> None:
    client = _build_chat_test_client(document_count=15)
    response = client.post(
        "/api/chat",
        json={
            "repository_id": "acme/repomind",
            "conversation_id": "conv-1",
            "question": "Explain the project architecture.",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    data = payload["data"]
    assert data["repository_id"] == "acme/repomind"
    assert data["conversation_id"] == "conv-1"
    assert data["category"] == "ARCHITECTURE"
    assert data["verification_status"] == "verified"
    assert "create_app()" in data["answer"]
    assert len(data["citations"]) == 1
    assert data["citations"][0]["file_path"] == "app/main.py"


def test_post_chat_returns_404_when_repository_not_indexed() -> None:
    client = _build_chat_test_client(document_count=0)
    response = client.post(
        "/api/chat",
        json={
            "repository_id": "acme/unindexed",
            "conversation_id": "conv-1",
            "question": "How does it work?",
        },
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_post_chat_rejects_invalid_repository_id() -> None:
    client = _build_chat_test_client()
    response = client.post(
        "/api/chat",
        json={
            "repository_id": "invalid-slug",
            "conversation_id": "conv-1",
            "question": "Hello?",
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST"


def test_post_chat_handles_workflow_error_and_registers_openapi() -> None:
    client = _build_chat_test_client(workflow_error="LLM quota exceeded")
    response = client.post(
        "/api/chat",
        json={
            "repository_id": "acme/repomind",
            "conversation_id": "conv-1",
            "question": "Explain architecture",
        },
    )
    assert response.status_code == 500
    assert "LLM quota exceeded" in response.json()["error"]["message"]

    schema = client.get("/openapi.json").json()
    assert "/api/chat" in schema["paths"]
    assert "/api/chat/stream" in schema["paths"]


def test_post_chat_stream_emits_status_delta_and_done_events() -> None:
    import json

    client = _build_chat_test_client(document_count=15)
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={
            "repository_id": "acme/repomind",
            "conversation_id": "conv-stream-1",
            "question": "Explain the project architecture.",
        },
    ) as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        events = [
            json.loads(line.removeprefix("data: "))
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]

    event_types = [ev["type"] for ev in events]
    assert "status" in event_types
    assert "delta" in event_types
    assert event_types[-1] == "done"

    streamed_text = "".join(ev["content"] for ev in events if ev["type"] == "delta")
    done_event = events[-1]
    assert "create_app()" in streamed_text
    assert done_event["repository_id"] == "acme/repomind"
    assert done_event["conversation_id"] == "conv-stream-1"
    assert done_event["category"] == "ARCHITECTURE"
    assert done_event["verification_status"] == "verified"
    assert len(done_event["citations"]) == 1
    assert done_event["citations"][0]["file_path"] == "app/main.py"


def test_post_chat_stream_emits_error_event_on_workflow_failure() -> None:
    import json

    client = _build_chat_test_client(workflow_error="Upstream model timeout")
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={
            "repository_id": "acme/repomind",
            "conversation_id": "conv-stream-err",
            "question": "Explain architecture",
        },
    ) as response:
        assert response.status_code == 200
        events = [
            json.loads(line.removeprefix("data: "))
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]

    assert len(events) == 1
    assert events[0]["type"] == "error"
    assert events[0]["code"] == "WORKFLOW_EXECUTION_ERROR"
    assert "Upstream model timeout" in events[0]["message"]
