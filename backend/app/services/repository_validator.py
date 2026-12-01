import re
from urllib.parse import urlsplit

from app.core.exceptions import BadRequestError
from app.schemas.repository import ValidatedRepositoryData

_ALLOWED_HOSTS = frozenset({"github.com", "www.github.com"})
_ALLOWED_SCHEMES = frozenset({"http", "https"})

# GitHub username/org rules: 1-39 chars, alphanumeric or single hyphens,
# cannot start or end with a hyphen, no consecutive hyphens.
_OWNER_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")

# GitHub repository name rules: 1-100 chars of letters, digits, '.', '_', '-'.
_REPO_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,100}$")

_RESERVED_OWNERS = frozenset(
    {
        "about",
        "account",
        "collections",
        "contact",
        "enterprise",
        "events",
        "explore",
        "features",
        "issues",
        "join",
        "login",
        "marketplace",
        "new",
        "notifications",
        "orgs",
        "pricing",
        "pulls",
        "search",
        "security",
        "settings",
        "signup",
        "sponsors",
        "topics",
        "trending",
        "users",
    }
)

_UNSUPPORTED_SUBPATHS = frozenset(
    {
        "actions",
        "blame",
        "blob",
        "commit",
        "commits",
        "compare",
        "discussions",
        "edit",
        "forks",
        "graphs",
        "issues",
        "network",
        "projects",
        "pull",
        "pulls",
        "pulse",
        "raw",
        "releases",
        "security",
        "settings",
        "stargazers",
        "tags",
        "tree",
        "watchers",
        "wiki",
    }
)


class RepositoryValidator:
    """Validates and normalizes GitHub repository URLs without making network calls."""

    def validate(self, raw_url: str) -> ValidatedRepositoryData:
        """Validate a GitHub repository URL and return normalized owner/repo metadata."""
        url = raw_url.strip()
        if not url:
            raise BadRequestError(
                "Repository URL cannot be empty",
                details={"reason": "empty_url"},
            )

        parsed = self._parse_and_validate_url(url)
        owner, repository = self._extract_owner_and_repo(parsed.path)
        self.validate_owner_and_repo(owner, repository)

        return ValidatedRepositoryData(
            owner=owner,
            repository=repository,
            full_name=f"{owner}/{repository}",
            normalized_url=f"https://github.com/{owner}/{repository}",
        )

    def validate_owner_and_repo(self, owner: str, repository: str) -> None:
        """Validate owner and repository name strings against GitHub naming rules."""
        self._validate_owner(owner)
        self._validate_repository(repository)

    def _parse_and_validate_url(self, url: str):
        try:
            parsed = urlsplit(url)
        except ValueError as exc:
            raise BadRequestError(
                "Malformed repository URL",
                details={"reason": "malformed_url"},
            ) from exc

        scheme = parsed.scheme.lower()
        if scheme not in _ALLOWED_SCHEMES:
            raise BadRequestError(
                "Repository URL must use http or https scheme",
                details={"reason": "invalid_scheme", "scheme": parsed.scheme or None},
            )

        if parsed.username or parsed.password:
            raise BadRequestError(
                "Repository URL must not contain embedded credentials",
                details={"reason": "embedded_credentials"},
            )

        hostname = (parsed.hostname or "").lower()
        if hostname not in _ALLOWED_HOSTS:
            raise BadRequestError(
                "Only github.com repository URLs are supported",
                details={"reason": "invalid_domain", "domain": hostname or None},
            )

        if parsed.port is not None:
            raise BadRequestError(
                "Repository URL must not specify a custom port",
                details={"reason": "invalid_port"},
            )

        if parsed.query or parsed.fragment:
            raise BadRequestError(
                "Repository URL must not contain query parameters or URL fragments",
                details={"reason": "unsupported_url_components"},
            )

        return parsed

    def _extract_owner_and_repo(self, path: str) -> tuple[str, str]:
        segments = [seg for seg in path.strip("/").split("/") if seg]

        if len(segments) < 2:
            raise BadRequestError(
                "Repository URL must include both owner and repository name",
                details={"reason": "incomplete_path"},
            )

        if len(segments) > 2:
            subpath = segments[2].lower()
            if subpath in _UNSUPPORTED_SUBPATHS:
                raise BadRequestError(
                    f"Unsupported GitHub URL type: '/{subpath}' URLs are not supported; provide the root repository URL",
                    details={"reason": "unsupported_url_type", "subpath": subpath},
                )
            raise BadRequestError(
                "URL must point directly to a GitHub repository (https://github.com/<owner>/<repo>)",
                details={"reason": "extra_path_segments"},
            )

        owner = segments[0]
        repository = segments[1]
        if repository.lower().endswith(".git"):
            repository = repository[:-4]

        return owner, repository

    def _validate_owner(self, owner: str) -> None:
        if owner.lower() in _RESERVED_OWNERS:
            raise BadRequestError(
                f"Invalid GitHub owner name: '{owner}' is a reserved GitHub path",
                details={"reason": "reserved_owner", "owner": owner},
            )

        if not _OWNER_PATTERN.match(owner):
            raise BadRequestError(
                "Invalid GitHub owner name: must be 1-39 alphanumeric characters or single hyphens, and cannot start or end with a hyphen",
                details={"reason": "invalid_owner", "owner": owner},
            )

    def _validate_repository(self, repository: str) -> None:
        if repository in {"", ".", ".."} or not _REPO_PATTERN.match(repository):
            raise BadRequestError(
                "Invalid GitHub repository name: must be 1-100 characters using letters, digits, '.', '_', or '-'",
                details={"reason": "invalid_repository", "repository": repository},
            )


def get_repository_validator() -> RepositoryValidator:
    """FastAPI dependency returning a RepositoryValidator instance."""
    return RepositoryValidator()
