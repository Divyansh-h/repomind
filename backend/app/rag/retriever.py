from typing import Any, Literal

from fastapi import Depends
from langchain_core.documents import Document
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.exceptions import BadRequestError
from app.core.logging import get_logger
from app.rag.embeddings import EmbeddingService, get_embedding_service
from app.rag.hybrid_search import HybridSearchRanker
from app.rag.vector_store import RetrievedChunk, VectorStoreService, get_vector_store_service

logger = get_logger(__name__)


class RetrievedCodeMatch(BaseModel):
    """Structured code chunk match returned by semantic or hybrid retrieval."""

    chunk_id: str
    content: str
    file_path: str
    language: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    symbol_name: str | None = None
    symbol_type: str | None = None
    distance: float | None = None
    score: float | None = None
    hybrid_score: float | None = None
    matched_identifiers: list[str] = Field(default_factory=list)
    match_sources: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_document(self) -> Document:
        """Convert this match into a LangChain Document with similarity metadata."""
        doc_metadata = dict(self.metadata)
        if self.score is not None:
            doc_metadata["score"] = self.score
        if self.distance is not None:
            doc_metadata["distance"] = self.distance
        if self.hybrid_score is not None:
            doc_metadata["hybrid_score"] = self.hybrid_score
        return Document(page_content=self.content, metadata=doc_metadata)


class RetrievalResult(BaseModel):
    """Structured response for a code retrieval query."""

    query: str
    owner: str
    repository: str
    mode: Literal["hybrid", "semantic"] = "hybrid"
    top_k: int = Field(..., ge=1)
    language_filter: str | None = None
    file_path_filter: str | None = None
    total_results: int = Field(..., ge=0)
    results: list[RetrievedCodeMatch] = Field(default_factory=list)

    def to_documents(self) -> list[Document]:
        """Convert all retrieved matches to LangChain Documents."""
        return [match.to_document() for match in self.results]


class CodeRetriever:
    """Hybrid (semantic + keyword + exact identifier) code retriever on ChromaDB."""

    def __init__(
        self,
        *,
        embedding_service: EmbeddingService,
        vector_store: VectorStoreService,
        default_top_k: int = 5,
        hybrid_ranker: HybridSearchRanker | None = None,
    ) -> None:
        self._embeddings = embedding_service
        self._vector_store = vector_store
        self._default_top_k = default_top_k
        self._hybrid_ranker = hybrid_ranker or HybridSearchRanker()

    async def retrieve(
        self,
        *,
        owner: str,
        repository: str,
        question: str,
        top_k: int | None = None,
        language: str | None = None,
        file_path: str | None = None,
        mode: Literal["hybrid", "semantic"] = "hybrid",
    ) -> RetrievalResult:
        """Retrieve top-k relevant code chunks using hybrid or pure semantic search."""
        cleaned_question = question.strip()
        if not cleaned_question:
            raise BadRequestError(
                "Retrieval question cannot be empty",
                details={"reason": "empty_question"},
            )

        effective_top_k = self._default_top_k if top_k is None else top_k
        if effective_top_k < 1:
            raise BadRequestError(
                "top_k must be at least 1",
                details={"top_k": effective_top_k},
            )

        normalized_language = (
            language.strip().lower() if language and language.strip() else None
        )
        normalized_file_path = (
            file_path.strip().lstrip("/") if file_path and file_path.strip() else None
        )

        query_embedding = await self._embeddings.embed_query(cleaned_question)
        where_filter = self._build_where_filter(
            language=normalized_language,
            file_path=normalized_file_path,
        )

        semantic_fetch_k = (
            max(effective_top_k * 2, 10) if mode == "hybrid" else effective_top_k
        )
        semantic_chunks = self._vector_store.query_repository(
            owner=owner,
            repository=repository,
            query_embedding=query_embedding,
            top_k=semantic_fetch_k,
            where=where_filter,
        )

        if mode == "semantic":
            matches = [
                self._to_code_match(chunk, match_sources=["semantic"])
                for chunk in semantic_chunks[:effective_top_k]
            ]
        else:
            get_docs_fn = getattr(self._vector_store, "get_collection_documents", None)
            corpus_chunks = (
                get_docs_fn(owner=owner, repository=repository, where=where_filter)
                if callable(get_docs_fn)
                else []
            )
            fused = self._hybrid_ranker.fuse_and_deduplicate(
                query=cleaned_question,
                semantic_chunks=semantic_chunks,
                corpus_chunks=corpus_chunks,
                top_k=effective_top_k,
            )
            matches = [
                self._to_code_match(
                    item.chunk,
                    hybrid_score=item.hybrid_score,
                    matched_identifiers=item.matched_identifiers,
                    match_sources=item.match_sources,
                )
                for item in fused
            ]

        logger.info(
            "Code retrieval completed",
            extra={
                "owner": owner,
                "repository": repository,
                "mode": mode,
                "top_k": effective_top_k,
                "language_filter": normalized_language,
                "file_path_filter": normalized_file_path,
                "result_count": len(matches),
            },
        )

        return RetrievalResult(
            query=cleaned_question,
            owner=owner,
            repository=repository,
            mode=mode,
            top_k=effective_top_k,
            language_filter=normalized_language,
            file_path_filter=normalized_file_path,
            total_results=len(matches),
            results=matches,
        )

    @staticmethod
    def _build_where_filter(
        *,
        language: str | None,
        file_path: str | None,
    ) -> dict[str, Any] | None:
        clauses: list[dict[str, str]] = []
        if language:
            clauses.append({"language": language})
        if file_path:
            clauses.append({"file_path": file_path})

        if not clauses:
            return None
        if len(clauses) == 1:
            return clauses[0]
        return {"$and": clauses}

    @staticmethod
    def _to_code_match(
        chunk: RetrievedChunk,
        *,
        hybrid_score: float | None = None,
        matched_identifiers: list[str] | None = None,
        match_sources: list[str] | None = None,
    ) -> RetrievedCodeMatch:
        meta = chunk.metadata or {}
        return RetrievedCodeMatch(
            chunk_id=chunk.chunk_id,
            content=chunk.content,
            file_path=str(meta.get("file_path") or ""),
            language=meta.get("language"),
            start_line=meta.get("start_line"),
            end_line=meta.get("end_line"),
            symbol_name=meta.get("symbol_name"),
            symbol_type=meta.get("symbol_type"),
            distance=chunk.distance,
            score=chunk.score,
            hybrid_score=hybrid_score,
            matched_identifiers=matched_identifiers or [],
            match_sources=match_sources or [],
            metadata=meta,
        )


def get_code_retriever(
    embedding_service: EmbeddingService = Depends(get_embedding_service),
    vector_store: VectorStoreService = Depends(get_vector_store_service),
    settings: Settings = Depends(get_settings),
) -> CodeRetriever:
    """FastAPI dependency returning a configured CodeRetriever."""
    return CodeRetriever(
        embedding_service=embedding_service,
        vector_store=vector_store,
        default_top_k=settings.RETRIEVAL_TOP_K,
    )
