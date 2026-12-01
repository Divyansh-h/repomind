from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from app.schemas.jobs import IngestJobRequest, IngestionJobStatusData
from app.services.background_jobs import (
    BackgroundIngestionManager,
    get_background_ingestion_manager,
)

from app.agents.architecture import (
    ArchitectureAnalysisReport,
    ArchitectureAnalyzer,
    get_architecture_analyzer,
)
from app.agents.bug_analysis import (
    BugAnalysisReport,
    BugAnalyzer,
    get_bug_analyzer,
)
from app.agents.dependency_analysis import (
    DependencyAnalysisReport,
    DependencyAnalyzer,
    get_dependency_analyzer,
)
from app.agents.documentation import (
    DocumentationGenerator,
    DocumentationReport,
    get_documentation_generator,
)
from app.core.cache import RedisCacheService, build_repo_cache_key, get_cache_service
from app.core.config import Settings, get_settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.security import validate_repo_file_path
from app.rag.vector_store import VectorStoreService, get_vector_store_service
from app.schemas.common import APIResponse, ErrorResponse
from app.schemas.repository import (
    LoadedDocument,
    RepositoryAnalyzeData,
    RepositoryAnalyzeRequest,
    RepositoryIndexData,
    RepositoryIndexRequest,
    RepositoryMetadata,
    RepositoryTreeData,
    RepositoryValidateRequest,
    ValidatedRepositoryData,
)
from app.services.github_service import GitHubService, get_github_service
from app.services.repository_ingestion import (
    RepositoryIngestionService,
    get_repository_ingestion_service,
)
from app.services.repository_loader import RepositoryLoader, get_repository_loader
from app.services.repository_validator import RepositoryValidator, get_repository_validator

router = APIRouter(prefix="/repositories", tags=["Repositories"])


@router.post(
    "/validate",
    response_model=APIResponse[ValidatedRepositoryData],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid or unsupported GitHub repository URL"},
        422: {"model": ErrorResponse, "description": "Request payload validation failed"},
    },
    summary="Validate GitHub Repository URL",
    description=(
        "Validate and normalize a GitHub repository URL, extracting the owner and repository name "
        "without making external GitHub API calls."
    ),
)
async def validate_repository_url(
    payload: RepositoryValidateRequest,
    validator: RepositoryValidator = Depends(get_repository_validator),
) -> APIResponse[ValidatedRepositoryData]:
    """Validate and normalize a submitted GitHub repository URL."""
    validated = validator.validate(payload.url)
    return APIResponse(
        message="Repository URL is valid",
        data=validated,
    )


@router.post(
    "/analyze",
    response_model=APIResponse[RepositoryAnalyzeData],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid or unsupported GitHub repository URL"},
        401: {"model": ErrorResponse, "description": "GitHub authentication failed"},
        403: {"model": ErrorResponse, "description": "Access to repository is forbidden"},
        404: {"model": ErrorResponse, "description": "GitHub repository not found"},
        409: {"model": ErrorResponse, "description": "Repository is empty or has no commits"},
        422: {"model": ErrorResponse, "description": "Request payload validation failed"},
        429: {"model": ErrorResponse, "description": "GitHub API rate limit exceeded"},
        502: {"model": ErrorResponse, "description": "Upstream GitHub API error"},
    },
    summary="Ingest and Analyze GitHub Repository Structure",
    description=(
        "Validate a GitHub repository URL, fetch metadata and recursive file tree, "
        "filter eligible source/config/doc files, download contents into memory, "
        "and return structured repository metadata, structure, and ingestion statistics."
    ),
)
async def analyze_repository(
    payload: RepositoryAnalyzeRequest,
    ingestion_service: RepositoryIngestionService = Depends(get_repository_ingestion_service),
) -> APIResponse[RepositoryAnalyzeData]:
    """Run the full repository extraction pipeline."""
    result = await ingestion_service.ingest_repository(payload.github_url)
    return APIResponse(
        message="Repository ingestion completed",
        data=result,
    )


@router.post(
    "/index",
    response_model=APIResponse[RepositoryIndexData],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid or unsupported GitHub repository URL"},
        401: {"model": ErrorResponse, "description": "GitHub authentication failed"},
        403: {"model": ErrorResponse, "description": "Access to repository is forbidden"},
        404: {"model": ErrorResponse, "description": "GitHub repository not found"},
        409: {"model": ErrorResponse, "description": "Repository is empty or has no commits"},
        422: {"model": ErrorResponse, "description": "Request payload validation failed"},
        429: {"model": ErrorResponse, "description": "API rate limit exceeded"},
        502: {"model": ErrorResponse, "description": "Upstream API error"},
    },
    summary="Ingest and Index GitHub Repository into Vector Store",
    description=(
        "Execute the full RAG ingestion pipeline: validate URL, extract repository files, "
        "filter eligible files, chunk code structurally, generate embeddings, and store in ChromaDB."
    ),
)
async def index_repository(
    payload: RepositoryIndexRequest,
    ingestion_service: RepositoryIngestionService = Depends(get_repository_ingestion_service),
) -> APIResponse[RepositoryIndexData]:
    """Run the complete repository extraction and vector indexing pipeline."""
    result = await ingestion_service.ingest_and_index(
        payload.github_url,
        reindex=payload.reindex,
    )
    return APIResponse(
        message="Repository indexing completed",
        data=result,
    )


@router.post(
    "/ingest",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=APIResponse[IngestionJobStatusData],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid GitHub repository URL"},
        409: {"model": ErrorResponse, "description": "An active ingestion job already exists"},
    },
    summary="Submit Background Repository Ingestion Job",
    description=(
        "Validate the GitHub URL, enqueue asynchronous repository extraction and ChromaDB indexing, "
        "and return a job_id immediately for status polling."
    ),
)
async def submit_repository_ingestion_job(
    payload: IngestJobRequest,
    validator: RepositoryValidator = Depends(get_repository_validator),
    ingestion_service: RepositoryIngestionService = Depends(get_repository_ingestion_service),
    job_manager: BackgroundIngestionManager = Depends(get_background_ingestion_manager),
) -> APIResponse[IngestionJobStatusData]:
    """Queue asynchronous repository ingestion and indexing."""
    validated = validator.validate(payload.github_url)
    repo_id = f"{validated.owner}/{validated.repository}"

    async def _run_pipeline(url: str, reindex: bool):
        return await ingestion_service.ingest_and_index(url, reindex=reindex)

    job = await job_manager.submit_job(
        repository_id=repo_id,
        normalized_url=validated.normalized_url,
        reindex=payload.reindex,
        max_retries=payload.max_retries,
        runner=_run_pipeline,
    )
    return APIResponse(
        message="Repository ingestion job queued",
        data=job,
    )


@router.get(
    "/{owner}/{repo}",
    response_model=APIResponse[RepositoryMetadata],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid owner or repository name"},
        401: {"model": ErrorResponse, "description": "GitHub authentication failed"},
        403: {"model": ErrorResponse, "description": "Access to repository is forbidden"},
        404: {"model": ErrorResponse, "description": "GitHub repository not found"},
        429: {"model": ErrorResponse, "description": "GitHub API rate limit exceeded"},
        502: {"model": ErrorResponse, "description": "Upstream GitHub API error"},
    },
    summary="Get GitHub Repository Metadata",
    description="Fetch structured metadata and language breakdown for a GitHub repository.",
)
async def get_repository_metadata(
    owner: str,
    repo: str,
    validator: RepositoryValidator = Depends(get_repository_validator),
    github_service: GitHubService = Depends(get_github_service),
    cache: RedisCacheService = Depends(get_cache_service),
    settings: Settings = Depends(get_settings),
) -> APIResponse[RepositoryMetadata]:
    """Fetch repository metadata from GitHub's REST API."""
    validator.validate_owner_and_repo(owner, repo)
    repo_id = f"{owner}/{repo}"
    cache_key = build_repo_cache_key(owner, repo, "metadata")
    cached = cache.get_json(cache_key, repository_id=repo_id)
    if cached is not None:
        return APIResponse(
            message="Repository metadata fetched successfully (cached)",
            data=RepositoryMetadata.model_validate(cached),
        )

    metadata = await github_service.get_repository_metadata(owner, repo)
    cache.set_json(
        cache_key,
        metadata.model_dump(mode="json"),
        ttl_seconds=settings.CACHE_TTL_METADATA_SECONDS,
        repository_id=repo_id,
    )
    return APIResponse(
        message="Repository metadata fetched successfully",
        data=metadata,
    )


@router.get(
    "/{owner}/{repo}/tree",
    response_model=APIResponse[RepositoryTreeData],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid owner or repository name"},
        401: {"model": ErrorResponse, "description": "GitHub authentication failed"},
        403: {"model": ErrorResponse, "description": "Access to repository is forbidden"},
        404: {"model": ErrorResponse, "description": "GitHub repository not found"},
        409: {"model": ErrorResponse, "description": "Repository is empty or has no commits"},
        429: {"model": ErrorResponse, "description": "GitHub API rate limit exceeded"},
        502: {"model": ErrorResponse, "description": "Upstream GitHub API error"},
    },
    summary="Get GitHub Repository File Tree",
    description=(
        "Fetch the recursive file tree for the repository's default branch, excluding Git internals "
        "and generated artifacts, while detecting languages and important project files."
    ),
)
async def get_repository_tree(
    owner: str,
    repo: str,
    validator: RepositoryValidator = Depends(get_repository_validator),
    github_service: GitHubService = Depends(get_github_service),
    cache: RedisCacheService = Depends(get_cache_service),
    settings: Settings = Depends(get_settings),
) -> APIResponse[RepositoryTreeData]:
    """Fetch and structure the repository's file tree."""
    validator.validate_owner_and_repo(owner, repo)
    repo_id = f"{owner}/{repo}"
    cache_key = build_repo_cache_key(owner, repo, "tree")
    cached = cache.get_json(cache_key, repository_id=repo_id)
    if cached is not None:
        return APIResponse(
            message="Repository file tree extracted successfully (cached)",
            data=RepositoryTreeData.model_validate(cached),
        )

    tree = await github_service.get_repository_tree(owner, repo)
    cache.set_json(
        cache_key,
        tree.model_dump(mode="json"),
        ttl_seconds=settings.CACHE_TTL_TREE_SECONDS,
        repository_id=repo_id,
    )
    return APIResponse(
        message="Repository file tree extracted successfully",
        data=tree,
    )


@router.get(
    "/{owner}/{repo}/file",
    response_model=APIResponse[LoadedDocument],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid owner, repository, or file path"},
        401: {"model": ErrorResponse, "description": "GitHub authentication failed"},
        403: {"model": ErrorResponse, "description": "Access to repository is forbidden"},
        404: {"model": ErrorResponse, "description": "File or repository not found"},
        429: {"model": ErrorResponse, "description": "GitHub API rate limit exceeded"},
        502: {"model": ErrorResponse, "description": "Upstream GitHub API error"},
    },
    summary="Get Repository File Content",
    description="Fetch a single text source file from a GitHub repository via the backend.",
)
async def get_repository_file_content(
    owner: str,
    repo: str,
    path: str = Query(..., min_length=1, description="Relative path of the file in the repository"),
    branch: str | None = Query(default=None, description="Target branch (defaults to repository default branch)"),
    validator: RepositoryValidator = Depends(get_repository_validator),
    github_service: GitHubService = Depends(get_github_service),
    loader: RepositoryLoader = Depends(get_repository_loader),
    cache: RedisCacheService = Depends(get_cache_service),
    settings: Settings = Depends(get_settings),
) -> APIResponse[LoadedDocument]:
    """Fetch source content for a single file via RepositoryLoader."""
    validator.validate_owner_and_repo(owner, repo)
    clean_path = validate_repo_file_path(path)
    repo_id = f"{owner}/{repo}"

    target_branch = branch.strip() if branch else ""
    if not target_branch:
        metadata = await github_service.get_repository_metadata(owner, repo)
        target_branch = metadata.default_branch

    cache_key = build_repo_cache_key(owner, repo, "file", f"{target_branch}:{clean_path}")
    cached = cache.get_json(cache_key, repository_id=repo_id)
    if cached is not None:
        return APIResponse(
            message="Repository file content fetched successfully (cached)",
            data=LoadedDocument.model_validate(cached),
        )

    loaded = await loader.load_files(
        owner=owner,
        repo=repo,
        branch=target_branch,
        files=[{"path": clean_path}],
    )
    if not loaded.documents:
        reason = next(iter(loaded.stats.skipped_by_reason.keys()), "not_found")
        if reason == "binary_file":
            raise BadRequestError(
                message=f"File '{clean_path}' is binary and cannot be previewed as text.",
                details={"path": clean_path, "reason": reason},
            )
        raise NotFoundError(
            message=f"File '{clean_path}' was not found or could not be loaded.",
            details={"path": clean_path, "branch": target_branch, "reason": reason},
        )

    doc = loaded.documents[0]
    cache.set_json(
        cache_key,
        doc.model_dump(mode="json"),
        ttl_seconds=settings.CACHE_TTL_FILE_SECONDS,
        repository_id=repo_id,
    )
    return APIResponse(
        message="Repository file content fetched successfully",
        data=doc,
    )


@router.get(
    "/{owner}/{repo}/architecture",
    response_model=APIResponse[ArchitectureAnalysisReport],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid owner or repository name"},
        404: {"model": ErrorResponse, "description": "Repository index not found"},
        502: {"model": ErrorResponse, "description": "Upstream LLM error"},
    },
    summary="Get Repository Architecture Analysis",
    description=(
        "Run the RepoMind ArchitectureAnalyzer on an indexed repository and return "
        "structured overview, major components, responsibilities, file references, and execution flow."
    ),
)
async def get_repository_architecture(
    owner: str,
    repo: str,
    validator: RepositoryValidator = Depends(get_repository_validator),
    vector_store: VectorStoreService = Depends(get_vector_store_service),
    analyzer: ArchitectureAnalyzer = Depends(get_architecture_analyzer),
) -> APIResponse[ArchitectureAnalysisReport]:
    """Generate structured architecture analysis for an indexed repository."""
    validator.validate_owner_and_repo(owner, repo)
    stats = vector_store.get_collection_stats(owner, repo)
    if stats.document_count == 0:
        raise NotFoundError(
            message=f"Repository '{owner}/{repo}' has not been indexed yet. Index it before analyzing architecture.",
            details={"repository_id": f"{owner}/{repo}", "collection_name": stats.collection_name},
        )

    report, _ = await analyzer.analyze(
        owner=owner,
        repository=repo,
        question="Explain the repository architecture, major components, relationships, and execution flow.",
    )
    return APIResponse(
        message="Repository architecture analysis completed",
        data=report,
    )


@router.get(
    "/{owner}/{repo}/bugs",
    response_model=APIResponse[BugAnalysisReport],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid owner or repository name"},
        404: {"model": ErrorResponse, "description": "Repository index not found"},
        502: {"model": ErrorResponse, "description": "Upstream LLM error"},
    },
    summary="Get Repository Bug & Risk Analysis",
    description="Run the RepoMind BugAnalyzer on an indexed repository and return structured findings.",
)
async def get_repository_bugs(
    owner: str,
    repo: str,
    validator: RepositoryValidator = Depends(get_repository_validator),
    vector_store: VectorStoreService = Depends(get_vector_store_service),
    analyzer: BugAnalyzer = Depends(get_bug_analyzer),
) -> APIResponse[BugAnalysisReport]:
    """Generate static AI-assisted bug and risk findings for an indexed repository."""
    validator.validate_owner_and_repo(owner, repo)
    stats = vector_store.get_collection_stats(owner, repo)
    if stats.document_count == 0:
        raise NotFoundError(
            message=f"Repository '{owner}/{repo}' has not been indexed yet. Index it before running bug analysis.",
            details={"repository_id": f"{owner}/{repo}", "collection_name": stats.collection_name},
        )

    report, _ = await analyzer.analyze(
        owner=owner,
        repository=repo,
        question="Identify potential bugs, null references, missing error handling, resource leaks, and security risks.",
    )
    return APIResponse(
        message="Repository bug analysis completed",
        data=report,
    )


@router.get(
    "/{owner}/{repo}/dependencies",
    response_model=APIResponse[DependencyAnalysisReport],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid owner or repository name"},
        404: {"model": ErrorResponse, "description": "Repository index not found"},
    },
    summary="Get Repository Dependency Analysis",
    description="Run the RepoMind DependencyAnalyzer on an indexed repository and return structured dependencies.",
)
async def get_repository_dependencies(
    owner: str,
    repo: str,
    validator: RepositoryValidator = Depends(get_repository_validator),
    vector_store: VectorStoreService = Depends(get_vector_store_service),
    analyzer: DependencyAnalyzer = Depends(get_dependency_analyzer),
    cache: RedisCacheService = Depends(get_cache_service),
    settings: Settings = Depends(get_settings),
) -> APIResponse[DependencyAnalysisReport]:
    """Extract and categorize dependencies from an indexed repository's manifest files."""
    validator.validate_owner_and_repo(owner, repo)
    stats = vector_store.get_collection_stats(owner, repo)
    if stats.document_count == 0:
        raise NotFoundError(
            message=f"Repository '{owner}/{repo}' has not been indexed yet. Index it before analyzing dependencies.",
            details={"repository_id": f"{owner}/{repo}", "collection_name": stats.collection_name},
        )

    repo_id = f"{owner}/{repo}"
    cache_key = build_repo_cache_key(owner, repo, "dependencies")
    cached = cache.get_json(cache_key, repository_id=repo_id)
    if cached is not None:
        return APIResponse(
            message="Repository dependency analysis completed (cached)",
            data=DependencyAnalysisReport.model_validate(cached),
        )

    report, _ = await analyzer.analyze(
        owner=owner,
        repository=repo,
        question="Analyze project dependencies, versions, categories, and manifests.",
    )
    cache.set_json(
        cache_key,
        report.model_dump(mode="json"),
        ttl_seconds=settings.CACHE_TTL_DEPENDENCIES_SECONDS,
        repository_id=repo_id,
    )
    return APIResponse(
        message="Repository dependency analysis completed",
        data=report,
    )


class DocumentationRequest(BaseModel):
    """Request payload for generating documentation for a file, function, or class."""

    file_path: str | None = Field(default=None, description="Optional repository file path")
    target: str | None = Field(default=None, description="Optional function or class name")
    question: str | None = Field(default=None, description="Optional custom prompt")


class DocumentationResponseData(BaseModel):
    """Structured documentation response including rendered Markdown."""

    report: DocumentationReport
    markdown: str


@router.post(
    "/{owner}/{repo}/documentation",
    response_model=APIResponse[DocumentationResponseData],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid owner, repository, or request"},
        404: {"model": ErrorResponse, "description": "Repository index not found"},
        502: {"model": ErrorResponse, "description": "Upstream LLM error"},
    },
    summary="Generate Documentation for a File, Function, or Class",
    description="Run the RepoMind DocumentationGenerator on an indexed repository.",
)
async def generate_repository_documentation(
    owner: str,
    repo: str,
    payload: DocumentationRequest,
    validator: RepositoryValidator = Depends(get_repository_validator),
    vector_store: VectorStoreService = Depends(get_vector_store_service),
    generator: DocumentationGenerator = Depends(get_documentation_generator),
) -> APIResponse[DocumentationResponseData]:
    """Generate developer-friendly Markdown documentation for a selected target."""
    validator.validate_owner_and_repo(owner, repo)
    stats = vector_store.get_collection_stats(owner, repo)
    if stats.document_count == 0:
        raise NotFoundError(
            message=f"Repository '{owner}/{repo}' has not been indexed yet. Index it before generating documentation.",
            details={"repository_id": f"{owner}/{repo}", "collection_name": stats.collection_name},
        )

    target_desc = (payload.target or "").strip()
    raw_file = (payload.file_path or "").strip()
    file_desc = validate_repo_file_path(raw_file) if raw_file else None
    resolved_question = (payload.question or "").strip()
    if not resolved_question:
        if target_desc and file_desc:
            resolved_question = f"Generate developer documentation for `{target_desc}` in `{file_desc}`."
        elif target_desc:
            resolved_question = f"Generate developer documentation for `{target_desc}`."
        elif file_desc:
            resolved_question = f"Generate developer documentation for `{file_desc}`."
        else:
            raise BadRequestError(
                message="Please select a file or specify a function/class target to document.",
            )

    report, _ = await generator.generate(
        owner=owner,
        repository=repo,
        question=resolved_question,
        file_path=file_desc,
    )
    return APIResponse(
        message="Documentation generated successfully",
        data=DocumentationResponseData(
            report=report,
            markdown=report.to_markdown(),
        ),
    )
