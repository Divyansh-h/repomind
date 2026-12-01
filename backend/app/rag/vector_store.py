import hashlib
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import chromadb
from chromadb.api import ClientAPI
from fastapi import Depends
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.exceptions import BadRequestError, ExternalServiceError, NotFoundError
from app.core.logging import get_logger
from app.rag.embeddings import EmbeddedChunk

logger = get_logger(__name__)

_SAFE_NAME_RE = re.compile(r"[^a-z0-9_-]+")


class VectorUpsertResult(BaseModel):
    """Summary returned after storing embedded chunks in ChromaDB."""

    collection_name: str
    upserted_count: int = Field(..., ge=0)
    deduplicated_count: int = Field(..., ge=0)
    total_collection_count: int = Field(..., ge=0)


class RetrievedChunk(BaseModel):
    """Single similarity-search result from a repository collection."""

    chunk_id: str
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    distance: float | None = None
    score: float | None = None


class CollectionStats(BaseModel):
    """Metadata and count for a repository's ChromaDB collection."""

    collection_name: str
    exists: bool
    document_count: int = Field(..., ge=0)


def build_collection_name(owner: str, repository: str, prefix: str = "repomind") -> str:
    """Build a deterministic, Chroma-safe, isolated collection name for a repository."""
    raw_key = f"{owner.strip().lower()}/{repository.strip().lower()}"
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:8]

    safe_prefix = _SAFE_NAME_RE.sub("_", prefix.lower()).strip("_-") or "repomind"
    safe_owner = _SAFE_NAME_RE.sub("_", owner.lower()).strip("_-") or "owner"
    safe_repo = _SAFE_NAME_RE.sub("_", repository.lower()).strip("_-") or "repo"

    max_slug_len = 63 - len(safe_prefix) - len(digest) - 2
    slug = f"{safe_owner}_{safe_repo}"[:max_slug_len].strip("_-")
    if not slug:
        slug = "repo"
    return f"{safe_prefix}_{slug}_{digest}"


def build_document_id(
    *,
    owner: str,
    repository: str,
    branch: str,
    file_path: str,
    chunk_index: int,
) -> str:
    """Build a deterministic unique document ID for a code chunk."""
    canonical = f"{owner.lower()}/{repository.lower()}:{branch}:{file_path}:{chunk_index}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _sanitize_metadata(metadata: dict[str, Any], *, owner: str, repository: str) -> dict[str, str | int | float | bool]:
    """Ensure all metadata values are Chroma-compatible primitives with repo identity."""
    clean: dict[str, str | int | float | bool] = {}
    for key, value in metadata.items():
        if isinstance(value, (str, int, float, bool)):
            clean[key] = value
        elif value is not None:
            clean[key] = str(value)

    clean.setdefault("owner", owner)
    clean.setdefault("repository", repository)
    clean.setdefault("full_name", f"{owner}/{repository}")
    return clean


class VectorStoreService:
    """Service managing persistent ChromaDB connections and isolated repository collections."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: ClientAPI | None = None,
    ) -> None:
        self._settings = settings
        self._collection_prefix = settings.CHROMA_COLLECTION_NAME
        self._client: ClientAPI | None = client

    def get_client(self) -> ClientAPI:
        """Return or lazily initialize the ChromaDB client."""
        if self._client is not None:
            return self._client

        try:
            if self._settings.CHROMA_HOST:
                self._client = chromadb.HttpClient(
                    host=self._settings.CHROMA_HOST,
                    port=self._settings.CHROMA_PORT,
                )
            else:
                persist_path = Path(self._settings.CHROMA_PERSIST_DIRECTORY)
                persist_path.mkdir(parents=True, exist_ok=True)
                self._client = chromadb.PersistentClient(path=str(persist_path))
        except Exception as exc:
            logger.error(
                "Failed to initialize ChromaDB client",
                extra={"error_type": type(exc).__name__},
            )
            raise ExternalServiceError(
                "Failed to initialize ChromaDB vector store",
                details={"error_type": type(exc).__name__},
            ) from exc

        return self._client

    def get_collection_name(self, owner: str, repository: str) -> str:
        """Return the isolated ChromaDB collection name for a repository."""
        return build_collection_name(owner, repository, prefix=self._collection_prefix)

    def get_or_create_collection(self, owner: str, repository: str):
        """Get or create an isolated ChromaDB collection for a specific repository."""
        client = self.get_client()
        collection_name = self.get_collection_name(owner, repository)
        return client.get_or_create_collection(
            name=collection_name,
            metadata={
                "owner": owner,
                "repository": repository,
                "full_name": f"{owner}/{repository}",
                "hnsw:space": "cosine",
            },
        )

    def upsert_chunks(
        self,
        *,
        owner: str,
        repository: str,
        chunks: Sequence[EmbeddedChunk],
    ) -> VectorUpsertResult:
        """Store embedded chunks in the repository's collection, preventing duplicates."""
        collection = self.get_or_create_collection(owner, repository)

        if not chunks:
            return VectorUpsertResult(
                collection_name=collection.name,
                upserted_count=0,
                deduplicated_count=0,
                total_collection_count=collection.count(),
            )

        deduped_ids: list[str] = []
        deduped_embeddings: list[list[float]] = []
        deduped_documents: list[str] = []
        deduped_metadatas: list[dict[str, str | int | float | bool]] = []
        seen_ids: set[str] = set()
        deduplicated_count = 0

        for idx, item in enumerate(chunks):
            meta = item.document.metadata or {}
            doc_id = build_document_id(
                owner=owner,
                repository=repository,
                branch=str(meta.get("branch") or "default"),
                file_path=str(meta.get("file_path") or "unknown"),
                chunk_index=int(meta.get("chunk_index", idx)),
            )
            if doc_id in seen_ids:
                deduplicated_count += 1
                continue
            seen_ids.add(doc_id)

            deduped_ids.append(doc_id)
            deduped_embeddings.append(item.embedding)
            deduped_documents.append(item.document.page_content)
            deduped_metadatas.append(
                _sanitize_metadata(meta, owner=owner, repository=repository)
            )

        collection.upsert(
            ids=deduped_ids,
            embeddings=deduped_embeddings,
            documents=deduped_documents,
            metadatas=deduped_metadatas,
        )

        total_count = collection.count()
        logger.info(
            "Upserted chunks into ChromaDB collection",
            extra={
                "collection_name": collection.name,
                "upserted_count": len(deduped_ids),
                "deduplicated_count": deduplicated_count,
                "total_collection_count": total_count,
            },
        )

        return VectorUpsertResult(
            collection_name=collection.name,
            upserted_count=len(deduped_ids),
            deduplicated_count=deduplicated_count,
            total_collection_count=total_count,
        )

    def query_repository(
        self,
        *,
        owner: str,
        repository: str,
        query_embedding: Sequence[float],
        top_k: int = 5,
        where: dict[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        """Retrieve top-k similar chunks from a repository's isolated collection."""
        if not query_embedding:
            raise BadRequestError("Query embedding cannot be empty")
        if top_k < 1:
            raise BadRequestError("top_k must be at least 1")

        client = self.get_client()
        collection_name = self.get_collection_name(owner, repository)

        try:
            collection = client.get_collection(name=collection_name)
        except Exception as exc:
            raise NotFoundError(
                f"No indexed vector collection found for '{owner}/{repository}'",
                details={"owner": owner, "repository": repository, "collection_name": collection_name},
            ) from exc

        doc_count = collection.count()
        if doc_count == 0:
            return []

        n_results = min(top_k, doc_count)
        query_kwargs: dict[str, Any] = {
            "query_embeddings": [[float(v) for v in query_embedding]],
            "n_results": n_results,
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            query_kwargs["where"] = where

        raw = collection.query(**query_kwargs)
        ids = (raw.get("ids") or [[]])[0]
        documents = (raw.get("documents") or [[]])[0]
        metadatas = (raw.get("metadatas") or [[]])[0]
        distances = (raw.get("distances") or [[]])[0]

        results: list[RetrievedChunk] = []
        for idx, chunk_id in enumerate(ids):
            dist = float(distances[idx]) if idx < len(distances) and distances[idx] is not None else None
            score = round(1.0 - dist, 6) if dist is not None else None
            results.append(
                RetrievedChunk(
                    chunk_id=chunk_id,
                    content=documents[idx] if idx < len(documents) else "",
                    metadata=metadatas[idx] if idx < len(metadatas) and metadatas[idx] else {},
                    distance=dist,
                    score=score,
                )
            )
        return results

    def get_collection_documents(
        self,
        *,
        owner: str,
        repository: str,
        where: dict[str, Any] | None = None,
    ) -> list[RetrievedChunk]:
        """Fetch stored chunks and metadata from a repository collection for keyword/identifier search."""
        client = self.get_client()
        collection_name = self.get_collection_name(owner, repository)

        try:
            collection = client.get_collection(name=collection_name)
        except Exception as exc:
            raise NotFoundError(
                f"No indexed vector collection found for '{owner}/{repository}'",
                details={"owner": owner, "repository": repository, "collection_name": collection_name},
            ) from exc

        if collection.count() == 0:
            return []

        get_kwargs: dict[str, Any] = {"include": ["documents", "metadatas"]}
        if where:
            get_kwargs["where"] = where

        raw = collection.get(**get_kwargs)
        ids = raw.get("ids") or []
        documents = raw.get("documents") or []
        metadatas = raw.get("metadatas") or []

        return [
            RetrievedChunk(
                chunk_id=chunk_id,
                content=documents[idx] if idx < len(documents) else "",
                metadata=metadatas[idx] if idx < len(metadatas) and metadatas[idx] else {},
            )
            for idx, chunk_id in enumerate(ids)
        ]

    def get_collection_stats(self, owner: str, repository: str) -> CollectionStats:
        """Return existence and document count for a repository's collection."""
        client = self.get_client()
        collection_name = self.get_collection_name(owner, repository)
        try:
            collection = client.get_collection(name=collection_name)
            return CollectionStats(
                collection_name=collection_name,
                exists=True,
                document_count=collection.count(),
            )
        except Exception:
            return CollectionStats(
                collection_name=collection_name,
                exists=False,
                document_count=0,
            )

    def delete_collection(self, owner: str, repository: str) -> bool:
        """Delete a repository's ChromaDB collection. Returns True if deleted, False if absent."""
        client = self.get_client()
        collection_name = self.get_collection_name(owner, repository)
        existing_names = {col.name for col in client.list_collections()}
        if collection_name not in existing_names:
            return False

        client.delete_collection(name=collection_name)
        logger.info(
            "Deleted ChromaDB collection",
            extra={"collection_name": collection_name, "owner": owner, "repository": repository},
        )
        return True


def get_vector_store_service(
    settings: Settings = Depends(get_settings),
) -> VectorStoreService:
    """FastAPI dependency returning a configured VectorStoreService."""
    return VectorStoreService(settings=settings)
