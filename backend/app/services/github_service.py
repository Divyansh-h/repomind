import asyncio
from typing import Any

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    ConflictError,
    ExternalServiceError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.logging import get_logger
from app.schemas.repository import RepositoryMetadata, RepositoryOwner, RepositoryTreeData
from app.services.external_clients import GitHubAPIClient, get_github_client
from app.services.tree_parser import RepositoryTreeParser

logger = get_logger(__name__)


class GitHubService:
    """Service for fetching and structuring repository data from GitHub's REST API."""

    def __init__(
        self,
        client: GitHubAPIClient,
        *,
        max_tree_items: int = 5000,
        tree_parser: RepositoryTreeParser | None = None,
    ) -> None:
        self._client = client
        self._max_tree_items = max_tree_items
        self._tree_parser = tree_parser or RepositoryTreeParser()

    async def get_repository_metadata(self, owner: str, repo: str) -> RepositoryMetadata:
        """Fetch repository metadata and language breakdown concurrently."""
        repo_path = f"/repos/{owner}/{repo}"
        languages_path = f"/repos/{owner}/{repo}/languages"

        try:
            repo_response, languages_response = await asyncio.gather(
                self._client.get(repo_path),
                self._client.get(languages_path),
            )
        except ExternalServiceError as exc:
            self._handle_github_http_error(exc, owner=owner, repo=repo)

        repo_data: dict[str, Any] = repo_response.json()
        languages_data: dict[str, int] = languages_response.json()

        owner_raw: dict[str, Any] = repo_data.get("owner") or {}
        owner_schema = RepositoryOwner(
            login=owner_raw.get("login", owner),
            avatar_url=owner_raw.get("avatar_url"),
            html_url=owner_raw.get("html_url"),
            type=owner_raw.get("type"),
        )

        logger.info(
            "Fetched GitHub repository metadata",
            extra={"owner": owner, "repository": repo, "stars": repo_data.get("stargazers_count", 0)},
        )

        return RepositoryMetadata(
            owner=owner_schema,
            name=repo_data.get("name", repo),
            full_name=repo_data.get("full_name", f"{owner}/{repo}"),
            description=repo_data.get("description"),
            html_url=repo_data.get("html_url", f"https://github.com/{owner}/{repo}"),
            default_branch=repo_data.get("default_branch", "main"),
            language=repo_data.get("language"),
            languages=languages_data,
            stars=repo_data.get("stargazers_count", 0),
            forks=repo_data.get("forks_count", 0),
            open_issues=repo_data.get("open_issues_count", 0),
            is_private=bool(repo_data.get("private", False)),
            created_at=repo_data["created_at"],
            updated_at=repo_data["updated_at"],
            pushed_at=repo_data.get("pushed_at"),
        )

    async def get_repository_tree(self, owner: str, repo: str) -> RepositoryTreeData:
        """Fetch and structure the recursive file tree for the repository's default branch."""
        try:
            repo_response = await self._client.get(f"/repos/{owner}/{repo}")
            repo_data: dict[str, Any] = repo_response.json()
            default_branch = repo_data.get("default_branch", "main")

            tree_response = await self._client.get(
                f"/repos/{owner}/{repo}/git/trees/{default_branch}",
                params={"recursive": "1"},
            )
        except ExternalServiceError as exc:
            self._handle_github_http_error(exc, owner=owner, repo=repo)

        tree_data: dict[str, Any] = tree_response.json()
        github_truncated = bool(tree_data.get("truncated", False))

        if github_truncated:
            logger.warning(
                "GitHub Git Tree response was truncated",
                extra={"owner": owner, "repository": repo, "default_branch": default_branch},
            )

        parsed_tree = self._tree_parser.parse(
            owner=owner,
            repo=repo,
            default_branch=default_branch,
            sha=tree_data.get("sha", ""),
            raw_tree=tree_data.get("tree") or [],
            github_truncated=github_truncated,
            max_items=self._max_tree_items,
        )

        logger.info(
            "Extracted GitHub repository tree",
            extra={
                "owner": owner,
                "repository": repo,
                "total_files": parsed_tree.total_files,
                "total_directories": parsed_tree.total_directories,
                "truncated": parsed_tree.truncated,
            },
        )
        return parsed_tree

    def _handle_github_http_error(
        self,
        exc: ExternalServiceError,
        *,
        owner: str,
        repo: str,
    ) -> None:
        status_code = (exc.details or {}).get("status_code")

        if status_code == 404:
            raise NotFoundError(
                f"GitHub repository '{owner}/{repo}' was not found",
                details={"owner": owner, "repository": repo},
            ) from exc

        if status_code == 401:
            raise UnauthorizedError(
                "GitHub authentication failed: invalid or expired GITHUB_TOKEN",
                details={"owner": owner, "repository": repo},
            ) from exc

        if status_code == 403:
            raise ForbiddenError(
                f"Access to GitHub repository '{owner}/{repo}' is forbidden",
                details={"owner": owner, "repository": repo},
            ) from exc

        if status_code == 409:
            raise ConflictError(
                f"GitHub repository '{owner}/{repo}' is empty or has no commits",
                details={"owner": owner, "repository": repo, "reason": "empty_repository"},
            ) from exc

        raise exc


def get_github_service(
    github_client: GitHubAPIClient = Depends(get_github_client),
    settings: Settings = Depends(get_settings),
) -> GitHubService:
    """FastAPI dependency returning a configured GitHubService."""
    return GitHubService(client=github_client, max_tree_items=settings.MAX_TREE_ITEMS)
