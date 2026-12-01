import asyncio
import time
from datetime import datetime, timezone

from fastapi import Depends

from app.core.cache import RedisCacheService, get_cache_service
from app.core.exceptions import ConfigurationError
from app.core.logging import get_logger
from app.rag.chunker import CodeChunker, get_code_chunker
from app.rag.embeddings import EmbeddingService, get_embedding_service
from app.rag.vector_store import VectorStoreService, get_vector_store_service
from app.schemas.repository import (
    FileFilterResult,
    IngestionStageProgress,
    LoadedRepository,
    RAGIndexingStats,
    RepositoryAnalyzeData,
    RepositoryIndexData,
    RepositoryIngestionSummary,
    RepositoryMetadata,
    RepositoryStructureSummary,
    RepositoryTreeData,
    ValidatedRepositoryData,
)
from app.services.file_filter import FileFilter, get_file_filter
from app.services.github_service import GitHubService, get_github_service
from app.services.repository_loader import RepositoryLoader, get_repository_loader
from app.services.repository_validator import RepositoryValidator, get_repository_validator

logger = get_logger(__name__)


class RepositoryIngestionService:
    """Coordinates repository extraction (Phase 1) and RAG indexing (Phase 2)."""

    def __init__(
        self,
        *,
        validator: RepositoryValidator,
        github_service: GitHubService,
        file_filter: FileFilter,
        loader: RepositoryLoader,
        code_chunker: CodeChunker | None = None,
        embedding_service: EmbeddingService | None = None,
        vector_store: VectorStoreService | None = None,
        cache_service: RedisCacheService | None = None,
    ) -> None:
        self._validator = validator
        self._github = github_service
        self._file_filter = file_filter
        self._loader = loader
        self._chunker = code_chunker
        self._embeddings = embedding_service
        self._vector_store = vector_store
        self._cache_service = cache_service

    async def ingest_repository(self, github_url: str) -> RepositoryAnalyzeData:
        """Execute Phase 1 repository extraction and return structured metadata/stats."""
        start_time = time.perf_counter()
        validated, metadata, tree, filter_result, loaded_repo, _ = await self._extract_repository(
            github_url
        )

        total_duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        total_files = tree.total_files + tree.excluded_count
        processed_files = loaded_repo.stats.loaded_count
        skipped_files = (
            tree.excluded_count
            + filter_result.stats.excluded_count
            + loaded_repo.stats.skipped_count
        )
        is_partial = (
            tree.truncated
            or filter_result.stats.limit_reached
            or loaded_repo.stats.failed_count > 0
        )
        ingestion_status = "partial" if is_partial else "completed"

        structure = RepositoryStructureSummary(
            default_branch=metadata.default_branch,
            total_directories=tree.total_directories,
            directories=[d.path for d in tree.directories],
            important_files=tree.important_files,
            processed_file_paths=[doc.path for doc in loaded_repo.documents],
            tree_truncated=tree.truncated,
        )

        statistics = RepositoryIngestionSummary(
            total_files=total_files,
            eligible_files=filter_result.stats.included_count,
            processed_files=processed_files,
            skipped_files=skipped_files,
            failed_files=loaded_repo.stats.failed_count,
            total_bytes_loaded=loaded_repo.stats.total_bytes_loaded,
            duration_ms=total_duration_ms,
            filter_stats=filter_result.stats,
            loader_stats=loaded_repo.stats,
        )

        logger.info(
            "Repository extraction completed",
            extra={
                "owner": validated.owner,
                "repository": validated.repository,
                "status": ingestion_status,
                "total_files": total_files,
                "processed_files": processed_files,
                "skipped_files": skipped_files,
                "duration_ms": total_duration_ms,
            },
        )

        return RepositoryAnalyzeData(
            status=ingestion_status,
            normalized_url=validated.normalized_url,
            metadata=metadata,
            total_files=total_files,
            processed_files=processed_files,
            skipped_files=skipped_files,
            languages=metadata.languages or tree.languages,
            structure=structure,
            statistics=statistics,
        )

    async def index_loaded_repository(
        self,
        loaded_repo: LoadedRepository,
        *,
        reindex: bool = False,
    ) -> tuple[RAGIndexingStats, list[IngestionStageProgress], bool]:
        """Chunk, embed, and store an already-extracted LoadedRepository in ChromaDB."""
        if self._chunker is None or self._embeddings is None or self._vector_store is None:
            raise ConfigurationError(
                "RAG indexing components (chunker, embedding_service, vector_store) are required"
            )

        progress: list[IngestionStageProgress] = []
        owner = loaded_repo.owner
        repo = loaded_repo.repository

        if reindex:
            self._vector_store.delete_collection(owner, repo)

        if not loaded_repo.documents:
            collection_name = self._vector_store.get_collection_name(owner, repo)
            progress.append(IngestionStageProgress(stage="chunking", status="skipped", duration_ms=0.0))
            progress.append(IngestionStageProgress(stage="embedding", status="skipped", duration_ms=0.0))
            progress.append(IngestionStageProgress(stage="indexing", status="skipped", duration_ms=0.0))
            return (
                RAGIndexingStats(
                    chunked_files=0,
                    skipped_empty_files=0,
                    truncated_files=0,
                    total_chunks=0,
                    embedded_chunks=0,
                    skipped_empty_chunks=0,
                    embedding_dimension=0,
                    collection_name=collection_name,
                    upserted_vectors=0,
                    deduplicated_vectors=0,
                    total_collection_vectors=self._vector_store.get_collection_stats(
                        owner, repo
                    ).document_count,
                ),
                progress,
                False,
            )

        # 1. Code Chunking
        chunk_start = time.perf_counter()
        chunk_result = self._chunker.chunk_documents(loaded_repo.documents)
        chunk_ms = round((time.perf_counter() - chunk_start) * 1000, 2)
        progress.append(
            IngestionStageProgress(
                stage="chunking",
                status="partial" if chunk_result.stats.truncated_files > 0 else "completed",
                duration_ms=chunk_ms,
            )
        )

        # 2. Embedding Generation
        embed_start = time.perf_counter()
        embed_result = await self._embeddings.embed_documents(chunk_result.chunks)
        embed_ms = round((time.perf_counter() - embed_start) * 1000, 2)
        progress.append(
            IngestionStageProgress(
                stage="embedding",
                status="completed" if embed_result.items else "skipped",
                duration_ms=embed_ms,
            )
        )

        # 3. ChromaDB Storage
        index_start = time.perf_counter()
        upsert_result = self._vector_store.upsert_chunks(
            owner=owner,
            repository=repo,
            chunks=embed_result.items,
        )
        index_ms = round((time.perf_counter() - index_start) * 1000, 2)
        progress.append(
            IngestionStageProgress(
                stage="indexing",
                status="completed" if upsert_result.upserted_count > 0 else "skipped",
                duration_ms=index_ms,
            )
        )

        stats = RAGIndexingStats(
            chunked_files=chunk_result.stats.chunked_files,
            skipped_empty_files=chunk_result.stats.skipped_empty_files,
            truncated_files=chunk_result.stats.truncated_files,
            total_chunks=chunk_result.stats.total_chunks,
            embedded_chunks=embed_result.stats.embedded_count,
            skipped_empty_chunks=embed_result.stats.skipped_empty_count,
            embedding_dimension=embed_result.stats.dimension,
            collection_name=upsert_result.collection_name,
            upserted_vectors=upsert_result.upserted_count,
            deduplicated_vectors=upsert_result.deduplicated_count,
            total_collection_vectors=upsert_result.total_collection_count,
        )
        had_partial_rag = chunk_result.stats.truncated_files > 0
        return stats, progress, had_partial_rag

    async def ingest_and_index(
        self,
        github_url: str,
        *,
        reindex: bool = False,
    ) -> RepositoryIndexData:
        """Execute the full Phase 1 + Phase 2 RAG ingestion pipeline."""
        start_time = time.perf_counter()
        (
            validated,
            metadata,
            tree,
            filter_result,
            loaded_repo,
            extraction_progress,
        ) = await self._extract_repository(github_url)

        rag_stats, rag_progress, had_partial_rag = await self.index_loaded_repository(
            loaded_repo,
            reindex=reindex,
        )

        total_duration_ms = round((time.perf_counter() - start_time) * 1000, 2)
        total_files = tree.total_files + tree.excluded_count
        processed_files = loaded_repo.stats.loaded_count
        skipped_files = (
            tree.excluded_count
            + filter_result.stats.excluded_count
            + loaded_repo.stats.skipped_count
        )

        if processed_files == 0 or rag_stats.embedded_chunks == 0:
            status = "empty" if loaded_repo.stats.failed_count == 0 else "partial"
        elif (
            tree.truncated
            or filter_result.stats.limit_reached
            or loaded_repo.stats.failed_count > 0
            or had_partial_rag
        ):
            status = "partial"
        else:
            status = "completed"

        all_progress = extraction_progress + rag_progress

        if self._cache_service is not None:
            self._cache_service.invalidate_repository(validated.owner, validated.repository)

        logger.info(
            "Full RAG repository ingestion completed",
            extra={
                "owner": validated.owner,
                "repository": validated.repository,
                "status": status,
                "reindexed": reindex,
                "collection_name": rag_stats.collection_name,
                "indexed_vectors": rag_stats.upserted_vectors,
                "duration_ms": total_duration_ms,
            },
        )

        return RepositoryIndexData(
            status=status,
            reindexed=reindex,
            normalized_url=validated.normalized_url,
            metadata=metadata,
            collection_name=rag_stats.collection_name,
            total_files=total_files,
            processed_files=processed_files,
            skipped_files=skipped_files,
            total_chunks=rag_stats.total_chunks,
            indexed_vectors=rag_stats.upserted_vectors,
            languages=metadata.languages or tree.languages,
            progress=all_progress,
            rag_stats=rag_stats,
            duration_ms=total_duration_ms,
            completed_at=datetime.now(timezone.utc),
        )

    async def _extract_repository(
        self, github_url: str
    ) -> tuple[
        ValidatedRepositoryData,
        RepositoryMetadata,
        RepositoryTreeData,
        FileFilterResult,
        LoadedRepository,
        list[IngestionStageProgress],
    ]:
        progress: list[IngestionStageProgress] = []

        t0 = time.perf_counter()
        validated = self._validator.validate(github_url)
        progress.append(
            IngestionStageProgress(
                stage="validation",
                status="completed",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
            )
        )

        t1 = time.perf_counter()
        metadata, tree = await asyncio.gather(
            self._github.get_repository_metadata(validated.owner, validated.repository),
            self._github.get_repository_tree(validated.owner, validated.repository),
        )
        progress.append(
            IngestionStageProgress(
                stage="extraction",
                status="partial" if tree.truncated else "completed",
                duration_ms=round((time.perf_counter() - t1) * 1000, 2),
            )
        )

        t2 = time.perf_counter()
        filter_result = self._file_filter.filter_files(tree.files)
        progress.append(
            IngestionStageProgress(
                stage="filtering",
                status="partial" if filter_result.stats.limit_reached else "completed",
                duration_ms=round((time.perf_counter() - t2) * 1000, 2),
            )
        )

        t3 = time.perf_counter()
        loaded_repo = await self._loader.load_files(
            owner=validated.owner,
            repo=validated.repository,
            branch=metadata.default_branch,
            files=filter_result.files,
        )
        progress.append(
            IngestionStageProgress(
                stage="downloading",
                status="partial" if loaded_repo.stats.failed_count > 0 else "completed",
                duration_ms=round((time.perf_counter() - t3) * 1000, 2),
            )
        )

        return validated, metadata, tree, filter_result, loaded_repo, progress


def get_repository_ingestion_service(
    validator: RepositoryValidator = Depends(get_repository_validator),
    github_service: GitHubService = Depends(get_github_service),
    file_filter: FileFilter = Depends(get_file_filter),
    loader: RepositoryLoader = Depends(get_repository_loader),
    code_chunker: CodeChunker = Depends(get_code_chunker),
    embedding_service: EmbeddingService = Depends(get_embedding_service),
    vector_store: VectorStoreService = Depends(get_vector_store_service),
    cache_service: RedisCacheService = Depends(get_cache_service),
) -> RepositoryIngestionService:
    """FastAPI dependency returning a configured RepositoryIngestionService."""
    return RepositoryIngestionService(
        validator=validator,
        github_service=github_service,
        file_filter=file_filter,
        loader=loader,
        code_chunker=code_chunker,
        embedding_service=embedding_service,
        vector_store=vector_store,
        cache_service=cache_service,
    )
