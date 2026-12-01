import ipaddress
import re
from urllib.parse import urlsplit

DEFAULT_ALLOWED_OUTBOUND_HOSTS = frozenset(
    {
        "api.github.com",
        "github.com",
        "raw.githubusercontent.com",
        "generativelanguage.googleapis.com",
    }
)

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{12,}"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{16,}"), "[REDACTED_GITHUB_PAT]"),
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED_GOOGLE_API_KEY]"),
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._\-]{12,}"), r"\1[REDACTED_TOKEN]"),
    (
        re.compile(r"(?i)([A-Za-z][A-Za-z0-9+.\-]*://[^:/\s]+:)[^@\s]+(@)"),
        r"\1[REDACTED_PASSWORD]\2",
    ),
]


def redact_secrets(text: str) -> str:
    """Mask known API keys, bearer tokens, and URL credentials in text."""
    sanitized = text
    for pattern, replacement in _SECRET_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


def validate_repo_file_path(raw_path: str) -> str:
    """Validate a repository-relative POSIX file path to prevent filesystem traversal."""
    from app.core.exceptions import BadRequestError

    if not raw_path or not isinstance(raw_path, str):
        raise BadRequestError("File path cannot be empty.", details={"path": raw_path})

    if "\x00" in raw_path or "\\" in raw_path:
        raise BadRequestError(
            "Invalid characters in repository file path.",
            details={"reason": "illegal_characters"},
        )

    cleaned = raw_path.strip().lstrip("/")
    if not cleaned:
        raise BadRequestError("File path cannot be empty.")

    # Reject Windows drive letters or scheme-like prefixes
    if re.match(r"^[A-Za-z]:", cleaned) or "://" in cleaned:
        raise BadRequestError(
            "Absolute or URI-style file paths are not permitted.",
            details={"reason": "absolute_path"},
        )

    segments = cleaned.split("/")
    if any(seg in ("", ".", "..") for seg in segments):
        raise BadRequestError(
            "Path traversal segments are not permitted in file paths.",
            details={"reason": "path_traversal"},
        )

    return cleaned


def _is_disallowed_ip(hostname: str) -> bool:
    try:
        ip = ipaddress.ip_address(hostname.strip("[]"))
    except ValueError:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_outbound_url(
    url: str,
    *,
    allowed_hosts: frozenset[str] = DEFAULT_ALLOWED_OUTBOUND_HOSTS,
) -> str:
    """Ensure outbound HTTP requests only target approved public HTTPS hosts (SSRF guard)."""
    from app.core.exceptions import BadRequestError

    parts = urlsplit(url.strip())
    scheme = (parts.scheme or "").lower()
    hostname = (parts.hostname or "").lower()

    if scheme not in ("https", "http"):
        raise BadRequestError(
            "Unsupported outbound URL scheme.",
            details={"scheme": scheme},
        )
    if parts.username or parts.password:
        raise BadRequestError("Embedded credentials in outbound URLs are not permitted.")
    if not hostname or hostname == "localhost" or _is_disallowed_ip(hostname):
        raise BadRequestError(
            "Outbound requests to private or loopback addresses are blocked.",
            details={"host": hostname},
        )
    if hostname not in allowed_hosts:
        raise BadRequestError(
            f"Outbound host '{hostname}' is not in the approved allowlist.",
            details={"host": hostname},
        )

    return url
