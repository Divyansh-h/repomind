import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.rag.chunker import CodeChunker, CodeChunkerConfig
from app.schemas.repository import LoadedDocument


def _make_doc(
    *,
    path: str = "fastapi/security/oauth2.py",
    content: str = "def hello():\n    return 'world'\n",
    language: str | None = "Python",
    extension: str | None = ".py",
    owner: str = "fastapi",
    repository: str = "fastapi",
    branch: str = "master",
) -> LoadedDocument:
    return LoadedDocument(
        owner=owner,
        repository=repository,
        branch=branch,
        path=path,
        directory=path.rsplit("/", 1)[0] if "/" in path else "",
        name=path.rsplit("/", 1)[-1],
        extension=extension,
        language=language,
        size=len(content.encode("utf-8")),
        content=content,
    )


def test_chunk_attaches_required_metadata_and_indices() -> None:
    content = "\n\n".join(
        f"def func_{i}(x: int) -> int:\n    return x + {i}\n" for i in range(8)
    )
    doc = _make_doc(content=content)

    chunker = CodeChunker(CodeChunkerConfig(chunk_size=120, chunk_overlap=20))
    result = chunker.chunk_documents([doc])

    assert result.stats.total_files == 1
    assert result.stats.chunked_files == 1
    assert result.stats.skipped_empty_files == 0
    assert len(result.chunks) > 1

    for idx, chunk in enumerate(result.chunks):
        assert chunk.metadata["owner"] == "fastapi"
        assert chunk.metadata["repository"] == "fastapi"
        assert chunk.metadata["full_name"] == "fastapi/fastapi"
        assert chunk.metadata["file_path"] == "fastapi/security/oauth2.py"
        assert chunk.metadata["language"] == "python"
        assert chunk.metadata["branch"] == "master"
        assert chunk.metadata["chunk_index"] == idx
        assert chunk.metadata["total_chunks"] == len(result.chunks)
        assert chunk.metadata["extension"] == ".py"


def test_python_splitter_avoids_splitting_inside_logical_functions() -> None:
    func_a = "def alpha():\n    a = 1\n    b = 2\n    return a + b\n"
    func_b = "def beta():\n    c = 3\n    d = 4\n    return c + d\n"
    content = f"{func_a}\n\n{func_b}"

    doc = _make_doc(path="app/math_utils.py", content=content)
    chunker = CodeChunker(CodeChunkerConfig(chunk_size=100, chunk_overlap=0))
    chunks, truncated = chunker.chunk_document(doc)

    assert truncated is False
    assert len(chunks) == 2
    assert "def alpha():" in chunks[0].page_content
    assert "return a + b" in chunks[0].page_content
    assert "def beta():" in chunks[1].page_content
    assert "return c + d" in chunks[1].page_content


def test_supports_multiple_languages_and_generic_fallback() -> None:
    ts_doc = _make_doc(
        path="src/App.tsx",
        content="export function App() {\n  return <div>Hello</div>;\n}\n",
        language=None,
        extension=".tsx",
    )
    yaml_doc = _make_doc(
        path="docker-compose.yml",
        content="services:\n  api:\n    image: python:3.11\n",
        language="YAML",
        extension=".yml",
    )

    chunker = CodeChunker()
    result = chunker.chunk_documents([ts_doc, yaml_doc])

    assert result.stats.total_chunks == 2
    assert result.chunks[0].metadata["language"] == "typescript"
    assert result.chunks[1].metadata["language"] == "yaml"


def test_handles_empty_and_whitespace_only_files() -> None:
    empty_doc = _make_doc(path="empty.py", content="")
    ws_doc = _make_doc(path="spaces.py", content="   \n\t\n  ")
    valid_doc = _make_doc(path="valid.py", content="x = 42\n")

    chunker = CodeChunker()
    result = chunker.chunk_documents([empty_doc, ws_doc, valid_doc])

    assert result.stats.total_files == 3
    assert result.stats.chunked_files == 1
    assert result.stats.skipped_empty_files == 2
    assert result.stats.total_chunks == 1
    assert result.chunks[0].metadata["file_path"] == "valid.py"


def test_handles_very_large_file_with_max_chunks_cap() -> None:
    large_content = "\n".join(f"line_{i} = {i} * 2" for i in range(1000))
    large_doc = _make_doc(path="generated/large.py", content=large_content)

    chunker = CodeChunker(
        CodeChunkerConfig(chunk_size=150, chunk_overlap=20, max_chunks_per_file=5)
    )
    result = chunker.chunk_documents([large_doc])

    assert result.stats.truncated_files == 1
    assert result.stats.total_chunks == 5
    assert [c.metadata["chunk_index"] for c in result.chunks] == [0, 1, 2, 3, 4]
    assert all(c.metadata["total_chunks"] == 5 for c in result.chunks)


def test_config_rejects_overlap_gte_chunk_size_and_loads_from_settings() -> None:
    with pytest.raises(ValidationError):
        CodeChunkerConfig(chunk_size=200, chunk_overlap=200)

    settings = Settings(
        _env_file=None,
        CHUNK_SIZE=500,
        CHUNK_OVERLAP=50,
        CHUNK_MAX_CHUNKS_PER_FILE=10,
    )
    chunker = CodeChunker.from_settings(settings)
    doc = _make_doc(content="a = 1\n" * 100)
    chunks, _ = chunker.chunk_document(doc)
    assert len(chunks) >= 2


def test_python_ast_extracts_imports_docstrings_symbols_and_line_numbers() -> None:
    content = (
        "import os\n"
        "from fastapi import APIRouter, Depends\n\n"
        "# Helper function for greeting\n"
        "async def greet(name: str) -> str:\n"
        '    """Return a friendly greeting."""\n'
        '    return f"Hello {name}"\n\n'
        "class RepoService:\n"
        '    """Service for repository operations."""\n'
        "    def run(self) -> None:\n"
        "        pass\n"
    )
    doc = _make_doc(path="app/services/repo.py", content=content)
    chunker = CodeChunker(CodeChunkerConfig(chunk_size=1200, chunk_overlap=100))
    chunks, truncated = chunker.chunk_document(doc)

    assert truncated is False
    assert len(chunks) == 3

    module_chunk, fn_chunk, cls_chunk = chunks
    assert module_chunk.metadata["symbol_type"] == "module"
    assert module_chunk.metadata["start_line"] == 1
    assert "import os" in module_chunk.page_content

    assert fn_chunk.metadata["symbol_name"] == "greet"
    assert fn_chunk.metadata["symbol_type"] == "async_function"
    assert fn_chunk.metadata["docstring"] == "Return a friendly greeting."
    assert fn_chunk.metadata["start_line"] == 4
    assert fn_chunk.metadata["end_line"] == 7
    assert "# Helper function for greeting" in fn_chunk.page_content
    assert "os" in fn_chunk.metadata["imports"]
    assert "from fastapi import APIRouter, Depends" in fn_chunk.metadata["imports"]

    assert cls_chunk.metadata["symbol_name"] == "RepoService"
    assert cls_chunk.metadata["symbol_type"] == "class"
    assert cls_chunk.metadata["docstring"] == "Service for repository operations."
    assert cls_chunk.metadata["start_line"] == 9
    assert cls_chunk.metadata["end_line"] == 12


def test_python_syntax_error_falls_back_gracefully_to_text_splitter() -> None:
    broken_python = "def broken(:\n    return 1\n\nx = 2\n"
    doc = _make_doc(path="app/broken.py", content=broken_python)

    chunker = CodeChunker(CodeChunkerConfig(chunk_size=1200, chunk_overlap=100))
    chunks, _ = chunker.chunk_document(doc)

    assert len(chunks) == 1
    assert chunks[0].metadata["symbol_type"] == "block"
    assert chunks[0].metadata["start_line"] == 1
    assert chunks[0].metadata["end_line"] == 4


def test_javascript_and_typescript_function_extraction() -> None:
    ts_content = (
        'import { useState } from "react";\n\n'
        "/** Fetch repository data */\n"
        "export async function fetchRepo(owner: string) {\n"
        "  return owner;\n"
        "}\n\n"
        "const formatName = (name: string) => {\n"
        "  return name.trim();\n"
        "};\n"
    )
    doc = _make_doc(
        path="src/api.ts",
        content=ts_content,
        language="TypeScript",
        extension=".ts",
    )
    chunker = CodeChunker(CodeChunkerConfig(chunk_size=1200, chunk_overlap=100))
    chunks, _ = chunker.chunk_document(doc)

    names = [c.metadata.get("symbol_name") for c in chunks]
    assert "fetchRepo" in names
    assert "formatName" in names
    fetch_chunk = next(c for c in chunks if c.metadata.get("symbol_name") == "fetchRepo")
    assert fetch_chunk.metadata["symbol_type"] == "function"
    assert fetch_chunk.metadata["start_line"] == 3
    assert fetch_chunk.metadata["end_line"] == 6
    assert "useState" in fetch_chunk.metadata["imports"]


def test_java_class_and_method_extraction() -> None:
    java_content = (
        "import java.util.List;\n\n"
        "/** Repository controller */\n"
        "public class RepoController {\n"
        "    public String health() {\n"
        '        return "ok";\n'
        "    }\n"
        "}\n"
    )
    doc = _make_doc(
        path="src/RepoController.java",
        content=java_content,
        language="Java",
        extension=".java",
    )
    chunker = CodeChunker(CodeChunkerConfig(chunk_size=1200, chunk_overlap=100))
    chunks, _ = chunker.chunk_document(doc)

    cls_chunk = next(c for c in chunks if c.metadata.get("symbol_name") == "RepoController")
    assert cls_chunk.metadata["symbol_type"] == "class"
    assert cls_chunk.metadata["start_line"] == 3
    assert cls_chunk.metadata["end_line"] == 8
    assert "import java.util.List;" in cls_chunk.metadata["imports"]
