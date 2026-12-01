from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.exceptions import NotFoundError
from app.main import create_app


def test_swagger_ui_and_openapi_schema() -> None:
    app = create_app()
    client = TestClient(app)

    docs_response = client.get("/docs")
    assert docs_response.status_code == 200
    assert "text/html" in docs_response.headers["content-type"]
    assert "SwaggerUIBundle" in docs_response.text

    openapi_response = client.get("/openapi.json")
    assert openapi_response.status_code == 200
    schema = openapi_response.json()
    assert schema["info"]["title"] == "RepoMind"
    assert "/health" in schema["paths"]


def test_cors_allows_react_dev_server() -> None:
    app = create_app()
    client = TestClient(app)

    response = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_centralized_http_404_exception_handling() -> None:
    app = create_app()
    client = TestClient(app)

    response = client.get("/non-existent-route")
    assert response.status_code == 404
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "HTTP_404"
    assert body["path"] == "/non-existent-route"
    assert "timestamp" in body


def test_centralized_app_and_validation_exception_handling() -> None:
    app = create_app()
    test_router = APIRouter()

    class ItemPayload(BaseModel):
        count: int

    @test_router.get("/_test/not-found")
    async def raise_not_found() -> None:
        raise NotFoundError("Repository not found", details={"repo": "example/repo"})

    @test_router.post("/_test/validate")
    async def validate_payload(payload: ItemPayload) -> dict[str, int]:
        return {"count": payload.count}

    app.include_router(test_router)
    client = TestClient(app, raise_server_exceptions=False)

    not_found_res = client.get("/_test/not-found")
    assert not_found_res.status_code == 404
    nf_body = not_found_res.json()
    assert nf_body["success"] is False
    assert nf_body["error"]["code"] == "NOT_FOUND"
    assert nf_body["error"]["message"] == "Repository not found"
    assert nf_body["error"]["details"] == {"repo": "example/repo"}

    val_res = client.post("/_test/validate", json={"count": "invalid-int"})
    assert val_res.status_code == 422
    val_body = val_res.json()
    assert val_body["success"] is False
    assert val_body["error"]["code"] == "VALIDATION_ERROR"
    assert isinstance(val_body["error"]["details"], list)
