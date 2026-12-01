import asyncio
import hashlib
from typing import Any

from langchain_core.runnables import RunnableLambda

from app.agents import (
    DocParameter,
    DocumentationGenerator,
    LLMDocumentationOutput,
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


class _MockDocLLM:
    def __init__(self, output: LLMDocumentationOutput) -> None:
        self._output = output
        self.captured_prompts: list[str] = []

    def with_structured_output(self, _: Any):
        async def _invoke(prompt_value: Any) -> LLMDocumentationOutput:
            self.captured_prompts.append(prompt_value.to_string())
            return self._output

        return RunnableLambda(_invoke)


def _setup_polyglot_repo(tmp_path) -> tuple[Settings, CodeRetriever]:
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_path / "chroma"),
        RETRIEVAL_TOP_K=3,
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
            repository="sdk",
            branch="main",
            path="python/auth.py",
            directory="python",
            name="auth.py",
            extension=".py",
            language="Python",
            size=180,
            content=(
                "def verify_api_key(api_key: str, expected_prefix: str = 'rk_') -> bool:\n"
                "    if not api_key:\n"
                "        raise ValueError('api_key is required')\n"
                "    return api_key.startswith(expected_prefix)\n"
            ),
        ),
        LoadedDocument(
            owner="acme",
            repository="sdk",
            branch="main",
            path="js/users.js",
            directory="js",
            name="users.js",
            extension=".js",
            language="JavaScript",
            size=160,
            content=(
                "export async function fetchUserProfile(userId, client) {\n"
                "  if (!userId) throw new Error('userId is required');\n"
                "  return await client.get(`/users/${userId}`);\n"
                "}\n"
            ),
        ),
    ]
    chunk_res = chunker.chunk_documents(docs)
    emb_res = asyncio.run(emb_service.embed_documents(chunk_res.chunks))
    vector_store.upsert_chunks(owner="acme", repository="sdk", chunks=emb_res.items)
    return settings, retriever


def test_documentation_node_generates_python_markdown_docs(tmp_path) -> None:
    settings, retriever = _setup_polyglot_repo(tmp_path)
    py_output = LLMDocumentationOutput(
        target_name="verify_api_key",
        overview="Validates that a provided API key is non-empty and matches the expected prefix.",
        parameters=[
            DocParameter(name="api_key", type_hint="str", description="The API key string to validate."),
            DocParameter(
                name="expected_prefix",
                type_hint="str",
                description="Required prefix, defaulting to 'rk_'.",
            ),
        ],
        return_value="`bool` — `True` if `api_key` starts with `expected_prefix`, otherwise `False`.",
        internal_logic="Checks whether `api_key` is truthy, raises `ValueError` if empty, and checks `startswith`.",
        exceptions_and_side_effects=["`ValueError`: Raised when `api_key` is empty."],
        usage_example="```python\nis_valid = verify_api_key('rk_12345')\n```",
    )
    generator = DocumentationGenerator(
        retriever=retriever,
        llm_service=LLMService(settings),
        llm=_MockDocLLM(py_output),
    )
    graph = build_repomind_graph(documentation_generator=generator)

    final_state = asyncio.run(
        run_repomind_workflow(
            question="Generate documentation for verify_api_key",
            owner="acme",
            repository="sdk",
            graph=graph,
        )
    )

    assert final_state["error"] is None
    assert final_state["query_category"] == "DOCUMENTATION"
    assert final_state["analysis_results"]["handled_by"] == "documentation_node"
    assert final_state["analysis_results"]["target_name"] == "verify_api_key"

    md = final_state["final_response"] or ""
    for heading in (
        "### Overview",
        "### Parameters",
        "### Return value",
        "### Internal logic",
        "### Exceptions",
        "### Usage example",
        "### Source reference",
    ):
        assert heading in md
    assert "`python/auth.py`" in md


def test_documentation_node_generates_javascript_markdown_docs(tmp_path) -> None:
    settings, retriever = _setup_polyglot_repo(tmp_path)
    js_output = LLMDocumentationOutput(
        target_name="fetchUserProfile",
        overview="Asynchronously fetches a user profile from the API client.",
        parameters=[
            DocParameter(name="userId", description="Unique user identifier."),
            DocParameter(name="client", description="HTTP client with an async `get` method."),
        ],
        return_value="Promise resolving to the response of `client.get('/users/${userId}')`.",
        internal_logic="Guards against falsy `userId` and awaits `client.get` for the user endpoint.",
        exceptions_and_side_effects=[
            "`Error`: Thrown if `userId` is falsy.",
            "Network I/O via `client.get`.",
        ],
        usage_example="```javascript\nconst profile = await fetchUserProfile('u_42', apiClient);\n```",
    )
    generator = DocumentationGenerator(
        retriever=retriever,
        llm_service=LLMService(settings),
        llm=_MockDocLLM(js_output),
    )
    graph = build_repomind_graph(documentation_generator=generator)

    final_state = asyncio.run(
        run_repomind_workflow(
            question="Generate documentation for fetchUserProfile",
            owner="acme",
            repository="sdk",
            graph=graph,
        )
    )

    assert final_state["error"] is None
    assert final_state["query_category"] == "DOCUMENTATION"
    md = final_state["final_response"] or ""
    assert "`js/users.js`" in md
    assert "### Source reference" in md
    assert "fetchUserProfile" in md
