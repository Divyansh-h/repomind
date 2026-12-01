from collections.abc import Sequence

from fastapi import Depends
from langchain_core.documents import Document
from langchain_text_splitters import Language, RecursiveCharacterTextSplitter
from pydantic import BaseModel, Field, model_validator

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.rag.structure_parser import CodeSegment, parse_code_structure
from app.schemas.repository import LoadedDocument

logger = get_logger(__name__)

_LANGUAGE_MAP: dict[str, Language] = {
    "python": Language.PYTHON,
    "javascript": Language.JS,
    "js": Language.JS,
    "typescript": Language.TS,
    "ts": Language.TS,
    "java": Language.JAVA,
    "go": Language.GO,
    "c++": Language.CPP,
    "cpp": Language.CPP,
    "c": Language.C,
    "rust": Language.RUST,
    "ruby": Language.RUBY,
    "php": Language.PHP,
    "c#": Language.CSHARP,
    "csharp": Language.CSHARP,
    "kotlin": Language.KOTLIN,
    "swift": Language.SWIFT,
    "scala": Language.SCALA,
    "html": Language.HTML,
    "markdown": Language.MARKDOWN,
    "md": Language.MARKDOWN,
}

_EXTENSION_FALLBACK_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".go": "go",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".hpp": "cpp",
    ".c": "c",
    ".h": "c",
    ".rs": "rust",
    ".rb": "ruby",
    ".php": "php",
    ".cs": "csharp",
    ".kt": "kotlin",
    ".swift": "swift",
    ".scala": "scala",
    ".html": "html",
    ".htm": "html",
    ".md": "markdown",
    ".mdx": "markdown",
}


class CodeChunkerConfig(BaseModel):
    """Configuration for code-aware document chunking."""

    chunk_size: int = Field(default=1200, ge=100, le=20000)
    chunk_overlap: int = Field(default=200, ge=0, le=5000)
    max_chunks_per_file: int = Field(default=200, ge=1, le=5000)

    @model_validator(mode="after")
    def _validate_overlap(self) -> "CodeChunkerConfig":
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be strictly less than chunk_size")
        return self


class ChunkingStats(BaseModel):
    """Statistics summarizing a code chunking pass."""

    total_files: int = Field(..., ge=0)
    chunked_files: int = Field(..., ge=0)
    skipped_empty_files: int = Field(..., ge=0)
    truncated_files: int = Field(..., ge=0)
    total_chunks: int = Field(..., ge=0)


class ChunkingResult(BaseModel):
    """Container holding LangChain Document chunks and chunking statistics."""

    chunks: list[Document] = Field(default_factory=list)
    stats: ChunkingStats


class CodeChunker:
    """Code-aware document chunker built on LangChain RecursiveCharacterTextSplitter."""

    def __init__(self, config: CodeChunkerConfig | None = None) -> None:
        self._config = config or CodeChunkerConfig()
        self._splitter_cache: dict[Language | None, RecursiveCharacterTextSplitter] = {}

    @classmethod
    def from_settings(cls, settings: Settings) -> "CodeChunker":
        """Create a CodeChunker configured from application Settings."""
        return cls(
            CodeChunkerConfig(
                chunk_size=settings.CHUNK_SIZE,
                chunk_overlap=settings.CHUNK_OVERLAP,
                max_chunks_per_file=settings.CHUNK_MAX_CHUNKS_PER_FILE,
            )
        )

    def chunk_document(self, document: LoadedDocument) -> tuple[list[Document], bool]:
        """Split a single LoadedDocument into code-aware LangChain Document chunks.

        Uses AST/structural parsing for Python, JS/TS, and Java, with safe fallback
        to RecursiveCharacterTextSplitter for syntax errors or unsupported languages.
        Returns a tuple of (chunks, was_truncated).
        """
        if not document.content or not document.content.strip():
            return [], False

        normalized_lang = self._resolve_language_name(document)
        splitter = self._get_splitter(normalized_lang)
        parsed = parse_code_structure(document.content, normalized_lang)

        if parsed is not None and parsed.segments:
            imports_summary = ", ".join(parsed.imports)
            chunk_entries = self._split_structured_segments(
                segments=parsed.segments,
                splitter=splitter,
                imports_summary=imports_summary,
            )
        else:
            chunk_entries = self._split_plain_text(
                content=document.content,
                splitter=splitter,
            )

        was_truncated = False
        if len(chunk_entries) > self._config.max_chunks_per_file:
            chunk_entries = chunk_entries[: self._config.max_chunks_per_file]
            was_truncated = True
            logger.warning(
                "File chunk count exceeded max_chunks_per_file; truncating",
                extra={
                    "owner": document.owner,
                    "repository": document.repository,
                    "file_path": document.path,
                    "max_chunks_per_file": self._config.max_chunks_per_file,
                },
            )

        total_chunks = len(chunk_entries)
        chunks: list[Document] = []
        for idx, entry in enumerate(chunk_entries):
            metadata: dict[str, str | int | bool] = {
                "owner": document.owner,
                "repository": document.repository,
                "full_name": f"{document.owner}/{document.repository}",
                "file_path": document.path,
                "language": normalized_lang,
                "chunk_index": idx,
                "total_chunks": total_chunks,
                "branch": document.branch,
                "extension": document.extension or "",
                "start_line": entry["start_line"],
                "end_line": entry["end_line"],
                "symbol_type": entry["symbol_type"],
            }
            if entry["symbol_name"]:
                metadata["symbol_name"] = entry["symbol_name"]
            if entry["docstring"]:
                metadata["docstring"] = entry["docstring"]
            if entry["imports"]:
                metadata["imports"] = entry["imports"]

            chunks.append(Document(page_content=entry["content"], metadata=metadata))

        return chunks, was_truncated

    def _split_structured_segments(
        self,
        *,
        segments: list[CodeSegment],
        splitter: RecursiveCharacterTextSplitter,
        imports_summary: str,
    ) -> list[dict]:
        entries: list[dict] = []
        for seg in segments:
            if len(seg.content) <= self._config.chunk_size:
                entries.append(
                    {
                        "content": seg.content,
                        "start_line": seg.start_line,
                        "end_line": seg.end_line,
                        "symbol_name": seg.symbol_name,
                        "symbol_type": seg.symbol_type,
                        "docstring": seg.docstring,
                        "imports": imports_summary,
                    }
                )
            else:
                sub_texts = splitter.split_text(seg.content)
                for sub_text, start_line, end_line in self._compute_line_ranges(
                    seg.content, sub_texts, base_line=seg.start_line
                ):
                    entries.append(
                        {
                            "content": sub_text,
                            "start_line": start_line,
                            "end_line": end_line,
                            "symbol_name": seg.symbol_name,
                            "symbol_type": seg.symbol_type,
                            "docstring": seg.docstring,
                            "imports": imports_summary,
                        }
                    )
        return entries

    def _split_plain_text(
        self,
        *,
        content: str,
        splitter: RecursiveCharacterTextSplitter,
    ) -> list[dict]:
        raw_texts = splitter.split_text(content)
        return [
            {
                "content": text,
                "start_line": start_line,
                "end_line": end_line,
                "symbol_name": None,
                "symbol_type": "block",
                "docstring": None,
                "imports": "",
            }
            for text, start_line, end_line in self._compute_line_ranges(
                content, raw_texts, base_line=1
            )
        ]

    @staticmethod
    def _compute_line_ranges(
        source: str,
        chunks: list[str],
        *,
        base_line: int,
    ) -> list[tuple[str, int, int]]:
        results: list[tuple[str, int, int]] = []
        search_from = 0
        for chunk in chunks:
            pos = source.find(chunk, search_from)
            if pos == -1:
                pos = source.find(chunk)
            if pos == -1:
                line_count = max(1, chunk.count("\n") + 1)
                results.append((chunk, base_line, base_line + line_count - 1))
                continue
            start_line = base_line + source[:pos].count("\n")
            end_line = start_line + chunk.count("\n")
            search_from = pos + 1
            results.append((chunk, start_line, end_line))
        return results

    def chunk_documents(self, documents: Sequence[LoadedDocument]) -> ChunkingResult:
        """Split a sequence of LoadedDocuments into chunks and return ChunkingResult."""
        all_chunks: list[Document] = []
        chunked_files = 0
        skipped_empty_files = 0
        truncated_files = 0

        for doc in documents:
            file_chunks, was_truncated = self.chunk_document(doc)
            if not file_chunks:
                skipped_empty_files += 1
                continue
            chunked_files += 1
            if was_truncated:
                truncated_files += 1
            all_chunks.extend(file_chunks)

        stats = ChunkingStats(
            total_files=len(documents),
            chunked_files=chunked_files,
            skipped_empty_files=skipped_empty_files,
            truncated_files=truncated_files,
            total_chunks=len(all_chunks),
        )

        logger.info(
            "Completed code chunking",
            extra={
                "total_files": stats.total_files,
                "chunked_files": stats.chunked_files,
                "skipped_empty_files": stats.skipped_empty_files,
                "total_chunks": stats.total_chunks,
            },
        )
        return ChunkingResult(chunks=all_chunks, stats=stats)

    def _resolve_language_name(self, document: LoadedDocument) -> str:
        if document.language:
            return document.language.strip().lower()
        if document.extension:
            ext_lang = _EXTENSION_FALLBACK_LANGUAGE.get(document.extension.lower())
            if ext_lang:
                return ext_lang
        return "text"

    def _get_splitter(self, language_name: str) -> RecursiveCharacterTextSplitter:
        lc_language = _LANGUAGE_MAP.get(language_name)
        if lc_language in self._splitter_cache:
            return self._splitter_cache[lc_language]

        if lc_language is not None:
            splitter = RecursiveCharacterTextSplitter.from_language(
                language=lc_language,
                chunk_size=self._config.chunk_size,
                chunk_overlap=self._config.chunk_overlap,
            )
        else:
            splitter = RecursiveCharacterTextSplitter(
                chunk_size=self._config.chunk_size,
                chunk_overlap=self._config.chunk_overlap,
                separators=["\n\n", "\n", " ", ""],
            )

        self._splitter_cache[lc_language] = splitter
        return splitter


def get_code_chunker(settings: Settings = Depends(get_settings)) -> CodeChunker:
    """FastAPI dependency returning a CodeChunker configured from Settings."""
    return CodeChunker.from_settings(settings)
